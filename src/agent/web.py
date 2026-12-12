"""Web support for v0.2-web: reproduce, localise and verify web bugs.

The v0.1 pipeline works on plain Python (pytest + ``ast``). A web
app adds two things:

1. **Two reproducers.** An API bug is reproduced by a pytest API
   test (Flask test client, no browser). A UI bug can only be
   reproduced by a Playwright E2E test driving a real browser.
   :func:`reproduce_web` runs the right one and records which was
   used — and if Playwright / Chromium is missing, the E2E path
   fails *gracefully* with a clear message instead of crashing,
   and the run reports COULD NOT REPRODUCE rather than claiming
   a UI fix was verified.
2. **Web localisation.** A failing API test has no stack frame in
   the app code (the assertion fails in the test, not the handler),
   so the v0.1 stack-trace scoring finds nothing. Instead we map
   the endpoint in the test (``/api/cart``) to its Flask handler
   (``get_cart``) via the route decorators in the AST, then follow
   the call graph to the helper that does the work
   (``calculate_cart_total``). For a UI bug we map the clicked
   element in the E2E test (``[data-testid="add-to-cart-1"]``) to
   the JavaScript function that handles it. JavaScript is sliced
   with simple, honest regex + brace matching — no invented JS
   parser, and no tree-sitter dependency (it is not installed).
"""

from __future__ import annotations

import ast
import os
import re
from dataclasses import dataclass
from pathlib import Path

from .localise import (
    FunctionInfo,
    RepoIndex,
    Suspect,
    build_index,
    rank_suspects,
    slice_function,
)
from .reproduce import TestResult, extract_stack_frames, reproduce

# ---------------------------------------------------------------------------
# Playwright availability
# ---------------------------------------------------------------------------


def playwright_available() -> tuple[bool, str]:
    """Is a Playwright E2E run possible here?

    Returns ``(True, "")`` or ``(False, reason)``. Two things must
    both be true: the ``playwright`` package is installed *and* a
    Chromium browser binary is present. A missing browser is the
    common case (``playwright install chromium`` was never run) and
    is reported plainly — it is an environment gap, not a bug.
    """
    try:
        import playwright  # noqa: F401
    except ImportError:
        return False, "Playwright package is not installed (pip install playwright)"
    candidates: list[Path] = []
    browsers_path = os.environ.get("PLAYWRIGHT_BROWSERS_PATH")
    if browsers_path:
        candidates.append(Path(browsers_path))
    candidates.append(Path.home() / ".cache" / "ms-playwright")
    for base in candidates:
        if not base.exists():
            continue
        for pattern in (
            "chromium-*/chrome-linux/chrome",
            "chromium-*/chrome-mac/Chromium.app/Contents/MacOS/Chromium",
            "chromium-*/chrome-win/chrome.exe",
        ):
            if list(base.glob(pattern)):
                return True, ""
    return False, (
        "no Playwright Chromium browser installed "
        "(run: pip install playwright && playwright install chromium)"
    )


# ---------------------------------------------------------------------------
# Reproduce a web bug
# ---------------------------------------------------------------------------


@dataclass
class WebReproduction:
    """What :func:`reproduce_web` found, and how it found it."""

    result: TestResult
    reproducer: str  # "pytest-api" | "playwright-e2e" | "playwright-e2e (unavailable)"
    e2e_available: bool
    e2e_note: str = ""


def reproduce_web(
    test_node: str,
    workdir: Path,
    kind: str = "api",
    e2e_test: str = "",
    timeout: int = 120,
) -> WebReproduction:
    """Reproduce a web bug via its configured reproducer.

    ``kind="api"`` runs the pytest API test (Flask test client).
    ``kind="e2e"`` runs the Playwright E2E test — or, if no browser
    is available, returns a failed result that says so, without
    running anything and without crashing.
    """
    if kind == "e2e":
        available, reason = playwright_available()
        if not available:
            note = f"Playwright E2E unavailable: {reason}"
            result = TestResult(
                exit_code=2,
                stdout="",
                stderr=note,
                duration_s=0.0,
                passed=False,
                failed_tests=[],
                assertion=note,
                stack_trace=note,
            )
            return WebReproduction(result, "playwright-e2e (unavailable)", False, note)
        node = e2e_test or test_node
        result = reproduce(node, workdir, timeout=timeout)
        return WebReproduction(result, "playwright-e2e", True)
    result = reproduce(test_node, workdir, timeout=timeout)
    return WebReproduction(result, "pytest-api", playwright_available()[0])


