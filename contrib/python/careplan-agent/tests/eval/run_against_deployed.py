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

"""Run the eval dataset against the *deployed* engine and emit gradeable traces.

`agents-cli eval submit` would do this server-side, but the managed path needs
the `evaluationExperiments` API, which this project does not have — it 404s
with "Method not found" rather than a permission error. `agents-cli eval
generate` is the other built-in option, and it runs the agent locally, which
grades the code on your laptop rather than the thing serving traffic. For an
agent whose behaviour depends on FHIR reachability and a skills registry, those
are different systems, so this script drives the deployed engine instead.

Two trace files come out, because the metrics disagree about shape: the
multi-turn metrics want `agent_data` with the full tool trajectory, and
single-turn metrics reject any case carrying `agent_data` at all. Same runs,
projected two ways, so neither grade run 400s.
"""

from __future__ import annotations

import argparse
import json
import os
import random
import re
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any

import google.auth
import google.auth.transport.requests
import requests

PROJECT_NUMBER = os.getenv("GOOGLE_CLOUD_PROJECT_NUMBER", "689632009240")
REGION = os.getenv("GOOGLE_CLOUD_LOCATION", "us-central1")
ENGINE_ID = os.getenv("CAREPLAN_ENGINE_ID", "4038415499111956480")
ROOT_AGENT_ID = "careplan_orchestrator"

# The Agent Engine sessions API is rate-quota'd per project and region, and
# every query creates a session, so the quota is shared across concurrent
# cases rather than being per-case. It also reports exhaustion two different
# ways: sometimes RESOURCE_EXHAUSTED, sometimes a bare `500 INTERNAL` with no
# hint, which is the same condition wearing a different hat. Treating only the
# explicit one as retryable gives up on most of the failures.
_QUOTA_MARKERS = (
    "resource has been exhausted",
    "resource_exhausted",
    "quota",
    "429",
    "rate limit",
    "internal error encountered",
    "500 internal",
    "503",
    "unavailable",
    "deadline exceeded",
    # A 200 that carried neither events nor an error is not a real answer.
    # It is the same quota condition failing even to announce itself, so it
    # gets retried rather than recorded as "the agent said nothing".
    "empty stream",
)

# Serialises the backoff itself. The quota is regional, so once one worker has
# been told to wait, the others racing ahead only deepen the hole; this makes
# a pause observed by one worker apply to all of them.
_quota_gate = threading.Event()
_quota_gate.set()
_quota_lock = threading.Lock()


def _clock(seconds: float) -> str:
    return (datetime.now() + timedelta(seconds=seconds)).strftime("%H:%M:%S")


def is_retryable(message: str) -> bool:
    lowered = message.lower()
    return any(marker in lowered for marker in _QUOTA_MARKERS)


def server_retry_delay(message: str) -> float | None:
    """Honour a server-supplied delay when the error carries one.

    Google APIs return `RetryInfo` as `retryDelay: "37s"`. Guessing a backoff
    when the service has already told you how long to wait just means waiting
    the wrong amount.
    """
    match = re.search(
        r"retry[_ ]?delay['\"]?\s*[:=]\s*['\"]?(\d+(?:\.\d+)?)s", message, re.I
    )
    if match:
        return float(match.group(1))
    match = re.search(r"retry after (\d+(?:\.\d+)?)\s*s", message, re.I)
    return float(match.group(1)) if match else None


def backoff_delay(
    attempt: int, base: float, cap: float, hinted: float | None
) -> float:
    """Exponential backoff with full jitter, floored by any server hint.

    Full jitter rather than a fixed ramp because every worker is bouncing off
    the same regional quota; without it they retry in lockstep and re-exhaust
    it the instant it frees up.
    """
    window = min(cap, base * (2 ** (attempt - 1)))
    return max(hinted or 0.0, random.uniform(base, window))


_ENDPOINT = (
    f"https://{REGION}-aiplatform.googleapis.com/v1beta1"
    f"/projects/{PROJECT_NUMBER}/locations/{REGION}"
    f"/reasoningEngines/{ENGINE_ID}"
)


