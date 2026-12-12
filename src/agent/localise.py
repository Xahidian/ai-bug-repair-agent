"""AST-based fault localisation.

Design (docs 02 §3 + 07): build an index of every function in the
repo once, start from the failing test's stack trace, walk the AST
call graph, and slice out only the suspect function(s) for the LLM.
Scoring is deterministic code, not an LLM judgement.

Scoring (02 §3, plus AST call-graph bonus from 07 §4):
  +3  function contains a stack-trace line
  +2  function is called by the failing test
  +1  function name matches a word in the error message
  +1  function is a caller / callee of a +3 suspect (AST call graph)
  -1  test file or third-party library (site-packages)

Java note: v0.1 is Python only. The same design applies to
PetClinic (Java) with JavaParser behind the same RepoIndex shape —
see README.md, "What it does NOT do yet".
"""

from __future__ import annotations

import ast
import logging
from dataclasses import dataclass, field
from pathlib import Path

logger = logging.getLogger(__name__)


@dataclass
class FunctionInfo:
    """One function definition, found by the AST index."""

    name: str
    path: str  # repo-relative, e.g. "src/shop.py"
    start_line: int
    end_line: int
    calls: list[str] = field(default_factory=list)
    called_by: list[str] = field(default_factory=list)


@dataclass
class RepoIndex:
    """Index of every function in a repo."""

    functions: dict[str, list[FunctionInfo]] = field(default_factory=dict)
    by_file: dict[str, list[FunctionInfo]] = field(default_factory=dict)
    files_parsed: int = 0
    files_skipped: list[str] = field(default_factory=list)


@dataclass
class Suspect:
    """A ranked suspect, with reasons and its code slice."""

    function: FunctionInfo
    score: int
    reasons: list[str] = field(default_factory=list)
    code_slice: str = ""


@dataclass
class AstDiff:
    """What changed between two versions of a source file."""

    parses: bool
    functions_changed: list[str] = field(default_factory=list)
    nodes_changed: list[str] = field(default_factory=list)
    touches_tests: bool = False
    lines_changed: int = 0


def parse_file(path: Path, repo_root: Path) -> list[FunctionInfo]:
    """Parse one file. Returns [] (and logs) if it does not parse."""
    try:
        tree = ast.parse(path.read_text(encoding="utf-8"))
    except (SyntaxError, UnicodeDecodeError) as exc:
        logger.warning("skipping unparsable file %s: %s", path, exc)
        return []
    rel = str(path.relative_to(repo_root)) if path.is_relative_to(repo_root) else str(path)
    found: list[FunctionInfo] = []
    for node in ast.walk(tree):
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            calls = [
                n.func.id
                for n in ast.walk(node)
                if isinstance(n, ast.Call) and isinstance(n.func, ast.Name)
            ]
            found.append(
                FunctionInfo(
                    name=node.name,
                    path=rel,
                    start_line=node.lineno,
                    end_line=node.end_lineno or node.lineno,
                    calls=calls,
                )
            )
    return found


def build_index(repo_root: Path) -> RepoIndex:
    """Walk ``*.py`` under ``repo_root`` and index every function."""
    index = RepoIndex()
    for path in sorted(repo_root.rglob("*.py")):
        if ".venv" in path.parts or "__pycache__" in path.parts:
            continue
        funcs = parse_file(path, repo_root)
        if not funcs and path.read_text(encoding="utf-8", errors="ignore").strip():
            # Distinguish "no functions" from "did not parse".
            try:
                ast.parse(path.read_text(encoding="utf-8"))
            except (SyntaxError, UnicodeDecodeError):
                index.files_skipped.append(str(path.relative_to(repo_root)))
                continue
        index.files_parsed += 1
        rel = str(path.relative_to(repo_root))
        index.by_file[rel] = funcs
        for func in funcs:
            index.functions.setdefault(func.name, []).append(func)
    # Fill in called_by from the call graph.
    for funcs in index.functions.values():
        for func in funcs:
            for callee in func.calls:
                for target in index.functions.get(callee, []):
                    if func.name not in target.called_by:
                        target.called_by.append(func.name)
    return index


def find_enclosing_function(
    index: RepoIndex, path: str, line: int
) -> FunctionInfo | None:
    """The function whose [start_line, end_line] contains ``line``."""
    for func in index.by_file.get(path, []):
        if func.start_line <= line <= func.end_line:
            return func
    # Path may be absolute in a stack trace; try suffix match.
    for rel, funcs in index.by_file.items():
        if path.endswith(rel):
            for func in funcs:
                if func.start_line <= line <= func.end_line:
                    return func
    return None


def slice_function(source: str, func: FunctionInfo) -> str:
    """Return just this function, using ast.get_source_segment."""
    tree = ast.parse(source)
    for node in ast.walk(tree):
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) and node.name == func.name:
            if node.lineno == func.start_line:
                segment = ast.get_source_segment(source, node)
                return segment or ""
    return ""


