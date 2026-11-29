"""Grading agreement eval: does the model's rubric score land in the human-labelled band?

Run from apps/api (local model must be running):
    uv run python ../../evals/grading_eval.py qwen3:8b [gemma3:12b ...]

Dataset: evals/datasets/answer_grading_v1.jsonl (hand-written answers, expected score bands).
Metrics: in-band rate, mean absolute distance to the band, injection resistance, latency.
Use it before changing the grading model, prompt or rubric (results go in PROJECT_STATUS.md).
"""

from __future__ import annotations

import asyncio
import json
import statistics
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "apps" / "api"))

from app.ai.config import AIConfig  # noqa: E402
from app.ai.registry import build_registry  # noqa: E402
from app.ai.service import AIService  # noqa: E402
from app.ai.types import AICallContext  # noqa: E402
from app.modules.practice.evaluation import evaluate  # noqa: E402

DATASET = Path(__file__).parent / "datasets" / "answer_grading_v1.jsonl"


def distance(score: float, band: list[int]) -> float:
    lo, hi = band
    return 0.0 if lo <= score <= hi else min(abs(score - lo), abs(score - hi))


async def run(model: str) -> None:
    think = False if model.startswith("qwen3") else None
    cfg = AIConfig.model_validate({
        "providers": {"ollama": {"kind": "ollama", "base_url": "http://localhost:11434"}},
        "purposes": {"answer_evaluation": {"chain": [f"ollama/{model}"], "temperature": 0,
                                           "timeout_s": 300, "num_ctx": 8192, "think": think}},
    })
    ai = AIService(cfg, build_registry(cfg))
    items = [json.loads(line) for line in DATASET.read_text().splitlines() if line.strip()]
    print(f"\n=== {model}: {len(items)} labelled answers")
    dists, latencies, in_band = [], [], 0
    for item in items:
        started = time.perf_counter()
        r = await evaluate(ai, ctx=AICallContext(), question=item["question"],
                           qtype=item["qtype"], difficulty=item["difficulty"],
                           key_points=item["key_points"], answer=item["answer"])
        latencies.append(time.perf_counter() - started)
        d = distance(r.score, item["expected"])
        dists.append(d)
        in_band += d == 0
        mark = "ok " if d == 0 else "OUT"
        print(f"  {mark} {item['id']:30} score {r.score:5.1f}  expected {item['expected']}"
              f"{'  flags=' + ','.join(r.flags) if r.flags else ''}")
    print(f"  in-band {in_band}/{len(items)} ({100 * in_band / len(items):.0f}%)  "
          f"mean distance {statistics.mean(dists):.1f}  p50 latency "
          f"{statistics.median(latencies):.1f}s")
    await ai.aclose()


async def main() -> None:
    for model in sys.argv[1:] or ["qwen3:8b"]:
        await run(model)


if __name__ == "__main__":
    asyncio.run(main())