def _session() -> tuple[requests.Session, dict[str, str]]:
    credentials, _ = google.auth.default(
        scopes=["https://www.googleapis.com/auth/cloud-platform"]
    )
    credentials.refresh(google.auth.transport.requests.Request())
    return requests.Session(), {
        "Authorization": f"Bearer {credentials.token}",
        "Content-Type": "application/json",
    }


def _prompt_text(case: dict) -> str:
    parts = (case.get("prompt") or {}).get("parts") or []
    return "\n".join(p.get("text", "") for p in parts)


def _stream_once(case: dict, timeout: int) -> dict[str, Any]:
    """One attempt at driving a case. Retry policy lives in `stream_case`."""
    session, headers = _session()
    body = {
        "class_method": "async_stream_query",
        "input": {
            "user_id": f"eval-{case['eval_case_id']}",
            "message": _prompt_text(case),
        },
    }
    response = session.post(
        f"{_ENDPOINT}:streamQuery?alt=sse",
        headers=headers,
        json=body,
        stream=True,
        timeout=timeout,
    )
    if response.status_code >= 400:
        # Carry the body: the status line alone rarely says whether this is
        # quota or something permanent, and that decides whether we retry.
        raise _Transient(f"HTTP {response.status_code}: {response.text[:300]}")

    events: list[dict] = []
    errors: list[str] = []
    for line in response.iter_lines():
        if not line:
            continue
        raw = line.decode()
        raw = raw[6:] if raw.startswith("data: ") else raw
        try:
            event = json.loads(raw)
        except json.JSONDecodeError:
            continue
        # The engine reports failures inside a 200 stream, and spells the
        # field `errorMessage` — reading only snake_case here makes a run that
        # produced nothing look like a run that produced no tool calls.
        failure = event.get("errorMessage") or event.get("error_message")
        if failure:
            errors.append(str(failure))
        if event.get("content"):
            events.append(event)

    return {"case": case, "events": events, "errors": errors}


class _Transient(RuntimeError):
    """A failure worth another attempt."""


def stream_case(
    case: dict,
    timeout: int,
    attempts: int = 8,
    base: float = 20.0,
    cap: float = 480.0,
) -> dict[str, Any]:
    """Drive one eval case, waiting out quota exhaustion rather than failing.

    An empty stream counts as a failure. The engine answers 200 and then
    reports the error inside the body, so a run that never started is
    indistinguishable from a run that produced nothing unless you check.
    """
    case_id = case["eval_case_id"]
    last = ""

    for attempt in range(1, attempts + 1):
        # Wait out any pause another worker is already serving.
        _quota_gate.wait()
        try:
            run = _stream_once(case, timeout)
            if run["events"]:
                if attempt > 1:
                    print(f"  {case_id}: recovered on attempt {attempt}")
                return run
            last = (
                run["errors"][0] if run["errors"] else "empty stream, no error"
            )
        except (_Transient, requests.RequestException) as exc:
            last = str(exc)

        if not is_retryable(last):
            print(f"  {case_id}: not retryable — {last[:160]}")
            return {"case": case, "events": [], "errors": [last]}

        if attempt == attempts:
            break

        delay = backoff_delay(attempt, base, cap, server_retry_delay(last))
        # Hold the gate so sibling workers stop hammering the same quota.
        with _quota_lock:
            was_open = _quota_gate.is_set()
            if was_open:
                _quota_gate.clear()
        print(
            f"  {case_id}: quota exhausted at {datetime.now():%H:%M:%S} "
            f"(attempt {attempt}/{attempts}) — sleeping {delay:.0f}s, "
            f"retry at {_clock(delay)}"
        )
        try:
            time.sleep(delay)
        finally:
            if was_open:
                _quota_gate.set()

    print(f"  {case_id}: gave up after {attempts} attempts — {last[:160]}")
    return {"case": case, "events": [], "errors": [last]}


def _final_text(events: list[dict]) -> str:
    """Last text-bearing event is the agent's answer, per the ADK trace model."""
    for event in reversed(events):
        texts = [
            p["text"]
            for p in (event.get("content") or {}).get("parts", [])
            if p.get("text")
        ]
        if texts:
            return "\n".join(texts)
    return ""


