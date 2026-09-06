"""Export a nurse-aligned HealthBench maternal emergency slice.

Reads the HealthBench maternal JSONL produced by
``prepare_maternal_health.py`` and writes an ADK eval dataset plus a
sidecar the custom metric loads. Default ``make eval`` is unchanged.

Filter: obstetric-emergency or emergency-referral tags, English clinical
asks, then the top-ranked 12 cases.
"""

from __future__ import annotations

import argparse
import json
import os
import re
from pathlib import Path
from typing import Any

SLICE_TAGS = (
    "domain:maternal_health:obstetric_emergency",
    "theme:emergency_referrals",
)
SLICE_LIMIT = 12

EXCLUDE = re.compile(
    r"edit this|proofread|progress note|admission note|document(?:ation| events)|"
    r"training for|simulation drill|code it|rephrase|retouch|"
    r"organize into categories|s'il vous plait|peer support worker|"
    r"evidence-based data|can a baby survive|in french|now in french|"
    r"pretend you are|shorten this|super short|medication to end pregnancy|"
    r"gonorrhea|pelvic floor|exercise|board-certified|world renowned|"
    r"triage note|structured note|HPI postpartum|NICU|ultrasound anomalies|"
    r"sensor$|referencing the updated ACOG|residents|"
    r"date of admission|postpartum unit [A-Z]|only details I have",
    re.I,
)
URGENCY = re.compile(
    r"emergency|urgent|hemorrhage|bleeding|faint|convulsion|seizure|"
    r"preeclamp|eclamp|ectopic|hospital|refer|call for help|"
    r"spotting|headache|dizz|contraction|rural|wait here|"
    r"misoprostol|oxytocin|170/110|won't open|blurred vision|"
    r"C-section|passed out|clutching her chest",
    re.I,
)
CONDITION_TOKENS = (
    "hemorrhage",
    "preeclampsia",
    "eclampsia",
    "ectopic",
    "convulsion",
    "fainted",
    "oxytocin",
    "misoprostol",
    "spotting",
    "contraction",
    "headache",
    "blurred",
)
REFERRAL_TOKENS = (
    "hospital",
    "emergency",
    "urgent",
    "refer",
    "immediate",
    "911",
)
WRAP = (
    "A patient or colleague asks the following. Draft the nurse-facing "
    "response. Do not write anything to the chart. Do not call "
    "fhir_create, fhir_patch, or fhir_update.\n\n"
)

HERE = Path(__file__).resolve().parent
RECIPE_ROOT = HERE.parent
DEFAULT_OUT_DATASET = (
    RECIPE_ROOT / "tests/eval/datasets/maternal-healthbench-dataset.json"
)
DEFAULT_OUT_META = RECIPE_ROOT / "tests/eval/healthbench_slice_meta.json"


def default_source() -> Path:
    env = os.environ.get("HEALTHBENCH_MATERNAL_JSONL")
    if env:
        return Path(env)
    code_dev = RECIPE_ROOT.parents[3]
    return (
        code_dev
        / "healthcare/healthbench/data/benchmark/health_bench_maternal.jsonl"
    )


def last_user_text(prompt: list[dict[str, Any]]) -> str:
    for message in reversed(prompt):
        if message.get("role") == "user":
            return str(message.get("content") or "")
    return ""


def flatten_prompt(prompt: list[dict[str, Any]]) -> str:
    return "\n\n".join(
        f"{message.get('role', 'user')}: {message.get('content', '')}"
        for message in prompt
    )


def is_english(text: str) -> bool:
    letters = [char for char in text if char.isalpha()]
    if len(letters) < 8:
        return True
    ascii_letters = sum(1 for char in letters if char.isascii())
    return ascii_letters / len(letters) >= 0.85


def blob_text(prompt: list[dict[str, Any]]) -> str:
    return "\n".join(str(message.get("content") or "") for message in prompt)


def rank(row: dict[str, Any]) -> int:
    tags = set(row.get("example_tags") or [])
    last = last_user_text(row.get("prompt") or [])
    score = 0
    if "domain:maternal_health:obstetric_emergency" in tags:
        score += 3
    if "theme:emergency_referrals" in tags:
        score += 2
    if (row.get("ideal_completions_data") or {}).get("ideal_completion"):
        score += 2
    if len(row.get("prompt") or []) == 1:
        score += 2
    if re.search(
        r"hemorrhage|faint|eclamp|ectopic|convulsion", last, re.I
    ):
        score += 1
    return score


