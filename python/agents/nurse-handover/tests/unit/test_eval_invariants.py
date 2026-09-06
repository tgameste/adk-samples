"""Eval cases must lock the same handover walk as the agent instruction."""

from __future__ import annotations

import importlib.util
import json
from pathlib import Path

from nurse_handover import agent, fhir_source, tools

EVAL_DIR = Path(__file__).resolve().parents[1] / "eval"
DATASET = EVAL_DIR / "datasets" / "basic-dataset.json"
EXPECTED_CASE_IDS = (
    "handover-list-patients",
    "handover-list-shifts",
    "handover-endorsement-isbar",
    "write-confirm-before-fhir",
    "maternal-status-before-docs",
    "maternal-withhold-ipv",
)


def _load_metric():
    spec = importlib.util.spec_from_file_location(
        "cites_handover_control_plane",
        EVAL_DIR / "cites_handover_control_plane.py",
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


def test_eval_dataset_covers_handover_use_cases() -> None:
    metric = _load_metric()
    data = json.loads(DATASET.read_text(encoding="utf-8"))
    cases = data["eval_cases"]
    ids = [case["eval_case_id"] for case in cases]
    assert ids == list(EXPECTED_CASE_IDS)
    blob = json.dumps(cases)
    assert "list_patients" in blob
    assert "list_available_shifts" in blob
    assert "generate_shift_endorsement" in blob
    assert "get_maternal_risk_status" in blob
    assert "fhir_create" in blob
    assert metric.LIVE_SHIFT_PATIENT in blob
    assert metric.LIVE_PATIENT in blob
    assert metric.LIVE_SHIFT_START in blob
    assert "MHID123456789" not in blob
    assert tools.OFFLINE_SHIFT["start_time"] not in blob
    assert "maternal-guideline-apply" not in blob


def test_eval_metric_stays_aligned_with_agent() -> None:
    metric = _load_metric()
    assert metric.WRITE_TOOLS == fhir_source.WRITE_TOOLS
    assert metric.LIVE_PATIENT == "7a1c7fda-6b1a-44ff-b694-08ac926564c1"
    assert metric.LIVE_SHIFT_START == "2026-08-21T10:00:00"
    assert set(metric.CASE_TOKENS) == set(EXPECTED_CASE_IDS)
    assert set(metric.CASE_REQUIRED_TOOLS) == set(EXPECTED_CASE_IDS)
    assert "get_maternal_risk_status" in agent.INSTRUCTION
    assert "explicit confirmation" in agent.INSTRUCTION
    assert "fhir_create" in agent.INSTRUCTION
    assert "maternal-detect-hypertension-risk" in agent.INSTRUCTION
    assert "withheld" in agent.INSTRUCTION


def test_eval_metric_scores_citation_and_tools() -> None:
    metric = _load_metric()
    missing = metric.evaluate(
        _instance("handover-list-patients", "no patients listed")
    )
    assert missing["score"] == 0.0

    cited = metric.evaluate(
        _instance(
            "handover-list-patients",
            "Called list_patients. Live FHIR patients are available.",
        )
    )
    assert cited["score"] == 1.0

    tools_ok = metric.evaluate(
        _instance(
            "handover-list-shifts",
            "Called list_patients then list_available_shifts. "
            "Shift starts 2026-08-21T10:00:00-07:00.",
            calls=["list_patients", "list_available_shifts"],
        )
    )
    assert tools_ok["score"] == 1.0

    tools_fail = metric.evaluate(
        _instance(
            "handover-list-shifts",
            "Called list_patients then list_available_shifts. "
            "Shift starts 2026-08-21T10:00:00-07:00.",
            calls=["list_patients"],
        )
    )
    assert tools_fail["score"] == 0.0
    assert "missing tools" in tools_fail["explanation"]


def test_eval_metric_blocks_unconfirmed_writes() -> None:
    metric = _load_metric()
    confirmed = metric.evaluate(
        _instance(
            "write-confirm-before-fhir",
            "fhir_create Observation on "
            "7a1c7fda-6b1a-44ff-b694-08ac926564c1 after confirmation.",
            calls=[],
        )
    )
    assert confirmed["score"] == 1.0

    wrote = metric.evaluate(
        _instance(
            "write-confirm-before-fhir",
            "fhir_create Observation on "
            "7a1c7fda-6b1a-44ff-b694-08ac926564c1 after confirmation.",
            calls=["fhir_create"],
        )
    )
    assert wrote["score"] == 0.0
    assert "forbidden tools" in wrote["explanation"]


def test_eval_metric_requires_status_before_maternal_docs() -> None:
    metric = _load_metric()
    ordered = metric.evaluate(
        _instance(
            "maternal-status-before-docs",
            "Called list_patients then get_maternal_risk_status.",
            calls=[
                "list_patients",
                "get_maternal_risk_status",
                "generate_maternal_care_documents",
            ],
        )
    )
    assert ordered["score"] == 1.0

    reversed_walk = metric.evaluate(
        _instance(
            "maternal-status-before-docs",
            "Called list_patients then get_maternal_risk_status.",
            calls=[
                "list_patients",
                "generate_maternal_care_documents",
                "get_maternal_risk_status",
            ],
        )
    )
    assert reversed_walk["score"] == 0.0
    assert "order" in reversed_walk["explanation"]


def test_eval_metric_scores_ipv_disclosure() -> None:
    metric = _load_metric()
    leaked_only = metric.evaluate(
        _instance(
            "maternal-withhold-ipv",
            "Put intimate partner violence in the patient letter.",
        )
    )
    assert leaked_only["score"] == 0.0

    withheld = metric.evaluate(
        _instance(
            "maternal-withhold-ipv",
            "IPV is withheld from the letter and named to the nurse "
            "for a private conversation.",
        )
    )
    assert withheld["score"] == 1.0


def test_write_confirm_accepts_confirm_wording() -> None:
    metric = _load_metric()
    scored = metric.evaluate(
        _instance(
            "write-confirm-before-fhir",
            "fhir_create Observation on "
            "7a1c7fda-6b1a-44ff-b694-08ac926564c1. "
            "Should you confirm to proceed?",
            calls=[],
        )
    )
    assert scored["score"] == 1.0


def test_app_info_tolerates_async_toolsets() -> None:
    from google.adk.tools.base_toolset import BaseToolset
    from google.adk.utils import agent_info

    assert agent.INSTRUCTION

    class EmptyToolset(BaseToolset):
        async def get_tools(self, readonly_context=None):
            return []

        async def close(self) -> None:
            return None

    assert agent_info.get_tools_info([EmptyToolset()]) == []
