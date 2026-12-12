#!/usr/bin/env bash
# Experiment 2 — GPU run, all 3 bugs, real Qwen via Ollama.
# Run on your GPU machine, from the repo root:
#   bash scripts/gpu_experiment.sh
#   # or with the 7B model:  QWEN_MODEL=qwen2.5-coder:7b bash scripts/gpu_experiment.sh
# Requires: ollama serve running, model pulled (ollama pull qwen2.5-coder:14b).
# Results land in reports/<bug>.md and eval/runs.jsonl — copy them
# into eval/results.md by hand, from the files, never from memory.
set -euo pipefail
cd "$(dirname "$0")/.."
MODEL="${QWEN_MODEL:-qwen2.5-coder:14b}"
echo "Experiment 2 — model: $MODEL"
echo "Ollama: ${OLLAMA_HOST:-http://localhost:11434}"
for bug in bug-01-boundary bug-02-logic bug-03-validation; do
  echo "=== $bug ==="
  PYTHONPATH=src python3 -m agent run --bug "$bug" --model "$MODEL" || echo "  -> $bug ended non-zero (see verdict above; that is a result, record it)"
done
echo "Done. Fill eval/results.md from reports/ and eval/runs.jsonl."