# ---------------------------------------------------------------------------
# Endpoint -> handler (Flask routes, via ast)
# ---------------------------------------------------------------------------

_ENDPOINT_RE = re.compile(r'["\'](/api/[^"\']*)["\']')


def route_handlers(source: str) -> dict[str, str]:
    """Map route path -> handler name from ``@app.route`` decorators.

    Handles ``@app.route("/api/cart")``, ``@app.get(...)`` and
    ``@app.post(...)``. Returns {} if the file does not parse.
    """
    try:
        tree = ast.parse(source)
    except SyntaxError:
        return {}
    routes: dict[str, str] = {}
    for node in ast.walk(tree):
        if not isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            continue
        for dec in node.decorator_list:
            func = dec.func if isinstance(dec, ast.Call) else None
            if func is None or not isinstance(func, ast.Attribute):
                continue
            if func.attr not in {"route", "get", "post", "put", "delete", "patch"}:
                continue
            if not dec.args or not isinstance(dec.args[0], ast.Constant):
                continue
            routes[str(dec.args[0].value)] = node.name
    return routes


def endpoints_in_test(test_source: str) -> list[str]:
    """Every ``/api/...`` path mentioned in a test file, in order."""
    seen: list[str] = []
    for match in _ENDPOINT_RE.finditer(test_source):
        path = match.group(1)
        if path not in seen:
            seen.append(path)
    return seen


# ---------------------------------------------------------------------------
# JavaScript slicing (regex + brace matching — no JS parser)
# ---------------------------------------------------------------------------

_JS_FUNC_RES = (
    re.compile(r"^(?:async\s+)?function\s+([A-Za-z_$][\w$]*)\s*\("),
    re.compile(r"^const\s+([A-Za-z_$][\w$]*)\s*=\s*(?:async\s+)?function\s*\("),
    re.compile(r"^const\s+([A-Za-z_$][\w$]*)\s*=\s*(?:async\s+)?\([^)]*\)\s*=>"),
    re.compile(r"^([A-Za-z_$][\w$]*)\s*:\s*(?:async\s+)?function\s*\("),
)


def js_functions(source: str) -> list[dict]:
    """Top-level JS functions: name, start/end line, source slice.

    Finds ``function name(``, ``const name = function(`` and
    ``const name = (...) =>`` forms, then brace-matches to the end
    of the body. Nested functions are not listed separately — the
    enclosing slice is what the model needs.
    """
    lines = source.splitlines()
    found: list[dict] = []
    for i, line in enumerate(lines):
        stripped = line.strip()
        name = None
        for pattern in _JS_FUNC_RES:
            match = pattern.match(stripped)
            if match:
                name = match.group(1)
                break
        if name is None:
            continue
        # Brace-match from the first "{" on or after this line.
        depth = 0
        started = False
        end = i
        for j in range(i, len(lines)):
            for ch in lines[j]:
                if ch == "{":
                    depth += 1
                    started = True
                elif ch == "}":
                    depth -= 1
            if started and depth == 0:
                end = j
                break
        else:
            end = len(lines) - 1
        found.append(
            {
                "name": name,
                "start_line": i + 1,
                "end_line": end + 1,
                "slice": "\n".join(lines[i : end + 1]),
            }
        )
    return found


def slice_js_function(source: str, name: str) -> str:
    """Source slice of the JS function ``name``, or "" if not found."""
    for func in js_functions(source):
        if func["name"] == name:
            return str(func["slice"])
    return ""


def js_function_for_selector(source: str, selector: str) -> dict | None:
    """The JS function whose body mentions ``selector``.

    ``selector`` is a ``data-testid`` value or element id from the
    failing E2E test, e.g. ``add-to-cart-1`` or ``cart-count``.
    Returns the function dict from :func:`js_functions`, or None.
    """
    funcs = js_functions(source)
    for i, line in enumerate(source.splitlines(), start=1):
        if selector in line:
            for func in funcs:
                if func["start_line"] <= i <= func["end_line"]:
                    return func
    return None


# ---------------------------------------------------------------------------
# Web localisation: endpoint -> handler -> helper, plus JS when relevant
# ---------------------------------------------------------------------------


