"""Offline tests for the FHIR data source rendering and guards."""

from datetime import datetime

import pytest
from nurse_handover import fhir_source

PATIENT = {
    "id": "c3bf7460-d608-4d73-b2d2-62fd4ef9b39b",
    "gender": "female",
    "birthDate": "1988-04-12",
    "name": [{"family": "Nguyen", "given": ["Anh"]}],
}

CONDITION = {
    "code": {"text": "Pregnancy"},
    "clinicalStatus": {"coding": [{"display": "Active"}]},
    "onsetDateTime": "2026-07-12",
}

ENCOUNTER = {
    "type": [{"text": "Initial prenatal / pregnancy confirmation visit"}],
    "class": {"display": "ambulatory"},
    "status": "finished",
    "reasonCode": [{"text": "Pregnancy confirmation"}],
    "period": {
        "start": "2026-07-12T10:30:00-07:00",
        "end": "2026-07-12T11:15:00-07:00",
    },
}

TEMPERATURE = {
    "category": [{"coding": [{"display": "Vital Signs"}]}],
    "code": {"text": "Body temperature"},
    "effectiveDateTime": "2026-07-12T10:30:00-07:00",
    "status": "final",
    "valueQuantity": {"value": 36.8, "unit": "Cel"},
}

BLOOD_PRESSURE = {
    "category": [{"coding": [{"display": "Vital Signs"}]}],
    "code": {"text": "Blood pressure panel"},
    "effectiveDateTime": "2026-04-15T09:00:00-07:00",
    "status": "final",
    "component": [
        {
            "code": {"text": "Systolic blood pressure"},
            "valueQuantity": {"value": 122, "unit": "mmHg"},
        },
        {
            "code": {"text": "Diastolic blood pressure"},
            "valueQuantity": {"value": 78, "unit": "mmHg"},
        },
    ],
}

HIV_SCREEN = {
    "category": [{"coding": [{"display": "Laboratory"}]}],
    "code": {"text": "HIV 1 and 2 Ab+Ag"},
    "effectiveDateTime": "2026-07-12T10:30:00-07:00",
    "status": "final",
    "valueCodeableConcept": {"text": "Negative"},
}


@pytest.mark.parametrize(
    "patient_id",
    [
        "c3bf7460-d608-4d73-b2d2-62fd4ef9b39b",
        "Patient/c3bf7460-d608-4d73-b2d2-62fd4ef9b39b",
        "abc.123",
    ],
)
def test_validate_patient_id_accepts_valid_ids(patient_id: str) -> None:
    assert fhir_source.validate_patient_id(patient_id).startswith(
        ("c3bf7460", "abc")
    )


@pytest.mark.parametrize(
    "patient_id",
    [
        "../../../etc/passwd",
        "abc&_count=999",
        "abc def",
        "",
        "x" * 65,
    ],
)
def test_validate_patient_id_rejects_unsafe_ids(patient_id: str) -> None:
    """Traversal and query-injection shaped ids must never reach FHIR."""

    with pytest.raises(ValueError):
        fhir_source.validate_patient_id(patient_id)


def test_observation_value_handles_choice_types() -> None:
    assert fhir_source.observation_value(TEMPERATURE) == "36.8 Cel"
    assert fhir_source.observation_value(HIV_SCREEN) == "Negative"
    assert (
        fhir_source.observation_value(BLOOD_PRESSURE)
        == "Systolic blood pressure 122 mmHg; "
        "Diastolic blood pressure 78 mmHg"
    )
    assert fhir_source.observation_value({}) == "No recorded value"


def test_observation_value_handles_date_valued_results() -> None:
    """Estimated delivery date and LMP are valueDateTime, not quantities."""

    assert (
        fhir_source.observation_value({"valueDateTime": "2027-02-21"})
        == "2027-02-21"
    )
    assert (
        fhir_source.observation_value(
            {"valueRange": {"low": {"value": 1, "unit": "wk"}}}
        )
        == "1 wk to ?"
    )


