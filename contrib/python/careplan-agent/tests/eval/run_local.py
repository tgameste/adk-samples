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

"""Run the eval dataset against the orchestrator in-process.

A local stand-in for ``run_against_deployed.py``, for when the deployed engine
is unavailable. It writes the same trace files, so ``grade_traces.py`` cannot
tell the difference.

The two are not equivalent evidence and the output says so. This path exercises
the same agent code, model, FHIR MCP endpoint, and skill registry, but not the
deployed container, its service account, or its packaged dependencies -- so it
can confirm a reasoning defect and cannot confirm a deployment is healthy.

Cases run one at a time. The point of the exercise is the agent's behaviour, and
a run that trips model-side rate limits produces truncated trajectories that
look like reasoning failures.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import os
import random
import time
from pathlib import Path
from typing import Any

os.environ.setdefault("GOOGLE_GENAI_USE_VERTEXAI", "true")

from dotenv import load_dotenv

load_dotenv()

from google.adk.runners import InMemoryRunner  # noqa: E402
from google.genai import types  # noqa: E402

APP_NAME = "careplan_eval"
USER_ID = "eval-local"
_RETRYABLE = ("RESOURCE_EXHAUSTED", "429", "500 INTERNAL", "503", "UNAVAILABLE")


def _is_retryable(err: BaseException) -> bool:
    text = str(err)
    return any(marker in text for marker in _RETRYABLE)


def _part_dict(part: Any) -> dict | None:
    """Project an ADK part into the plain dict the trace format uses."""
    if getattr(part, "text", None):
        return {"text": part.text}
    call = getattr(part, "function_call", None)
    if call is not None:
        return {
            "function_call": {
                "name": getattr(call, "name", ""),
                "args": dict(getattr(call, "args", {}) or {}),
            }
        }
    response = getattr(part, "function_response", None)
    if response is not None:
        # Tool payloads are large and the rubrics never read them; keep the
        # name so the trajectory stays legible.
        return {"function_response": {"name": getattr(response, "name", "")}}
    return None


async def _run_case(case: dict, attempts: int, base: float) -> dict[str, Any]:
    from app.agent import root_agent

    prompt = "\n".join(
        p.get("text", "") for p in (case.get("prompt") or {}).get("parts") or []
    )
    case_id = case["eval_case_id"]

    for attempt in range(1, attempts + 1):
        runner = InMemoryRunner(agent=root_agent, app_name=APP_NAME)
        try:
            session = await runner.session_service.create_session(
                app_name=APP_NAME, user_id=USER_ID
            )
            events: list[dict] = []
            final_text = ""
            async for event in runner.run_async(
                user_id=USER_ID,
                session_id=session.id,
                new_message=types.Content(
                    role="user", parts=[types.Part(text=prompt)]
                ),
            ):
                content = getattr(event, "content", None)
                if content is None:
                    continue
                parts = [
                    projected
                    for part in (content.parts or [])
                    if (projected := _part_dict(part)) is not None
                ]
                if not parts:
                    continue
                events.append(
                    {"author": getattr(event, "author", ""), "parts": parts}
                )
                if getattr(event, "author", "") != "user":
                    for part in parts:
                        if "text" in part:
                            final_text = part["text"]
            return {
                "eval_case_id": case_id,
                "prompt": prompt,
                "final_text": final_text,
                "events": events,
            }
        except Exception as err:
            if attempt == attempts or not _is_retryable(err):
                raise
            delay = min(base * 2 ** (attempt - 1), 240.0) * (
                0.5 + random.random()
            )
            print(
                f"  {case_id}: {type(err).__name__} (attempt {attempt}/"
                f"{attempts}) — sleeping {delay:.0f}s"
            )
            time.sleep(delay)
    raise RuntimeError("unreachable")


def to_single_turn(run: dict) -> dict:
    return {
        "eval_case_id": run["eval_case_id"],
        "prompt": {"role": "user", "parts": [{"text": run["prompt"]}]},
        "responses": [
            {
                "response": {
                    "role": "model",
                    "parts": [{"text": run["final_text"]}],
                }
            }
        ],
    }


def to_multi_turn(run: dict) -> dict:
    return {
        "eval_case_id": run["eval_case_id"],
        "agent_data": {
            "agents": {
                "careplan_orchestrator": {"agent_id": "careplan_orchestrator"}
            },
            "turns": [
                {
                    "turn_index": 0,
                    "events": [
                        {
                            "author": e["author"],
                            "content": {"parts": e["parts"]},
                        }
                        for e in run["events"]
                    ],
                }
            ],
        },
    }


async def _main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--dataset", default="tests/eval/datasets/careplan-dataset.json"
    )
    parser.add_argument("--output", default="artifacts/traces-local")
    parser.add_argument("--attempts", type=int, default=5)
    parser.add_argument("--base-delay", type=float, default=15.0)
    parser.add_argument("--only", default="", help="run a single case id")
    args = parser.parse_args()

    dataset = json.loads(Path(args.dataset).read_text())
    cases = dataset["eval_cases"]
    if args.only:
        cases = [c for c in cases if c["eval_case_id"] == args.only]
        if not cases:
            print(f"no case named {args.only}")
            return 1

    out = Path(args.output)
    out.mkdir(parents=True, exist_ok=True)

    def flush(runs: list[dict]) -> None:
        """Persist after every case.

        A six-case run takes minutes and has been lost twice to interruption.
        Writing only at the end throws away every completed case when that
        happens, which is the expensive half of the work.
        """
        (out / "traces_singleturn.json").write_text(
            json.dumps(
                {"eval_cases": [to_single_turn(r) for r in runs]}, indent=2
            )
        )
        (out / "traces_multiturn.json").write_text(
            json.dumps(
                {"eval_cases": [to_multi_turn(r) for r in runs]}, indent=2
            )
        )

    print(
        f"running {len(cases)} cases in-process (model {os.getenv('MODEL_NAME')})\n"
    )
    runs: list[dict] = []
    failures: list[str] = []
    for case in cases:
        case_id = case["eval_case_id"]
        started = time.monotonic()
        try:
            run = await _run_case(case, args.attempts, args.base_delay)
        except Exception as err:
            failures.append(case_id)
            print(
                f"  {case_id:34} FAILED — {type(err).__name__}: {str(err)[:120]}"
            )
            continue
        runs.append(run)
        flush(runs)
        chars = len(run["final_text"])
        calls = sum(
            1 for e in run["events"] for p in e["parts"] if "function_call" in p
        )
        flag = "" if chars else "  <-- EMPTY"
        print(
            f"  {case_id:34} {time.monotonic() - started:6.1f}s  "
            f"{calls:2} tool calls  {chars:5} chars{flag}"
        )

    flush(runs)
    print(f"\nwrote {len(runs)} traces to {out}")
    if failures:
        print(f"failed: {', '.join(failures)}")
    return 1 if failures else 0


if __name__ == "__main__":
    raise SystemExit(asyncio.run(_main()))