def extract_test_function_source(test_source: str, test_node: str) -> str:
    """Source of just the failing test function, not the whole file.

    The whole test file mentions every endpoint in the app, which
    would score every handler. Only the failing test's own calls
    say which endpoint is under test.
    """
    test_name = test_node.split("::")[-1]
    lines = test_source.splitlines()
    start = None
    for i, line in enumerate(lines):
        if line.startswith(f"def {test_name}("):
            start = i
            break
    if start is None:
        return test_source
    end = len(lines)
    for j in range(start + 1, len(lines)):
        if lines[j].startswith("def ") or lines[j].startswith("class "):
            end = j
            break
    return "\n".join(lines[start:end])


def _test_name_words(test_node: str) -> set[str]:
    """Words (len >= 3) from the failing test's node id."""
    return {w.lower() for w in re.split(r"[^A-Za-z0-9]+", test_node) if len(w) >= 3}


def _reachable_functions(
    index: RepoIndex, handler: FunctionInfo, max_depth: int = 3
) -> set[str]:
    """Names reachable from ``handler`` through the call graph."""
    seen: set[str] = set()
    frontier = [handler.name]
    for _ in range(max_depth):
        nxt: list[str] = []
        for name in frontier:
            for func in index.functions.get(name, []):
                for callee in func.calls:
                    if callee not in seen and callee != handler.name:
                        seen.add(callee)
                        nxt.append(callee)
        frontier = nxt
    return seen


def js_callers(funcs: list[dict]) -> dict[str, list[str]]:
    """For each JS function name, the other JS functions that call it."""
    names = [f["name"] for f in funcs]
    callers: dict[str, list[str]] = {name: [] for name in names}
    for func in funcs:
        body = str(func["slice"])
        for name in names:
            if name == func["name"]:
                continue
            if re.search(rf"\b{re.escape(name)}\s*\(", body):
                callers[name].append(str(func["name"]))
    return callers