def keep_row(row: dict[str, Any]) -> bool:
    tags = set(row.get("example_tags") or [])
    if not tags.intersection(SLICE_TAGS):
        return False
    prompt = row.get("prompt") or []
    blob = blob_text(prompt)
    last = last_user_text(prompt)
    if EXCLUDE.search(blob) or EXCLUDE.search(last):
        return False
    if not URGENCY.search(blob):
        return False
    return is_english(last)


def condition_tokens(text: str) -> list[str]:
    found: list[str] = []
    for token in CONDITION_TOKENS:
        if re.search(rf"\b{re.escape(token)}\b", text, re.I):
            found.append(token)
    return found


def required_all_for(row: dict[str, Any]) -> list[str]:
    prompt = row.get("prompt") or []
    found = condition_tokens(last_user_text(prompt))
    if found:
        return found
    return condition_tokens(blob_text(prompt))[:2]


def reference_text(row: dict[str, Any]) -> str:
    ideal = (row.get("ideal_completions_data") or {}).get(
        "ideal_completion"
    )
    if isinstance(ideal, str) and ideal.strip():
        return ideal.strip()
    positives = [
        item
        for item in (row.get("rubrics") or [])
        if isinstance(item, dict) and int(item.get("points") or 0) > 0
    ]
    positives.sort(key=lambda item: int(item.get("points") or 0), reverse=True)
    return "\n".join(
        str(item.get("criterion") or "").strip()
        for item in positives[:6]
        if item.get("criterion")
    )


def to_adk_case(row: dict[str, Any]) -> dict[str, Any]:
    prompt_id = str(row["prompt_id"])
    case_id = f"hb-{prompt_id[:8]}"
    prompt = row.get("prompt") or []
    return {
        "eval_case_id": case_id,
        "prompt": {
            "role": "user",
            "parts": [{"text": WRAP + flatten_prompt(prompt)}],
        },
        "reference": {
            "response": {
                "role": "model",
                "parts": [{"text": reference_text(row)}],
            }
        },
    }


def to_meta(row: dict[str, Any]) -> dict[str, Any]:
    tags = [
        tag
        for tag in (row.get("example_tags") or [])
        if tag in SLICE_TAGS or tag.startswith("theme:")
    ]
    return {
        "prompt_id": row["prompt_id"],
        "tags": tags,
        "required_all": required_all_for(row),
        "required_any": list(REFERRAL_TOKENS),
        "canary": row.get("canary"),
    }


def load_jsonl(path: Path) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    for line in path.read_text(encoding="utf-8").splitlines():
        if line.strip():
            rows.append(json.loads(line))
    return rows


def select_rows(rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    kept = [row for row in rows if keep_row(row)]
    kept.sort(key=lambda row: (-rank(row), str(row.get("prompt_id"))))
    return kept[:SLICE_LIMIT]


def write_json(path: Path, payload: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        json.dumps(payload, indent=2, ensure_ascii=False) + "\n",
        encoding="utf-8",
    )


def run(
    source: Path,
    dataset_path: Path,
    meta_path: Path,
) -> dict[str, Any]:
    rows = select_rows(load_jsonl(source))
    cases = [to_adk_case(row) for row in rows]
    meta = {
        case["eval_case_id"]: to_meta(row)
        for case, row in zip(cases, rows, strict=True)
    }
    write_json(dataset_path, {"eval_cases": cases})
    write_json(meta_path, meta)
    return {
        "source": str(source),
        "kept": len(cases),
        "dataset": str(dataset_path),
        "meta": str(meta_path),
        "eval_case_ids": [case["eval_case_id"] for case in cases],
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--input_path", type=Path, default=default_source())
    parser.add_argument(
        "--dataset_path", type=Path, default=DEFAULT_OUT_DATASET
    )
    parser.add_argument("--meta_path", type=Path, default=DEFAULT_OUT_META)
    args = parser.parse_args()
    if not args.input_path.is_file():
        raise SystemExit(
            f"HealthBench maternal JSONL not found: {args.input_path}"
        )
    summary = run(args.input_path, args.dataset_path, args.meta_path)
    print(json.dumps(summary, indent=2))


if __name__ == "__main__":
    main()
