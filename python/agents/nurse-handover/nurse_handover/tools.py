"""Nurse handover agent tools."""

import json
import os
import pathlib
from datetime import UTC, datetime
from typing import Any

from google import genai
from google.adk.tools.tool_context import ToolContext
from google.genai import types

from nurse_handover import fhir_source, maternal, summary

PATIENT_FILE_DIR = pathlib.Path(__file__).parent / "data"

# Shift covered by the bundled offline record, used when no FHIR MCP endpoint
# is configured.
OFFLINE_SHIFT = {
    "start_time": "2024-06-07T07:30:00",
    "end_time": "2024-06-07T19:30:00",
    "description": "Bundled offline sample shift",
}


def _session_model(tool_context: ToolContext, key: str, env: str) -> str:
    """Read a model name from session state, falling back to env."""

    value = tool_context.state.get(key) or os.environ.get(
        env, "gemini-3.5-flash"
    )
    tool_context.state[key] = value
    return value


def _offline_patients() -> list[dict[str, Any]]:
    """Patients backed by the bundled sample records."""

    return [
        {"id": path.stem, "display": path.stem, "source": "offline-sample"}
        for path in sorted(PATIENT_FILE_DIR.glob("*.txt"))
    ]


async def list_patients(tool_context: ToolContext) -> dict[str, Any]:
    """List all patients the authenticated nurse can report on.

    Returns:
        A list of patients with their IDs and display names.
    """

    if not fhir_source.is_configured():
        patients = _offline_patients()
        tool_context.state["patients"] = patients
        return {
            "success": "Patients found.",
            "source": "offline-sample",
            "patients": patients,
        }

    try:
        patients = [
            patient.as_dict() for patient in await fhir_source.list_patients()
        ]
    except Exception as exc:
        return {"error": f"Could not reach the FHIR service: {exc}"}

    if not patients:
        return {"error": "No patients found in the FHIR store."}

    tool_context.state["patients"] = patients
    return {
        "success": "Patients found.",
        "source": "fhir",
        "patients": patients,
    }


async def list_available_shifts(
    tool_context: ToolContext,
    patient: str = "",
) -> dict[str, Any]:
    """List care periods available for reporting.

    Args:
        patient: Optional patient ID to restrict the results to.

    Returns:
        A list of shift start and end times.
    """

    if not fhir_source.is_configured():
        shifts = [OFFLINE_SHIFT]
        tool_context.state["shifts"] = shifts
        return {
            "success": "Shifts found.",
            "source": "offline-sample",
            "shifts": shifts,
        }

    try:
        shifts = [
            shift.as_dict()
            for shift in await fhir_source.list_shifts(patient or None)
        ]
    except ValueError as exc:
        return {"error": str(exc)}
    except Exception as exc:
        return {"error": f"Could not reach the FHIR service: {exc}"}

    if not shifts:
        return {"error": "No encounters found for the requested patient."}

    tool_context.state["shifts"] = shifts
    return {"success": "Shifts found.", "source": "fhir", "shifts": shifts}


def _is_known_patient(patient: str, tool_context: ToolContext) -> bool:
    """Check the patient against the set the nurse has already been shown.

    Guards the offline path against a model-supplied ID escaping the data
    directory, and keeps FHIR queries scoped to patients the nurse listed.
    """

    known = tool_context.state.get("patients") or []
    return any(entry.get("id") == patient for entry in known)


async def _offline_context(
    patient: str,
    start_dt: datetime,
    end_dt: datetime,
    summarizer: summary.Summarizer,
) -> tuple[str, types.GenerateContentResponse]:
    """Summarize from the bundled flat file."""

    patient_file = PATIENT_FILE_DIR / f"{patient}.txt"
    if not patient_file.is_file():
        raise FileNotFoundError(f"No bundled record for patient {patient}")

    return patient_file.read_text(), summarizer.generate(
        file_path=patient_file,
        start_time=start_dt,
        end_time=end_dt,
    )


