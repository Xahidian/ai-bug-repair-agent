"""Propose a fix: build the prompt, call the model, extract + validate the diff.

One fixed prompt template (prompts/fix.md), filled per bug — never
improvised per bug. The model returns ONLY a unified diff in a
```diff fence. Validation rejects a patch that touches test files,
does not apply, or is too large.
"""

from __future__ import annotations

import ast
import re
from dataclasses import dataclass
from pathlib import Path

from .localise import AstDiff, Suspect, ast_diff
from .models import Model

MAX_PATCH_LINES = 50
MAX_PATCH_FILES = 3
DIFF_FENCE_RE = re.compile(r"```diff\n(.*?)\n```", re.DOTALL)


@dataclass
class ProposedFix:
    """A patch returned by the model, after validation."""

    diff: str
    files_changed: list[str]
    lines_changed: int
    valid: bool
    rejection_reason: str = ""


def js_braces_balanced(source: str) -> bool:
    """Lightweight JS sanity check: braces/parens/brackets balance.

    There is no JS parser in the stdlib and tree-sitter is not a
    dependency, so this is deliberately weak — it only catches a
    patch that leaves the file structurally broken. It ignores
    braces inside strings and comments only crudely (a ``{`` in a
    string literal can fool it); the tests, not this check, are
    the real verification for JS.
    """
    depth = {"{": 0, "(": 0, "[": 0}
    pairs = {"}": "{", ")": "(", "]": "["}
    in_string: str | None = None
    escaped = False
    i = 0
    while i < len(source):
        ch = source[i]
        if in_string is not None:
            if escaped:
                escaped = False
            elif ch == "\\":
                escaped = True
            elif ch == in_string:
                in_string = None
        elif ch in ("'", '"', "`"):
            in_string = ch
        elif ch in depth:
            depth[ch] += 1
        elif ch in pairs:
            depth[pairs[ch]] -= 1
            if depth[pairs[ch]] < 0:
                return False
        i += 1
    return all(v == 0 for v in depth.values()) and in_string is None


def file_parses(path: Path) -> bool:
    """Does this file still parse after a patch? .py via ast, .js via braces."""
    try:
        text = path.read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError):
        return False
    if path.suffix == ".py":
        try:
            ast.parse(text)
        except SyntaxError:
            return False
        return True
    if path.suffix == ".js":
        return js_braces_balanced(text)
    return True


def load_prompt_template() -> str:
    """Read prompts/fix.md, falling back to the built-in template."""
    here = Path(__file__).parent / "prompts" / "fix.md"
    if here.exists():
        return here.read_text(encoding="utf-8")
    return (
        "You are fixing a bug. Return ONLY a unified diff (```diff ... ```), "
        "no explanation outside the diff.\n"
        "Bug: {bug_id} — {description}\n"
        "Failing test: {test_name}\n"
        "Failure: {failure}\n"
        "Suspect locations:\n{suspects}\n"
        "Relevant code:\n{code}\n"
        "{extra_context}"
        "Rules: change the smallest amount of code that fixes the cause; "
        "do not edit tests; do not rename public methods; "
        "do not hard-code test values.\n"
        "{previous_attempt}"
    )


def build_prompt(
    bug_id: str,
    description: str,
    test_name: str,
    failure: str,
    suspects: list[Suspect],
    previous_patch: str = "",
    previous_failure: str = "",
    extra_context: str = "",
) -> str:
    """Fill the fixed prompt template for one bug (and retry round)."""
    template = load_prompt_template()
    suspect_lines = "\n".join(
        f"- {s.function.path}::{s.function.name} (line {s.function.start_line}, score {s.score}): "
        + "; ".join(s.reasons)
        for s in suspects
    )
    code = "\n\n".join(s.code_slice for s in suspects if s.code_slice)
    previous = ""
    if previous_patch:
        previous = (
            "Previous patch:\n"
            f"{previous_patch}\n"
            f"New failure: {previous_failure[:1500]}\n"
            "What was wrong with the previous patch, in one sentence, "
            "before the new diff?"
        )
    return template.format(
        bug_id=bug_id,
        description=description,
        test_name=test_name,
        failure=failure[:2000],
        suspects=suspect_lines,
        code=code,
        extra_context=(extra_context + "\n") if extra_context else "",
        previous_attempt=previous,
    )


