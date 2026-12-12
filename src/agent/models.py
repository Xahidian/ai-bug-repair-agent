"""Model abstraction — open models only, via Ollama.

v0.1 uses a local open model (Qwen2.5-Coder) served by Ollama on
the user's GPU. No closed API model is called anywhere in this
codebase: there is no OpenAI / Anthropic client, no API key, and no
code path that sends source code to a third-party service.

``OllamaModel`` talks to Ollama's OpenAI-compatible endpoint
(``{OLLAMA_HOST}/v1/chat/completions``) with only the Python
standard library, so ``requests`` / ``httpx`` are not required.
``MockModel`` is a test double: it returns a canned, known-correct
patch for the 3 seeded examples, labelled as such, so the pipeline
can be tested in CI with no GPU and no Ollama running. It must
never be presented as a real model result.
"""

from __future__ import annotations

import json
import os
import urllib.request
from dataclasses import dataclass
from typing import Protocol

DEFAULT_MODEL = os.environ.get("QWEN_MODEL", "qwen2.5-coder:14b")
DEFAULT_HOST = os.environ.get("OLLAMA_HOST", "http://localhost:11434")
# Fallback host for vLLM / Ollama-compatible servers.
BASE_URL = os.environ.get("OPENAI_BASE_URL", f"{DEFAULT_HOST}/v1")

# Mock patches for the 3 seeded examples only. These are the known
# correct fixes, used to test the pipeline end-to-end without a GPU.
# They are NOT model output and must not be reported as such.
MOCK_PATCHES: dict[str, str] = {
    "bug-01-boundary": """```diff
--- a/src/shop.py
+++ b/src/shop.py
@@ -10,3 +10,3 @@
 def is_adult(age: int) -> bool:
     \"\"\"True for adults: age 18 and over.\"\"\"
-    return age > 18
+    return age >= 18
```""",
    "bug-02-logic": """```diff
--- a/src/shop.py
+++ b/src/shop.py
@@ -15,3 +15,3 @@
 def apply_discount(total: float, percent: float) -> float:
     \"\"\"Apply a percentage discount, e.g. 10 -> 10% off.\"\"\"
-    return total * (1 + percent / 100)
+    return total * (1 - percent / 100)
```""",
    "bug-03-validation": """```diff
--- a/src/shop.py
+++ b/src/shop.py
@@ -25,5 +25,5 @@
 def checkout(email: str, items: list[str]) -> str:
     \"\"\"Place an order. Raises ValueError for an empty/invalid email.\"\"\"
-    if not items:
+    if not email or "@" not in email:
         raise ValueError("email must not be empty")
     if not items:
```""",
    # v0.2-web: canned patches for the seeded web bugs. Paths are
    # relative to the webshop-mini work copy (app.py, static/app.js).
    "web-bug-01-cart-total": """```diff
--- a/app.py
+++ b/app.py
@@ -41,10 +41,10 @@
 def calculate_cart_total(cart: dict[int, int]) -> float:
     \"\"\"Cart total: price * quantity, summed over every line.\"\"\"
     total = 0.0
     for product_id, qty in cart.items():
         product = find_product(product_id)
         if product is None:
             continue
-        total += product["price"]
+        total += product["price"] * qty
     return total
```""",
    "web-bug-02-checkout-validation": """```diff
--- a/app.py
+++ b/app.py
@@ -117,5 +117,5 @@
     try:
-        pass  # validate_checkout(email, address) — seeded bug: validation skipped
+        validate_checkout(email, address)
     except ValueError as exc:
         return jsonify({"error": str(exc)}), 400
     CART.clear()
```""",
    "web-bug-03-add-to-cart-ui": """```diff
--- a/static/app.js
+++ b/static/app.js
@@ -16,5 +16,5 @@
   if (!response.ok) return;
   const data = await response.json();
-  // updateCartCount(data.total_items); — seeded bug: cart count never updates
+  updateCartCount(data.total_items);
   updateCartTotal(data.total);
 }
```""",
}


class Model(Protocol):
    """One interface for every model backend."""

    name: str

    def complete(self, prompt: str, temperature: float = 0.0) -> str:
        """Return the model's raw text reply to ``prompt``."""
        ...


@dataclass
class OllamaModel:
    """Qwen2.5-Coder (or any Ollama model) via an OpenAI-style endpoint."""

    name: str = DEFAULT_MODEL
    base_url: str = BASE_URL
    timeout_s: int = 300

    def complete(self, prompt: str, temperature: float = 0.0) -> str:
        body = json.dumps(
            {
                "model": self.name,
                "messages": [{"role": "user", "content": prompt}],
                "temperature": temperature,
                # Reasoning models spend tokens thinking before the
                # diff; without a generous cap they return empty
                # content. Env override for smaller local models.
                "max_tokens": int(os.environ.get("MODEL_MAX_TOKENS", "4000")),
                "stream": False,
            }
        ).encode()
        headers = {"Content-Type": "application/json"}
        api_key = os.environ.get("OPENAI_API_KEY")
        if api_key:
            headers["Authorization"] = f"Bearer {api_key}"
        req = urllib.request.Request(
            f"{self.base_url.rstrip('/')}/chat/completions",
            data=body,
            headers=headers,
            method="POST",
        )
        try:
            # Some free gateways truncate the body (IncompleteRead);
            # retry once before giving up.
            for attempt in range(2):
                try:
                    with urllib.request.urlopen(req, timeout=self.timeout_s) as resp:
                        payload = json.loads(resp.read().decode())
                    break
                except Exception:
                    if attempt == 1:
                        raise
        except Exception as exc:
            raise RuntimeError(
                f"Ollama request failed ({self.base_url}, model {self.name}): {exc}. "
                "Is Ollama running? See README.md (ollama pull "
                f"{self.name})."
            ) from exc
        choices = payload.get("choices") or []
        if not choices:
            raise RuntimeError(f"Ollama returned no choices: {payload!r:.200}")
        content = (choices[0].get("message") or {}).get("content")
        # Empty/null content (e.g. reasoning budget exhausted) is a
        # no-diff reply the pipeline can retry, not a crash.
        return content if isinstance(content, str) else ""


@dataclass
class MockModel:
    """Test double. Returns the canned patch for a seeded bug id.

    The bug id is passed in the prompt by the CLI (``Bug: <id>``);
    if no canned patch matches, it returns an empty diff.
    """

    name: str = "mock-model (canned patches for seeded examples only)"

    def complete(self, prompt: str, temperature: float = 0.0) -> str:
        for bug_id, patch in MOCK_PATCHES.items():
            if bug_id in prompt:
                return patch
        return "```diff\n```\n"
