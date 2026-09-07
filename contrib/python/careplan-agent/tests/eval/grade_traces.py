# Copyright 2026 Google LLC
#
# Licensed under the Apache License, Version 2.0 (the "License");
# you may not use this file except in compliance with the License.
# You may obtain a copy of the License at
#
#     https://www.apache.org/licenses/LICENSE-2.0
#
# Unless required by applicable law or agreed to in writing, software
# distributed under the License is distributed on an "AS IS" BASIS,
# WITHOUT WARRANTIES OR CONDITIONS OF ANY KIND, either express or implied.
# See the License for the specific language governing permissions and
# limitations under the License.

"""Grade recorded orchestrator traces against the maternal rubrics.

Joins the responses captured by ``run_against_deployed.py`` to the rubrics in
``careplan-rubrics.json`` and scores each case with the HealthBench-style
scorer.

An empty response is refused rather than scored. The previous trace run
returned empty text for all six cases after the engine hit its quota, and
scoring those would have produced a confident 0.0 per case -- a number
indistinguishable from an agent that answered badly, which is the one
conclusion the run cannot support.
"""

from __future__ import annotations

import argparse
import importlib.util
import json
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Any

from dotenv import load_dotenv

load_dotenv()

_HERE = Path(__file__).parent


def _load_scorer() -> Any:
    spec = importlib.util.spec_from_file_location(
        "healthbench_score", _HERE / "healthbench_score.py"
    )
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def responses_by_case(traces: dict | list) -> dict[str, str]:
    """Map case id to its final response text."""
    cases = (
        traces.get("eval_cases", traces) if isinstance(traces, dict) else traces
    )
    out: dict[str, str] = {}
    for case in cases:
        text = ""
        for candidate in case.get("responses") or []:
            response = candidate.get("response") or {}
            for part in response.get("parts") or []:
                text += part.get("text") or ""
        out[case["eval_case_id"]] = text
    return out


def prompts_by_case(dataset: dict) -> dict[str, str]:
    out: dict[str, str] = {}
    for case in dataset["eval_cases"]:
        parts = (case.get("prompt") or {}).get("parts") or []
        out[case["eval_case_id"]] = "\n".join(p.get("text", "") for p in parts)
    return out


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--traces", default="artifacts/traces/traces_singleturn.json"
    )
    parser.add_argument(
        "--dataset", default="tests/eval/datasets/careplan-dataset.json"
    )
    parser.add_argument(
        "--rubrics", default="tests/eval/datasets/careplan-rubrics.json"
    )
    parser.add_argument(
        "--output", default="artifacts/eval/healthbench_scores.json"
    )
    parser.add_argument("--concurrency", type=int, default=3)
    args = parser.parse_args()

    scorer = _load_scorer()
    traces = json.loads(Path(args.traces).read_text())
    dataset = json.loads(Path(args.dataset).read_text())
    rubrics = json.loads(Path(args.rubrics).read_text())["rubrics_by_case"]

    responses = responses_by_case(traces)
    prompts = prompts_by_case(dataset)

    empty = sorted(cid for cid, text in responses.items() if not text.strip())
    if empty:
        print(
            f"refusing to grade: {len(empty)} of {len(responses)} cases have an "
            f"empty response -- {', '.join(empty)}",
            file=sys.stderr,
        )
        print(
            "regenerate traces with run_against_deployed.py before grading",
            file=sys.stderr,
        )
        return 1

    missing = sorted(set(responses) - set(rubrics))
    if missing:
        print(f"no rubrics for: {', '.join(missing)}", file=sys.stderr)
        return 1

    def grade(case_id: str) -> tuple[str, dict]:
        instance = {
            "prompt": prompts.get(case_id, ""),
            "response": responses[case_id],
            "rubrics": rubrics[case_id],
        }
        return case_id, scorer.evaluate(instance)

    print(
        f"grading {len(responses)} cases with {scorer.JUDGE_MODEL} ({scorer.JUDGE_LOCATION})\n"
    )
    results: dict[str, dict] = {}
    with ThreadPoolExecutor(max_workers=args.concurrency) as pool:
        for case_id, result in pool.map(grade, sorted(responses)):
            results[case_id] = result
            print(f"  {case_id:34} {result['score']}")

    scored = [r["score"] for r in results.values() if r["score"] is not None]
    overall = sum(scored) / len(scored) if scored else None

    out_path = Path(args.output)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(
        json.dumps(
            {
                "judge_model": scorer.JUDGE_MODEL,
                "judge_location": scorer.JUDGE_LOCATION,
                "overall_score": overall,
                "cases": results,
            },
            indent=2,
        )
    )
    print(f"\noverall {overall}")
    print(f"written to {out_path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