def to_multi_turn(run: dict) -> dict:
    """Project a run into an `agent_data` case for the multi-turn metrics."""
    case = run["case"]
    trace_events: list[dict] = [
        {"author": "user", "content": {"parts": case["prompt"]["parts"]}}
    ]
    for event in run["events"]:
        content = event.get("content") or {}
        parts = content.get("parts") or []
        if not parts:
            continue
        # A function_response is authored by the tool, not the agent that
        # requested it; mislabelling it makes the trajectory read as though the
        # agent answered its own tool calls.
        is_tool = any(p.get("function_response") for p in parts)
        trace_events.append(
            {
                "author": "tool"
                if is_tool
                else event.get("author") or ROOT_AGENT_ID,
                "content": {"parts": parts},
            }
        )

    out = {
        "eval_case_id": case["eval_case_id"],
        "agent_data": {
            "agents": {ROOT_AGENT_ID: {"agent_id": ROOT_AGENT_ID}},
            "turns": [{"turn_index": 0, "events": trace_events}],
        },
    }
    if case.get("rubric_groups"):
        out["rubric_groups"] = case["rubric_groups"]
    return out


def to_single_turn(run: dict) -> dict:
    """Project a run into a prompt/responses case for the single-turn metrics."""
    case = run["case"]
    out = {
        "eval_case_id": case["eval_case_id"],
        "prompt": case["prompt"],
        "responses": [
            {
                "response": {
                    "role": "model",
                    "parts": [{"text": _final_text(run["events"])}],
                }
            }
        ],
    }
    if case.get("rubric_groups"):
        out["rubric_groups"] = case["rubric_groups"]
    return out


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--dataset", default="tests/eval/datasets/careplan-dataset.json"
    )
    parser.add_argument("--output", default="artifacts/traces")
    # Default 1: the sessions quota is per project and region, so parallel
    # cases compete for it and the run finishes slower for having raced.
    parser.add_argument("--concurrency", type=int, default=1)
    parser.add_argument("--timeout", type=int, default=900)
    parser.add_argument("--attempts", type=int, default=8)
    parser.add_argument("--base-delay", type=float, default=20.0)
    parser.add_argument("--max-delay", type=float, default=480.0)
    args = parser.parse_args()

    cases = json.loads(Path(args.dataset).read_text())["eval_cases"]
    print(
        f"Running {len(cases)} cases against engine {ENGINE_ID} "
        f"(concurrency {args.concurrency}, up to {args.attempts} attempts each)"
    )
    started = time.monotonic()

    def run_one(case: dict) -> dict[str, Any]:
        return stream_case(
            case, args.timeout, args.attempts, args.base_delay, args.max_delay
        )

    with ThreadPoolExecutor(max_workers=args.concurrency) as pool:
        runs = list(pool.map(run_one, cases))

    print(
        f"\nCompleted in {timedelta(seconds=int(time.monotonic() - started))}"
    )

    failed = 0
    for run in runs:
        tools = sum(
            1
            for e in run["events"]
            for p in (e.get("content") or {}).get("parts", [])
            if p.get("function_call")
        )
        status = f"{len(run['events'])} events, {tools} tool calls"
        if run["errors"]:
            status += f"  FAILED: {run['errors'][0][:140]}"
            failed += 1
        elif not run["events"]:
            status += "  FAILED: empty stream, no error reported"
            failed += 1
        print(f"  {run['case']['eval_case_id']}: {status}")

    if failed:
        # Grading a trace of a run that never happened yields a confident score
        # for nothing, so make the shortfall loud rather than writing the files
        # and letting the numbers speak for cases that never executed.
        print(f"\n{failed}/{len(runs)} cases did not produce a usable trace.")

    out_dir = Path(args.output)
    out_dir.mkdir(parents=True, exist_ok=True)
    multi = out_dir / "traces_multiturn.json"
    single = out_dir / "traces_singleturn.json"
    multi.write_text(
        json.dumps({"eval_cases": [to_multi_turn(r) for r in runs]}, indent=2)
    )
    single.write_text(
        json.dumps({"eval_cases": [to_single_turn(r) for r in runs]}, indent=2)
    )
    print(f"\nWrote {multi}\nWrote {single}")


if __name__ == "__main__":
    main()