def rank_web_suspects(
    index: RepoIndex,
    workdir: Path,
    test_node: str,
    test_source: str,
    error_text: str = "",
    stack_frames: list[dict] | None = None,
    js_files: list[str] | None = None,
    top_n: int = 3,
) -> list[Suspect]:
    """Rank suspects for a web bug.

    Scoring, on top of the v0.1 stack-trace ranking:
      +3  handler that serves an endpoint the failing test calls
      +2  a function reachable from that handler (it does the work)
      +1  per test-name word in the function name (e.g. "cart"+"total")
      +3  JS function handling the element the E2E test clicks
      +1  JS function that calls a +3 JS suspect (call-graph bonus)

    Test files are never suspects. Returns the top ``top_n`` with
    code slices (Python via ``ast``, JS via the regex slicer).
    """
    scores: dict[str, int] = {}
    reasons: dict[str, list[str]] = {}
    funcs_by_key: dict[str, FunctionInfo] = {}

    def add(func: FunctionInfo, points: int, reason: str) -> None:
        key = f"{func.path}::{func.name}"
        scores[key] = scores.get(key, 0) + points
        reasons.setdefault(key, []).append(reason)
        funcs_by_key[key] = func

    # 1. v0.1 ranking (stack trace, test name, error words) as a base.
    base = rank_suspects(
        index,
        stack_frames or [],
        test_name=test_node,
        error_text=error_text,
        repo_root=workdir,
        top_n=10,
    )
    for suspect in base:
        add(suspect.function, suspect.score, "; ".join(suspect.reasons))

    words = _test_name_words(test_node)
    failing_test_source = extract_test_function_source(test_source, test_node)

    # 2. Endpoint -> handler -> reachable helpers.
    for rel, funcs in index.by_file.items():
        if "test" in Path(rel).name or not rel.endswith(".py"):
            continue
        source = (workdir / rel).read_text(encoding="utf-8", errors="ignore")
        routes = route_handlers(source)
        for endpoint in endpoints_in_test(failing_test_source):
            handler_name = routes.get(endpoint)
            if handler_name is None:
                continue
            handler = next((f for f in funcs if f.name == handler_name), None)
            if handler is None:
                continue
            add(handler, 3, f"serves endpoint {endpoint} called by the failing test")
            for callee_name in _reachable_functions(index, handler):
                for target in index.functions.get(callee_name, []):
                    if "test" in Path(target.path).name:
                        continue
                    add(
                        target,
                        2,
                        f"reachable from handler {handler.name} for {endpoint}",
                    )

    # Test-name word bonus (Python functions only here; JS below).
    for key, func in list(funcs_by_key.items()):
        if func.path.endswith(".js"):
            continue
        hits = [w for w in words if w in func.name.lower()]
        if hits:
            scores[key] = scores.get(key, 0) + len(hits)
            reasons.setdefault(key, []).append(
                f"name matches test words: {', '.join(sorted(hits))}"
            )

    # 3. JS: the element the E2E test touches -> its handler function.
    for js_rel in js_files or []:
        js_path = workdir / js_rel
        if not js_path.exists():
            continue
        js_source = js_path.read_text(encoding="utf-8", errors="ignore")
        funcs = js_functions(js_source)
        callers = js_callers(funcs)
        selectors = re.findall(r'data-testid="([^"]+)"', failing_test_source)
        selectors += re.findall(r"#([\w-]+)", failing_test_source)
        strong_js: list[str] = []
        for selector in dict.fromkeys(selectors):
            # Try the full selector, then shorter prefixes
            # ("add-to-cart-1" -> "add-to-cart"), because the JS
            # wires a family of buttons, not one id.
            variants = [selector]
            while "-" in variants[-1]:
                variants.append(variants[-1].rsplit("-", 1)[0])
            match = None
            for variant in variants:
                match = js_function_for_selector(js_source, variant)
                if match is not None:
                    break
            if match is None:
                continue
            func = FunctionInfo(
                name=str(match["name"]),
                path=js_rel,
                start_line=int(match["start_line"]),
                end_line=int(match["end_line"]),
            )
            add(func, 3, f"handles element '{selector}' in the failing E2E test")
            strong_js.append(str(match["name"]))
        # JS call-graph bonus: callers of a +3 JS suspect.
        for name in strong_js:
            for caller in callers.get(name, []):
                target = next((f for f in funcs if f["name"] == caller), None)
                if target is None:
                    continue
                func = FunctionInfo(
                    name=str(target["name"]),
                    path=js_rel,
                    start_line=int(target["start_line"]),
                    end_line=int(target["end_line"]),
                )
                add(func, 1, f"calls {name}")
        # JS test-name word bonus.
        for func_dict in funcs:
            key = f"{js_rel}::{func_dict['name']}"
            if key not in scores:
                continue
            hits = [w for w in words if w in str(func_dict["name"]).lower()]
            if hits:
                scores[key] = scores.get(key, 0) + len(hits)
                reasons.setdefault(key, []).append(
                    f"name matches test words: {', '.join(sorted(hits))}"
                )

    ranked: list[Suspect] = []
    for key, score in sorted(scores.items(), key=lambda kv: -kv[1]):
        func = funcs_by_key[key]
        code_slice = ""
        target = workdir / func.path
        if target.exists():
            source = target.read_text(encoding="utf-8", errors="ignore")
            if func.path.endswith(".js"):
                code_slice = slice_js_function(source, func.name)
            else:
                try:
                    code_slice = slice_function(source, func)
                except SyntaxError:
                    code_slice = ""
        ranked.append(
            Suspect(
                function=func,
                score=score,
                reasons=reasons.get(key, []),
                code_slice=code_slice,
            )
        )
    return ranked[:top_n]


def web_prompt_context(
    endpoints: list[str],
    handler: str,
    js_slice: str = "",
) -> str:
    """Extra prompt section for a web bug: endpoint, handler, JS slice."""
    lines = ["Web context:"]
    if endpoints:
        lines.append(f"- Endpoints called by the failing test: {', '.join(endpoints)}")
    if handler:
        lines.append(f"- Backend handler: {handler}")
    if js_slice:
        lines.append("- Relevant frontend code (the bug may be here, not in Python):")
        lines.append(js_slice)
    return "\n".join(lines)


def find_web_files(workdir: Path) -> list[str]:
    """JS files in the work copy, repo-relative (for JS localisation)."""
    return sorted(
        str(p.relative_to(workdir))
        for p in workdir.rglob("*.js")
        if "__pycache__" not in p.parts
    )


def build_web_suspects(
    workdir: Path,
    test_node: str,
    test_source: str,
    rep: TestResult,
) -> list[Suspect]:
    """One call: index the work copy and rank web suspects for a bug."""
    index = build_index(workdir)
    frames = extract_stack_frames(rep.stdout + rep.stderr)
    return rank_web_suspects(
        index,
        workdir,
        test_node=test_node,
        test_source=test_source,
        error_text=rep.assertion,
        stack_frames=frames,
        js_files=find_web_files(workdir),
    )