def extract_diff(model_output: str) -> str:
    """Extract the first ```diff fence, or '' if there is none.

    Real models sometimes use a plain fence or no fence at all, so
    fall back to any fenced block / raw text that contains a hunk.
    """
    if not model_output:
        return ""
    match = DIFF_FENCE_RE.search(model_output)
    if match:
        return match.group(1).strip()
    for block in re.findall(r"```[^\n]*\n(.*?)\n```", model_output, flags=re.DOTALL):
        if "@@" in block and ("--- " in block or "+++ " in block):
            return block.strip()
    if "@@" in model_output and "--- " in model_output:
        start = model_output.index("--- ")
        return model_output[start:].strip()
    return ""


def parse_diff_files(diff: str) -> list[str]:
    """File paths from ``--- a/path`` / ``+++ b/path`` lines."""
    files: list[str] = []
    for line in diff.splitlines():
        if line.startswith("+++ b/"):
            files.append(line[6:].strip())
    return files


def _parse_hunks(diff: str) -> list[tuple[int, list[tuple[str, str]]]]:
    """Parse hunks as (declared_start_line, [(kind, text), ...]).

    kind is ' ' (context), '-' (removed) or '+' (added). Lines with
    no recognised prefix are treated as context (models often drop
    the leading space); file headers and "\\ No newline" are skipped.
    """
    headers = list(re.finditer(r"^@@ -(\d+)(?:,\d+)? \+\d+(?:,\d+)? @@.*$", diff, flags=re.MULTILINE))
    hunks: list[tuple[int, list[tuple[str, str]]]] = []
    for i, header in enumerate(headers):
        body = diff[header.end(): headers[i + 1].start() if i + 1 < len(headers) else len(diff)]
        ops: list[tuple[str, str]] = []
        for line in body.splitlines():
            if line.startswith(("--- ", "+++ ", "\\")):
                continue
            if line[:1] in (" ", "-", "+"):
                ops.append((line[0], line[1:]))
            elif line.strip():
                ops.append((" ", line))
        hunks.append((int(header.group(1)) - 1, ops))
    return hunks


def _apply_exact(lines: list[str], hunks: list[tuple[int, list[tuple[str, str]]]]) -> list[str] | None:
    out: list[str] = []
    pos = 0
    for start, ops in hunks:
        if start < pos or start > len(lines):
            return None
        out.extend(lines[pos:start])
        pos = start
        for kind, text in ops:
            if kind == "+":
                out.append(text)
            else:
                if pos >= len(lines) or lines[pos] != text:
                    return None
                if kind == " ":
                    out.append(lines[pos])
                pos += 1
    out.extend(lines[pos:])
    return out


def _norm(text: str) -> str:
    """Normalise for fuzzy matching: ignore leading/trailing whitespace."""
    return text.strip()


def _find_unique(lines: list[str], anchor: list[str], pos: int) -> int | None:
    """Start index of the unique anchor match at/after pos, else None.

    Matching ignores leading-whitespace differences. Returns None
    when there is no match or the match is ambiguous (more than one).
    """
    if not anchor:
        return None
    wanted = [_norm(a) for a in anchor]
    hits = [
        i for i in range(pos, len(lines) - len(wanted) + 1)
        if [_norm(lines[i + j]) for j in range(len(wanted))] == wanted
    ]
    return hits[0] if len(hits) == 1 else None


def _reindent(added: list[str], reference_indent: str) -> list[str]:
    """Re-indent an added block onto the original file's indentation.

    The block's shallowest line gets reference_indent; deeper lines
    keep their extra indentation relative to that shallowest line.
    """
    indents = [len(a) - len(a.lstrip()) for a in added if a.strip()]
    if not indents:
        return added
    base = min(indents)
    out = []
    for a in added:
        if not a.strip():
            out.append("")
        else:
            extra = (len(a) - len(a.lstrip())) - base
            out.append(reference_indent + " " * extra + a.lstrip())
    return out


