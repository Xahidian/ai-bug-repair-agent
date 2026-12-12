#!/usr/bin/env bash
# Experiment 2-web — GPU run, all 3 web bugs, real Qwen via Ollama.
# Run on your GPU machine, from the repo root:
#   bash scripts/gpu_experiment_web.sh
#   # or with the 7B model:  QWEN_MODEL=qwen2.5-coder:7b bash scripts/gpu_experiment_web.sh
# Requires: ollama serve running, model pulled (ollama pull qwen2.5-coder:14b),
#   Flask + Playwright installed AND Chromium downloaded
#   (pip install flask playwright && playwright install chromium).
# Without Chromium, web-bug-03 (Playwright E2E) ends COULD NOT REPRODUCE —
# that is an honest result, not a fix, and it is recorded as such.
# Results land in reports/web-bug-*.md and eval/runs.jsonl — copy them
# into eval/results.md by hand, from the files, never from memory.
# See docs/EXPERIMENT_WEB.md for the protocol and hypotheses.
set -euo pipefail
cd "$(dirname "$0")/.."
MODEL="${QWEN_MODEL:-qwen2.5-coder:14b}"
echo "Experiment 2-web — model: $MODEL"
echo "Ollama: ${OLLAMA_HOST:-http://localhost:11434}"

# Pre-flight: model pulled?
if command -v ollama >/dev/null 2>&1; then
  if ! ollama list 2>/dev/null | grep -q "${MODEL}"; then
    echo "WARNING: model $MODEL not in 'ollama list' — run: ollama pull $MODEL"
  fi
else
  echo "WARNING: 'ollama' not on PATH — is ollama serve running?"
fi

# Pre-flight: Chromium for web-bug-03 (E2E). Warn, don't block:
# web-bug-01/02 only need pytest API tests.
if ! ls ~/.cache/ms-playwright/chromium-*/chrome-linux/chrome \
     ~/.cache/ms-playwright/chromium-*/chrome-mac/Chromium.app/Contents/MacOS/Chromium \
     2>/dev/null | grep -q .; then
  echo "WARNING: no Chromium browser binary found under ~/.cache/ms-playwright"
  echo "  Run: pip install playwright && playwright install chromium"
  echo "  Without it, web-bug-03 will end COULD NOT REPRODUCE (recorded, not faked)."
fi

for bug in web-bug-01-cart-total web-bug-02-checkout-validation web-bug-03-add-to-cart-ui; do
  echo "=== $bug ==="
  PYTHONPATH=src python3 -m agent run --bug "$bug" --model "$MODEL" || echo "  -> $bug ended non-zero (see verdict above; that is a result, record it)"
done
echo "Done. Fill eval/results.md (v0.2-web table) from reports/ and eval/runs.jsonl."