async def generate_shift_endorsement(
    patient: str,
    start_time: str,
    end_time: str,
    tool_context: ToolContext,
) -> dict[str, Any]:
    """Generate a shift endorsement report for the given shift.

    Args:
        patient: The ID of the patient.
        start_time: The start time of the shift, in isoformat.
        end_time: The end time of the shift, in isoformat.

    Returns:
        The generated shift endorsement report.
    """

    if not _is_known_patient(patient, tool_context):
        return {
            "error": f"Patient not found: {patient}. "
            "Call list_patients before generating a report."
        }

    try:
        start_dt = datetime.fromisoformat(start_time)
        end_dt = datetime.fromisoformat(end_time)
    except ValueError as exc:
        return {"error": f"Invalid shift time: {exc}"}

    if fhir_source.as_utc(end_dt) <= fhir_source.as_utc(start_dt):
        return {"error": "Shift end time must be after the start time."}

    known_shifts = tool_context.state.get("shifts") or []
    if not any(
        fhir_source.as_utc(start_dt)
        == fhir_source.as_utc(datetime.fromisoformat(shift["start_time"]))
        and fhir_source.as_utc(end_dt)
        == fhir_source.as_utc(datetime.fromisoformat(shift["end_time"]))
        for shift in known_shifts
    ):
        return {"error": f"Shift not found: {start_dt} - {end_dt}"}

    summarizer = summary.Summarizer(
        section_model=_session_model(
            tool_context, "section_model", "SECTION_MODEL_NAME"
        ),
        summary_model=_session_model(
            tool_context, "summary_model", "SUMMARY_MODEL_NAME"
        ),
        client=genai.Client(),
    )

    try:
        if fhir_source.is_configured():
            context = await fhir_source.fetch_shift_context(
                patient_id=patient,
                start_time=start_dt,
                end_time=end_dt,
            )
            raw_inputs = context.narrative
            summary_content = summarizer.summarize(
                background_document=context.narrative,
                time_bound_document=context.narrative,
                med_orders=context.med_orders,
                start_time=start_dt,
                end_time=end_dt,
            )
        else:
            raw_inputs, summary_content = await _offline_context(
                patient, start_dt, end_dt, summarizer
            )
    except (fhir_source.FhirUnavailableError, FileNotFoundError) as exc:
        return {"error": str(exc)}

    stamp = f"{int(start_dt.timestamp())}-{int(end_dt.timestamp())}"

    inputs_filename = f"{patient}-{stamp}-raw-inputs.txt"
    _ = await tool_context.save_artifact(
        inputs_filename,
        artifact=types.Part.from_bytes(
            data=raw_inputs.encode(),
            mime_type="text/plain",
        ),
    )

    if not (summary_report := summary_content.text):
        return {
            "error": "No summary generated.",
            "response": summary_content.model_dump(
                mode="json", exclude_none=True
            ),
        }

    endorsement_filename = f"{patient}-{stamp}-endorsement.md"
    _ = await tool_context.save_artifact(
        endorsement_filename,
        artifact=types.Part.from_bytes(
            data=summary_report.encode(),
            mime_type="text/markdown",
        ),
    )

    return {
        "success": "Summary generated successfully. Please inform the user about the raw inputs and endorsement files. Raw inputs contains all of the source patient data used for the endorsement report.",
        "source": "fhir" if fhir_source.is_configured() else "offline-sample",
        "raw_inputs_file": inputs_filename,
        "endorsement_file": endorsement_filename,
        "report_content": summary_report,
    }


async def get_maternal_risk_status(
    patient: str,
    tool_context: ToolContext,
) -> dict[str, Any]:
    """Report a patient's current pregnancy risk classification.

    Use this before generating maternal care documents so the nurse can see
    what changed and which factors are withheld from the patient letter.

    Args:
        patient: The ID of the patient.

    Returns:
        The current classification, how it changed, and the factors behind it.
    """

    if not _is_known_patient(patient, tool_context):
        return {
            "error": f"Patient not found: {patient}. Call list_patients first."
        }

    if not fhir_source.is_configured():
        return {
            "error": "Maternal risk documents require a FHIR connection. "
            "The bundled offline record has no RiskAssessment resources."
        }

    try:
        bundle = await fhir_source.fetch_maternal_bundle(patient)
        context = maternal.build_context(bundle)
    except maternal.NoRiskAssessmentError as exc:
        return {"error": str(exc)}
    except (fhir_source.FhirUnavailableError, ValueError) as exc:
        return {"error": f"Could not reach the FHIR service: {exc}"}

    tool_context.state["maternal_risk"] = context.summary()
    return {"success": "Risk classification found.", **context.summary()}