def _apply_fuzzy(lines: list[str], hunks: list[tuple[int, list[tuple[str, str]]]]) -> list[str] | None:
    """Apply hunks located by content, not declared line numbers.

    Real-model diffs often have wrong line numbers and indentation
    drift. Each hunk is located by its context+removed lines
    (whitespace-insensitive); if that fails (hallucinated context),
    by its removed lines alone. Either way the location must be
    unique — an ambiguous removed line is rejected, never guessed.
    Added lines are re-indented onto the original indentation.
    """
    out: list[str] = []
    pos = 0
    for _start, ops in hunks:
        anchor = [text for kind, text in ops if kind in (" ", "-")]
        removed = [text for kind, text in ops if kind == "-"]
        at = _find_unique(lines, anchor, pos)
        use_context = at is not None
        if at is None:
            at = _find_unique(lines, removed, pos)
        if at is None:
            return None
        out.extend(lines[pos:at])
        cursor = at
        i = 0
        while i < len(ops):
            kind, text = ops[i]
            if kind == "+":
                block = []
                while i < len(ops) and ops[i][0] == "+":
                    block.append(ops[i][1])
                    i += 1
                # Reference indent: last original line consumed, else next.
                ref_src = lines[cursor - 1] if cursor > at else (lines[cursor] if cursor < len(lines) else "")
                reference = ref_src[: len(ref_src) - len(ref_src.lstrip())]
                out.extend(_reindent(block, reference))
                continue
            if use_context:
                if cursor >= len(lines) or _norm(lines[cursor]) != _norm(text):
                    return None
                if kind == " ":
                    out.append(lines[cursor])
                cursor += 1
            elif kind == "-":
                if cursor >= len(lines) or _norm(lines[cursor]) != _norm(text):
                    return None
                cursor += 1
            # Context lines are ignored in removed-only mode: the
            # original surrounding lines are kept as they are.
            i += 1
        pos = cursor
    out.extend(lines[pos:])
    return out


def apply_diff_to_text(original: str, diff: str) -> str | None:
    """Apply a unified diff to text. Returns None if it does not apply.

    Pure-Python, line-based application (no git needed in the
    disposable work copy). Exact application (declared line numbers,
    exact context) is tried first; if that fails, a tolerant fuzzy
    application locates each hunk by content, ignoring wrong line
    numbers and indentation drift, and rejects ambiguous hunks.
    """
    hunks = _parse_hunks(diff)
    if not hunks:
        return None
    lines = original.splitlines()
    result = _apply_exact(lines, hunks)
    if result is None:
        result = _apply_fuzzy(lines, hunks)
    if result is None:
        return None
    return "\n".join(result) + ("\n" if original.endswith("\n") else "")


def validate_patch(
    diff: str,
    workdir: Path,
    suspect_files: list[str],
) -> ProposedFix:
    """Validate a model patch. Rejects test-file edits and oversized patches."""
    files = parse_diff_files(diff)
    lines_changed = sum(
        1 for line in diff.splitlines() if line.startswith(("+", "-")) and not line.startswith(("+++", "---"))
    )
    fix = ProposedFix(diff=diff, files_changed=files, lines_changed=lines_changed, valid=False)
    if not diff:
        fix.rejection_reason = "model returned no diff"
        return fix
    if not files:
        fix.rejection_reason = "diff has no file headers"
        return fix
    if any("test" in Path(f).name or "/tests/" in f or f.startswith("tests/") for f in files):
        fix.rejection_reason = f"patch touches test files: {files}"
        return fix
    if len(files) > MAX_PATCH_FILES:
        fix.rejection_reason = f"patch touches {len(files)} files (max {MAX_PATCH_FILES})"
        return fix
    if lines_changed > MAX_PATCH_LINES:
        fix.rejection_reason = f"patch changes {lines_changed} lines (max {MAX_PATCH_LINES})"
        return fix
    # Every patched file must exist in the work copy and still parse
    # after the patch: Python via ast, JavaScript via a brace-balance
    # check (there is no JS parser in the stdlib — see js_braces_balanced).
    for rel in files:
        target = workdir / rel
        if not target.exists():
            fix.rejection_reason = f"patched file does not exist: {rel}"
            return fix
        patched = apply_diff_to_text(target.read_text(encoding="utf-8"), diff)
        if patched is None:
            fix.rejection_reason = f"diff does not apply cleanly to {rel}"
            return fix
        if target.suffix == ".py":
            diff_info: AstDiff = ast_diff(target.read_text(encoding="utf-8"), patched)
            if not diff_info.parses:
                fix.rejection_reason = f"patched code does not parse: {rel}"
                return fix
        elif target.suffix == ".js" and not js_braces_balanced(patched):
            fix.rejection_reason = f"patched code has unbalanced braces: {rel}"
            return fix
    fix.valid = True
    return fix


def propose_fix(
    model: Model,
    prompt: str,
    workdir: Path,
    suspect_files: list[str],
    temperature: float = 0.0,
) -> ProposedFix:
    """One model call -> extract -> validate. Returns the validation result."""
    output = model.complete(prompt, temperature=temperature)
    diff = extract_diff(output)
    return validate_patch(diff, workdir, suspect_files)
