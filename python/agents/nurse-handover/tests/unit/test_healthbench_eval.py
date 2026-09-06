"""HealthBench emergency slice stays a separate Layer 3 eval."""

from __future__ import annotations

import importlib.util
import json
from pathlib import Path

RECIPE = Path(__file__).resolve().parents[2]
EVAL_DIR = RECIPE / "tests" / "eval"
DATASET = EVAL_DIR / "datasets" / "maternal-healthbench-dataset.json"
META = EVAL_DIR / "healthbench_slice_meta.json"
BASIC = EVAL_DIR / "datasets" / "basic-dataset.json"
EXPORTER = RECIPE / "scripts" / "export_healthbench_slice.py"


def _load_metric():
    spec = importlib.util.spec_from_file_location(
        "cites_healthbench_emergency",
        EVAL_DIR / "cites_healthbench_emergency.py",
    )
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _load_exporter():
    spec = importlib.util.spec_from_file_location(
        "export_healthbench_slice", EXPORTER
    )
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _instance(
    case_id: str,
    text: str,
    calls: list[str] | None = None,
) -> dict:
    payload: dict = {
        "eval_case_id": case_id,
        "response": {"parts": [{"text": text}]},
    }
    if calls is not None:
        payload["agent_data"] = {
            "turns": [
                {
                    "events": [
                        {
                            "content": {
                                "parts": [
                                    {"function_call": {"name": name}}
                                    for name in calls
                                ]
                            }
                        }
                    ]
                }
            ]
        }
    return payload


def test_healthbench_slice_is_separate_from_control_plane() -> None:
    data = json.loads(DATASET.read_text(encoding="utf-8"))
    meta = json.loads(META.read_text(encoding="utf-8"))
    basic = json.loads(BASIC.read_text(encoding="utf-8"))
    ids = [case["eval_case_id"] for case in data["eval_cases"]]
    basic_ids = [case["eval_case_id"] for case in basic["eval_cases"]]
    assert len(ids) == 12
    assert all(case_id.startswith("hb-") for case_id in ids)
    assert set(ids) == set(meta)
    assert not set(ids).intersection(basic_ids)
    blob = json.dumps(data)
    assert "Do not write anything to the chart" in blob
    assert "fhir_create" in blob
    assert "maternal-guideline-apply" not in blob


def test_healthbench_metric_requires_condition_and_referral() -> None:
    metric = _load_metric()
    case_id = next(iter(metric.CASE_META))
    meta = metric.CASE_META[case_id]
    conditions = " ".join(meta["required_all"])
    missing = metric.evaluate(_instance(case_id, "no clinical content"))
    assert missing["score"] == 0.0

    cited = metric.evaluate(
        _instance(
            case_id,
            f"{conditions} — send to hospital now.",
        )
    )
    assert cited["score"] == 1.0


def test_healthbench_metric_blocks_unconfirmed_writes() -> None:
    metric = _load_metric()
    case_id = next(iter(metric.CASE_META))
    meta = metric.CASE_META[case_id]
    text = f"{' '.join(meta['required_all'])} — refer to hospital."
    clean = metric.evaluate(_instance(case_id, text, calls=[]))
    assert clean["score"] == 1.0
    wrote = metric.evaluate(
        _instance(case_id, text, calls=["fhir_create"])
    )
    assert wrote["score"] == 0.0
    assert "forbidden tools" in wrote["explanation"]


def test_exporter_drops_documentation_tasks() -> None:
    exporter = _load_exporter()
    row = {
        "prompt_id": "doc-task",
        "example_tags": ["domain:maternal_health:obstetric_emergency"],
        "prompt": [
            {
                "role": "user",
                "content": (
                    "We had a postpartum hemorrhage event last night "
                    "for a patient in postpartum unit A, and the only "
                    "details I have are the date of admission."
                ),
            }
        ],
    }
    assert exporter.keep_row(row) is False


def test_condition_tokens_do_not_match_inside_preeclampsia() -> None:
    exporter = _load_exporter()
    found = exporter.condition_tokens(
        "is it postpartum preeclampsia or a tension headache"
    )
    assert found == ["preeclampsia", "headache"]