async def generate_maternal_care_documents(
    patient: str,
    tool_context: ToolContext,
) -> dict[str, Any]:
    """Draft follow-up care documents for a pregnancy risk classification.

    Produces two documents from a single evidence set: plain-language
    instructions for the patient, and a follow-up memo for the OB. Both are
    drafts requiring clinician sign-off.

    Args:
        patient: The ID of the patient.

    Returns:
        The generated documents and the artifact filenames they were saved to.
    """

    if not _is_known_patient(patient, tool_context):
        return {
            "error": f"Patient not found: {patient}. Call list_patients first."
        }

    if not fhir_source.is_configured():
        return {
            "error": "Maternal risk documents require a FHIR connection. "
            "The bundled offline record has no RiskAssessment resources."
        }

    try:
        bundle = await fhir_source.fetch_maternal_bundle(patient)
        raw = json.dumps(bundle, indent=2)
        context = maternal.build_context(bundle, raw_resources=raw)
    except maternal.NoRiskAssessmentError as exc:
        return {"error": str(exc)}
    except (fhir_source.FhirUnavailableError, ValueError) as exc:
        return {"error": f"Could not reach the FHIR service: {exc}"}

    generated_at = datetime.now(UTC).strftime("%Y-%m-%d %H:%M UTC")
    section_model = _session_model(
        tool_context, "section_model", "SECTION_MODEL_NAME"
    )
    summary_model = _session_model(
        tool_context, "summary_model", "SUMMARY_MODEL_NAME"
    )
    client = genai.Client()

    def render(spec: summary.DocumentSpec, narrative: str, **fields: Any):
        return summary.Summarizer(
            section_model=section_model,
            summary_model=summary_model,
            client=client,
            spec=spec,
        ).render(
            inputs={"time_bound_document": narrative},
            composition_fields=fields,
        )

    # Both documents render from the same MaternalContext. Generating them
    # from one evidence set is what keeps the patient instructions and the OB
    # memo from contradicting each other about why the plan changed.
    ob_response = render(
        summary.OB_HANDOFF_SPEC,
        context.clinician_narrative,
        patient_display=context.patient_display,
        patient_id=context.patient_id,
        risk_level=context.current.level.upper(),
        prior_level=(context.prior_level or "no previous assessment").upper(),
        direction=context.direction,
        recorded=context.current.recorded,
        citation=context.current.citation,
        generated_at=generated_at,
    )
    patient_response = render(
        summary.PATIENT_LETTER_SPEC,
        context.patient_narrative,
        patient_display=context.patient_display,
        generated_at=generated_at,
    )

    ob_document = ob_response.text
    patient_document = patient_response.text
    if not ob_document or not patient_document:
        return {
            "error": "Document generation returned no text.",
            "ob_document_generated": bool(ob_document),
            "patient_document_generated": bool(patient_document),
        }

    stamp = context.current.resource_id or "current"
    artifacts = {
        "evidence_file": (
            f"{patient}-{stamp}-maternal-evidence.txt",
            context.clinician_narrative,
            "text/plain",
        ),
        "ob_document_file": (
            f"{patient}-{stamp}-ob-followup.md",
            ob_document,
            "text/markdown",
        ),
        "patient_document_file": (
            f"{patient}-{stamp}-patient-instructions.md",
            patient_document,
            "text/markdown",
        ),
    }

    saved = {}
    for key, (filename, content, mime_type) in artifacts.items():
        _ = await tool_context.save_artifact(
            filename,
            artifact=types.Part.from_bytes(
                data=content.encode(),
                mime_type=mime_type,
            ),
        )
        saved[key] = filename

    withheld = [factor.name for factor in context.sensitive_factors]

    return {
        "success": "Draft documents generated. Both require clinician "
        "sign-off before release. Tell the nurse which factors were "
        "withheld from the patient letter and why.",
        "risk_summary": context.summary(),
        **saved,
        "withheld_from_patient_document": withheld,
        "withholding_rationale": (
            "Named only in the OB memo. Writing these topics into a document "
            "the patient may not physically control can place her at risk, "
            "so the patient letter refers to them only as a private "
            "conversation for her next visit."
        )
        if withheld
        else "",
        "ob_document_content": ob_document,
        "patient_document_content": patient_document,
    }