def test_build_narrative_includes_clinical_detail() -> None:
    narrative = fhir_source.build_narrative(
        patient=PATIENT,
        conditions=[CONDITION],
        allergies=[],
        encounters=[ENCOUNTER],
        observations=[TEMPERATURE, HIV_SCREEN, BLOOD_PRESSURE],
        start_time=datetime.fromisoformat("2026-07-12T10:30:00-07:00"),
        end_time=datetime.fromisoformat("2026-07-12T11:15:00-07:00"),
    )

    assert "Anh Nguyen" in narrative
    assert "Pregnancy" in narrative
    assert "No known allergies recorded." in narrative
    assert "Body temperature: 36.8 Cel" in narrative
    assert "HIV 1 and 2 Ab+Ag: Negative" in narrative
    # Observations are ordered chronologically, oldest first.
    assert narrative.index("Blood pressure panel") < narrative.index(
        "Body temperature"
    )


def test_build_narrative_reports_absent_data_explicitly() -> None:
    """Empty sections must say so rather than silently disappear."""

    narrative = fhir_source.build_narrative(
        patient=PATIENT,
        conditions=[],
        allergies=[],
        encounters=[],
        observations=[],
        start_time=datetime.fromisoformat("2026-07-12T10:30:00-07:00"),
        end_time=datetime.fromisoformat("2026-07-12T11:15:00-07:00"),
    )

    assert "None recorded in the medical record." in narrative
    assert "No encounter recorded for this window." in narrative
    assert "No observations were recorded during this period." in narrative


def test_medication_request_mapping() -> None:
    orders = fhir_source.render_medication_orders(
        [
            {
                "medicationCodeableConcept": {"text": "Folic acid 5mg"},
                "authoredOn": "2026-07-12",
                "status": "active",
                "requester": {"display": "Dr. Robert"},
                "dosageInstruction": [{"text": "One tablet daily"}],
            }
        ]
    )

    assert orders[0]["Drug/Generic Item"] == "Folic acid 5mg"
    assert orders[0]["OrderedBy"] == "Dr. Robert"
    assert orders[0]["Instructions/Notes"] == "One tablet daily"


def test_as_utc_makes_naive_and_aware_comparable() -> None:
    """Encounter periods are offset-aware; offline shifts are naive."""

    naive = datetime.fromisoformat("2026-07-12T17:30:00")
    aware = datetime.fromisoformat("2026-07-12T10:30:00-07:00")

    assert fhir_source.as_utc(naive) == fhir_source.as_utc(aware)


def test_is_configured_follows_environment(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.delenv("FHIR_MCP_URL", raising=False)
    monkeypatch.delenv("FHIR_MCP_COMMAND", raising=False)
    assert not fhir_source.is_configured()

    monkeypatch.setenv("FHIR_MCP_URL", "http://localhost:8080/mcp")
    assert fhir_source.is_configured()


def test_fhir_tool_surface_is_pinned() -> None:
    """Pins the langcare MCP surface so widening it stays a deliberate act.

    The write verbs are expected to be on: the agent now offers fhir_create
    and fhir_update so the nurse can log observations, append notes, and
    correct records via the same conversation. If a future change adds a
    verb (fhir_patch, fhir_delete, fhir_transaction, ...), this test forces
    the reviewer to update the pin here explicitly.
    """

    assert fhir_source.READ_ONLY_TOOLS == (
        "fhir_read",
        "fhir_search",
        "patient_chart_review",
        "pregnancy_risk_assessment",
    )
    assert fhir_source.WRITE_TOOLS == (
        "fhir_create",
        "fhir_update",
        "fhir_patch",
    )
    assert fhir_source.ALL_TOOLS == (
        fhir_source.READ_ONLY_TOOLS + fhir_source.WRITE_TOOLS
    )
