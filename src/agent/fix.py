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
    """Extract the first ```diff fence, or '' if there is none."""
    match = DIFF_FENCE_RE.search(model_output)
    return match.group(1).strip() if match else ""


def parse_diff_files(diff: str) -> list[str]:
    """File paths from ``--- a/path`` / ``+++ b/path`` lines."""
    files: list[str] = []
    for line in diff.splitlines():
        if line.startswith("+++ b/"):
            files.append(line[6:].strip())
    return files


def apply_diff_to_text(original: str, diff: str) -> str | None:
    """Apply a unified diff to text. Returns None if it does not apply.

    Pure-Python, line-based application (no git needed in the
    disposable work copy). Context lines must match exactly.
    """
    lines = original.splitlines()
    out: list[str] = []
    pos = 0
    hunks = re.split(r"^@@.*@@$", diff, flags=re.MULTILINE)
    # Re-parse hunks with their headers for line numbers.
    headers = re.findall(r"^@@ -(\d+)(?:,(\d+))? \+(\d+)(?:,(\d+))? @@", diff, flags=re.MULTILINE)
    if not headers:
        return None
    # hunks[0] is the preamble (---/+++ lines); hunks[i+1] is hunk i.
    for i, header in enumerate(headers):
        start = int(header[0]) - 1
        body = hunks[i + 1] if i + 1 < len(hunks) else ""
        if start < pos:
            return None
        out.extend(lines[pos:start])
        pos = start
        for line in body.splitlines():
            if line.startswith(" "):
                if pos >= len(lines) or lines[pos] != line[1:]:
                    return None
                out.append(lines[pos])
                pos += 1
            elif line.startswith("-"):
                if pos >= len(lines) or lines[pos] != line[1:]:
                    return None
                pos += 1
            elif line.startswith("+"):
                out.append(line[1:])
            elif line == "" or line.startswith("\\"):
                continue
            else:
                return None
    out.extend(lines[pos:])
    return "\n".join(out) + ("\n" if original.endswith("\n") else "")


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