def slice_around_line(source: str, func: FunctionInfo, line: int) -> str:
    """Smallest If/For/While/Assign/Return node inside ``func`` containing ``line``."""
    tree = ast.parse(source)
    best: ast.AST | None = None
    for node in ast.walk(tree):
        if isinstance(node, (ast.If, ast.For, ast.While, ast.Assign, ast.Return, ast.BinOp)):
            start = getattr(node, "lineno", None)
            end = getattr(node, "end_lineno", None)
            if start is not None and end is not None and start <= line <= end:
                if best is None or (getattr(best, "end_lineno", 0) - getattr(best, "lineno", 0)) > (end - start):
                    best = node
    if best is None:
        return slice_function(source, func)
    return ast.get_source_segment(source, best) or slice_function(source, func)


def rank_suspects(
    index: RepoIndex,
    stack_frames: list[dict[str, str | int]],
    test_name: str = "",
    error_text: str = "",
    repo_root: Path | None = None,
    top_n: int = 3,
) -> list[Suspect]:
    """Score every function, return the top ``top_n`` with reasons."""
    scores: dict[str, int] = {}
    reasons: dict[str, list[str]] = {}

    def add(func: FunctionInfo, points: int, reason: str) -> None:
        key = f"{func.path}::{func.name}"
        scores[key] = scores.get(key, 0) + points
        reasons.setdefault(key, []).append(reason)

    error_words = {w.strip(".,:()[]'\"").lower() for w in error_text.split() if len(w) > 3}
    strong: list[FunctionInfo] = []
    for frame in stack_frames:
        path, line = str(frame["path"]), int(frame["line"])
        if "test" in Path(path).name or "site-packages" in path:
            continue
        func = find_enclosing_function(index, path, line)
        if func is not None:
            add(func, 3, f"in stack trace ({func.path}:{line})")
            strong.append(func)
    # Call-graph bonus: callers / callees of a +3 suspect.
    for func in strong:
        for name in func.calls + func.called_by:
            for target in index.functions.get(name, []):
                if "test" in Path(target.path).name:
                    continue
                add(target, 1, f"called by / calls {func.name}")
    # Test-name and error-word matches. Test files are never suspects:
    # they are the evidence, not the bug.
    for name, funcs in index.functions.items():
        for func in funcs:
            if "test" in Path(func.path).name:
                continue
            if test_name and name in test_name:
                add(func, 2, f"called by {test_name}")
            if name.lower() in error_words:
                add(func, 1, f'name matches "{name}" in error message')

    ranked: list[Suspect] = []
    for key, score in sorted(scores.items(), key=lambda kv: -kv[1]):
        path, name = key.split("::", 1)
        func = next((f for f in index.functions.get(name, []) if f.path == path), None)
        if func is None:
            continue
        code_slice = ""
        if repo_root is not None:
            source = (repo_root / path).read_text(encoding="utf-8", errors="ignore")
            code_slice = slice_function(source, func)
        ranked.append(Suspect(function=func, score=score, reasons=reasons.get(key, []), code_slice=code_slice))
    return ranked[:top_n]


def ast_diff(old_source: str, new_source: str) -> AstDiff:
    """Parse both versions; report changed functions / node types."""
    try:
        old_tree = ast.parse(old_source)
    except SyntaxError:
        return AstDiff(parses=False)
    try:
        new_tree = ast.parse(new_source)
    except SyntaxError:
        return AstDiff(parses=False, lines_changed=_line_diff(old_source, new_source))

    def func_names(tree: ast.AST) -> set[str]:
        return {n.name for n in ast.walk(tree) if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef))}

    def node_kinds(tree: ast.AST) -> dict[str, int]:
        counts: dict[str, int] = {}
        for node in ast.walk(tree):
            counts[type(node).__name__] = counts.get(type(node).__name__, 0) + 1
        return counts

    old_funcs, new_funcs = func_names(old_tree), func_names(new_tree)
    changed_funcs = sorted(old_funcs ^ new_funcs)
    # Functions whose body changed: compare dumps per function.
    for name in old_funcs & new_funcs:
        old_fn = next(n for n in ast.walk(old_tree) if isinstance(n, ast.FunctionDef) and n.name == name)
        new_fn = next(n for n in ast.walk(new_tree) if isinstance(n, ast.FunctionDef) and n.name == name)
        if ast.dump(old_fn) != ast.dump(new_fn):
            changed_funcs.append(name)
    old_kinds, new_kinds = node_kinds(old_tree), node_kinds(new_tree)
    nodes = sorted({k for k in set(old_kinds) | set(new_kinds) if old_kinds.get(k, 0) != new_kinds.get(k, 0)})
    return AstDiff(
        parses=True,
        functions_changed=sorted(set(changed_funcs)),
        nodes_changed=nodes,
        lines_changed=_line_diff(old_source, new_source),
    )


def _line_diff(old: str, new: str) -> int:
    old_lines, new_lines = old.splitlines(), new.splitlines()
    return sum(1 for a, b in zip(old_lines, new_lines) if a != b) + abs(len(old_lines) - len(new_lines))
