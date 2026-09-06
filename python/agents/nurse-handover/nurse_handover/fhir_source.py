"""Patient data sourced from a FHIR server via the langcare FHIR MCP service.

The agent talks to FHIR over MCP rather than a FHIR REST client so that the
same server the clinician browses interactively is the one the endorsement is
generated from.
"""

from __future__ import annotations

import contextlib
import json
import os
import re
import shlex
import time
from collections.abc import AsyncIterator, Iterable
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Any
from urllib.parse import urlencode, urlsplit

import google.auth
import google.auth.transport.requests
import google.oauth2.id_token
from google.auth import impersonated_credentials
from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client
from mcp.client.streamable_http import streamablehttp_client

# FHIR R4 constrains logical ids to this character set. Callers reach these
# helpers with model-supplied ids, which flow into search queries and (on the
# offline fallback path) into a filename, so ids are allow-listed here rather
# than trusted.
FHIR_ID_PATTERN = re.compile(r"^[A-Za-z0-9\-.]{1,64}$")

SEARCH_TOOL = "fhir_search"

# Read-only surface used by the endorsement and maternal-document flows. These
# never mutate the medical record; they are the tools the summariser calls.
READ_ONLY_TOOLS = (
    "fhir_read",
    "fhir_search",
    "patient_chart_review",
    "pregnancy_risk_assessment",
)

# Write surface. Exposed so the model can log observations, append notes, or
# correct records via the langcare FHIR MCP service. Writes are attributed to
# the agent's service account, so the FHIR audit log will name the bot rather
# than the nurse. Production deployments should consider on-behalf-of tokens or
# a human-in-the-loop commit step before turning this on against real charts.
WRITE_TOOLS = (
    "fhir_create",
    "fhir_update",
    "fhir_patch",
)

# Every langcare MCP tool exposed to the agent. Pinned separately from
# READ_ONLY_TOOLS so a reviewer can see at a glance which capabilities are on.
ALL_TOOLS = READ_ONLY_TOOLS + WRITE_TOOLS

_MAX_OBSERVATIONS = 200
_MAX_SUPPORTING = 100


class FhirUnavailableError(RuntimeError):
    """Raised when the FHIR MCP service is not configured or unreachable."""


@dataclass(frozen=True)
class PatientRef:
    """A patient the nurse is allowed to generate an endorsement for."""

    id: str
    display: str
    birth_date: str | None = None
    gender: str | None = None

    def as_dict(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "display": self.display,
            "birth_date": self.birth_date,
            "gender": self.gender,
        }


@dataclass(frozen=True)
class Shift:
    """A care period derived from a FHIR Encounter."""

    start_time: str
    end_time: str
    patient_id: str
    description: str

    def as_dict(self) -> dict[str, Any]:
        return {
            "start_time": self.start_time,
            "end_time": self.end_time,
            "patient_id": self.patient_id,
            "description": self.description,
        }


@dataclass
class ShiftContext:
    """Everything the ISBAR summariser needs for one patient and shift."""

    narrative: str
    med_orders: list[dict[str, str]] = field(default_factory=list)
    raw_resources: str = ""


def is_configured() -> bool:
    """Report whether a FHIR MCP endpoint has been configured."""

    return bool(os.environ.get("FHIR_MCP_URL")) or bool(
        os.environ.get("FHIR_MCP_COMMAND")
    )


def validate_patient_id(patient_id: str) -> str:
    """Return the id unchanged if it is a well-formed FHIR logical id.

    Raises:
        ValueError: If the id contains characters outside the FHIR id grammar.
    """

    candidate = patient_id.removeprefix("Patient/")
    if not FHIR_ID_PATTERN.match(candidate):
        raise ValueError(f"Malformed FHIR patient id: {patient_id!r}")
    return candidate


# Cloud Run runs an IAM check in front of the container. Presenting the
# Google-signed OIDC token in X-Serverless-Authorization rather than
# Authorization leaves the standard header free for the MCP server's own token
# middleware, so both checks apply to every request instead of one replacing the
# other.
_CLOUD_RUN_AUTH_HEADER = "X-Serverless-Authorization"

# ID tokens live for an hour. Re-minting well before that keeps a long-running
# session from presenting a token that expires mid-request.
_ID_TOKEN_TTL_SECONDS = 40 * 60

_id_token_cache: dict[str, tuple[str, float]] = {}


def _cloud_run_audience(url: str) -> str | None:
    """Return the `aud` claim required by the endpoint, or None if unneeded.

    Cloud Run expects the service root URL. A local or self-hosted endpoint gets
    no ID token, so setting FHIR_MCP_AUDIENCE is the way to opt one in.
    """

    explicit = os.environ.get("FHIR_MCP_AUDIENCE")
    if explicit:
        return explicit

    parts = urlsplit(url)
    if (parts.hostname or "").endswith(".run.app"):
        return f"{parts.scheme}://{parts.netloc}"
    return None


def _mint_id_token(audience: str) -> str:
    """Mint a Google-signed OIDC ID token for the given audience."""

    request = google.auth.transport.requests.Request()
    impersonate = os.environ.get("FHIR_MCP_IMPERSONATE_SA")

    if impersonate:
        # Local development runs on user credentials, which cannot mint an ID
        # token for an arbitrary audience, so borrow a service account instead.
        source, _ = google.auth.default(
            scopes=["https://www.googleapis.com/auth/cloud-platform"]
        )
        credentials = impersonated_credentials.IDTokenCredentials(
            impersonated_credentials.Credentials(
                source_credentials=source,
                target_principal=impersonate,
                target_scopes=[],
            ),
            target_audience=audience,
            include_email=True,
        )
        credentials.refresh(request)
        token = credentials.token
    else:
        # Works anywhere a service identity is attached: Agent Engine, Cloud
        # Run, GCE, or an explicit service account credential.
        token = google.oauth2.id_token.fetch_id_token(request, audience)

    if not token:
        raise FhirUnavailableError(
            f"No ID token was issued for audience {audience}."
        )
    return token


def _id_token(audience: str) -> str:
    cached = _id_token_cache.get(audience)
    now = time.monotonic()
    if cached is not None and cached[1] > now:
        return cached[0]

    token = _mint_id_token(audience)
    _id_token_cache[audience] = (token, now + _ID_TOKEN_TTL_SECONDS)
    return token


def mcp_http_headers() -> dict[str, str] | None:
    """Build auth headers for the HTTP transport, or None when none apply.

    Raises:
        FhirUnavailableError: If an ID token is required but cannot be minted.
    """

    url = os.environ.get("FHIR_MCP_URL")
    if not url:
        return None

    headers: dict[str, str] = {}

    token = os.environ.get("FHIR_MCP_TOKEN")
    if token:
        headers["Authorization"] = f"Bearer {token}"

    audience = _cloud_run_audience(url)
    if audience:
        try:
            headers[_CLOUD_RUN_AUTH_HEADER] = f"Bearer {_id_token(audience)}"
        except Exception as exc:
            raise FhirUnavailableError(
                f"Could not mint an ID token for {audience}. Set "
                "FHIR_MCP_IMPERSONATE_SA to a service account you may "
                "impersonate when running on user credentials."
            ) from exc

    return headers or None


@contextlib.asynccontextmanager
async def _session() -> AsyncIterator[ClientSession]:
    """Open an MCP session against the configured FHIR service."""

    url = os.environ.get("FHIR_MCP_URL")
    command = os.environ.get("FHIR_MCP_COMMAND")

    if url:
        async with streamablehttp_client(
            url=url, headers=mcp_http_headers()
        ) as (
            read,
            write,
            _,
        ):
            async with ClientSession(read, write) as session:
                await session.initialize()
                yield session
        return

    if command:
        params = StdioServerParameters(
            command=command,
            args=shlex.split(os.environ.get("FHIR_MCP_ARGS", "")),
        )
        async with stdio_client(params) as (read, write):
            async with ClientSession(read, write) as session:
                await session.initialize()
                yield session
        return

    raise FhirUnavailableError(
        "No FHIR MCP endpoint configured. Set FHIR_MCP_URL or FHIR_MCP_COMMAND."
    )


async def _search(
    session: ClientSession,
    resource_type: str,
    params: dict[str, str | list[str]],
) -> list[dict[str, Any]]:
    """Run a FHIR search and return the matched resources."""

    result = await session.call_tool(
        SEARCH_TOOL,
        {
            "resourceType": resource_type,
            # doseq repeats a key for list values, which is how FHIR expresses
            # a bounded range (date=ge...&date=le...). urlencode also keeps
            # caller-supplied ids and timestamps from being read as extra
            # search parameters.
            "queryParams": urlencode(params, doseq=True),
        },
    )

    if result.isError:
        raise FhirUnavailableError(
            f"FHIR search for {resource_type} failed: {result.content}"
        )

    payload: dict[str, Any] = {}
    for block in result.content:
        text = getattr(block, "text", None)
        if text:
            payload = json.loads(text)
            break

    return [
        entry["resource"]
        for entry in payload.get("entry", [])
        if "resource" in entry
    ]


def coding_text(concept: dict[str, Any] | None) -> str:
    """Best available human label for a CodeableConcept."""

    if not concept:
        return "Unspecified"
    if concept.get("text"):
        return str(concept["text"])
    for coding in concept.get("coding", []):
        if coding.get("display"):
            return str(coding["display"])
        if coding.get("code"):
            return str(coding["code"])
    return "Unspecified"


def _quantity_text(quantity: dict[str, Any]) -> str:
    """Render a FHIR Quantity, or empty string when it carries no value."""

    value = quantity.get("value")
    if value is None:
        return ""
    unit = quantity.get("unit") or quantity.get("code") or ""
    return f"{value} {unit}".strip()


def observation_value(resource: dict[str, Any]) -> str:
    """Flatten the FHIR value[x] choice type into readable text."""

    if "valueQuantity" in resource:
        return _quantity_text(resource["valueQuantity"])
    if "valueCodeableConcept" in resource:
        return coding_text(resource["valueCodeableConcept"])
    for key in (
        "valueString",
        "valueBoolean",
        "valueInteger",
        # Date-valued observations carry clinically significant results such
        # as estimated delivery date and last menstrual period.
        "valueDateTime",
        "valueDate",
        "valueTime",
    ):
        if key in resource:
            return str(resource[key])
    if "valueRange" in resource:
        value_range = resource["valueRange"]
        low = _quantity_text(value_range.get("low", {})) or "?"
        high = _quantity_text(value_range.get("high", {})) or "?"
        return f"{low} to {high}"
    if "valueRatio" in resource:
        ratio = resource["valueRatio"]
        return (
            f"{_quantity_text(ratio.get('numerator', {}))} : "
            f"{_quantity_text(ratio.get('denominator', {}))}"
        )
    if "valuePeriod" in resource:
        period = resource["valuePeriod"]
        return f"{period.get('start', '?')} to {period.get('end', '?')}"

    components = []
    for component in resource.get("component", []):
        label = coding_text(component.get("code"))
        if "valueQuantity" in component:
            components.append(
                f"{label} {_quantity_text(component['valueQuantity'])}"
            )
        elif "valueCodeableConcept" in component:
            components.append(
                f"{label} {coding_text(component['valueCodeableConcept'])}"
            )
    if components:
        return "; ".join(components)

    return "No recorded value"


def observation_time(resource: dict[str, Any]) -> str:
    return str(
        resource.get("effectiveDateTime")
        or resource.get("effectiveInstant")
        or resource.get("issued")
        or (resource.get("effectivePeriod") or {}).get("start")
        or ""
    )


def as_utc(value: datetime) -> datetime:
    """Normalise to UTC so naive and offset-aware inputs stay comparable.

    FHIR Encounter periods carry a UTC offset while the offline fallback
    shifts are naive, and comparing the two directly raises TypeError.
    """

    if value.tzinfo is None:
        return value.replace(tzinfo=UTC)
    return value.astimezone(UTC)


def sort_key(resource: dict[str, Any]) -> str:
    return observation_time(resource)


def _render_observations(observations: Iterable[dict[str, Any]]) -> list[str]:
    lines = []
    for resource in sorted(observations, key=sort_key):
        category = "Observation"
        for entry in resource.get("category", []):
            category = coding_text(entry)
            break
        lines.append(
            f"[{observation_time(resource)}] {category} — "
            f"{coding_text(resource.get('code'))}: "
            f"{observation_value(resource)} "
            f"(status: {resource.get('status', 'unknown')})"
        )
    return lines


def render_medication_orders(
    requests: Iterable[dict[str, Any]],
) -> list[dict[str, str]]:
    """Map MedicationRequest resources onto the summariser's order shape."""

    orders = []
    for resource in requests:
        dosage = (resource.get("dosageInstruction") or [{}])[0]
        timing_code = ((dosage.get("timing") or {}).get("code")) or {}
        duration = (
            (resource.get("dispenseRequest") or {}).get(
                "expectedSupplyDuration"
            )
        ) or {}
        medication = resource.get("medicationCodeableConcept")
        if not medication and resource.get("medicationReference"):
            medication = {
                "text": resource["medicationReference"].get("display")
            }

        orders.append(
            {
                "Drug/Generic Item": coding_text(medication),
                "Frequency": coding_text(timing_code)
                if timing_code
                else (dosage.get("text") or "As directed"),
                "Instructions/Notes": dosage.get("text") or "",
                "Duration": _quantity_text(duration) if duration else "",
                "OrderedBy": (resource.get("requester") or {}).get(
                    "display", "Unknown"
                ),
                "OrderedDate": str(resource.get("authoredOn", "")),
                "Status": str(resource.get("status", "")),
            }
        )
    return orders


def render_patient_header(patient: dict[str, Any]) -> list[str]:
    name = "Unknown"
    for entry in patient.get("name", []):
        given = " ".join(entry.get("given", []))
        name = f"{given} {entry.get('family', '')}".strip() or name
        break

    return [
        "PATIENT IDENTIFICATION",
        f"Name: {name}",
        f"FHIR Patient id: {patient.get('id', 'unknown')}",
        f"Gender: {patient.get('gender', 'unknown')}",
        f"Date of birth: {patient.get('birthDate', 'unknown')}",
    ]


def build_narrative(
    patient: dict[str, Any],
    conditions: list[dict[str, Any]],
    allergies: list[dict[str, Any]],
    encounters: list[dict[str, Any]],
    observations: list[dict[str, Any]],
    start_time: datetime,
    end_time: datetime,
) -> str:
    """Render FHIR resources as the clinical narrative given to the model."""

    lines = render_patient_header(patient)

    lines += ["", "ACTIVE PROBLEMS"]
    if conditions:
        for resource in conditions:
            status = coding_text(resource.get("clinicalStatus"))
            onset = resource.get("onsetDateTime", "unknown onset")
            lines.append(
                f"- {coding_text(resource.get('code'))} "
                f"(status: {status}, onset: {onset})"
            )
    else:
        lines.append("- None recorded in the medical record.")

    lines += ["", "ALLERGIES"]
    if allergies:
        for resource in allergies:
            lines.append(f"- {coding_text(resource.get('code'))}")
    else:
        lines.append("- No known allergies recorded.")

    lines += ["", "ENCOUNTERS COVERING THIS PERIOD"]
    if encounters:
        for resource in encounters:
            period = resource.get("period") or {}
            lines.append(
                f"- {coding_text((resource.get('type') or [None])[0])} "
                f"[{period.get('start', '?')} to {period.get('end', '?')}] "
                f"class: {(resource.get('class') or {}).get('display', '?')}, "
                f"status: {resource.get('status', '?')}, "
                f"reason: {coding_text((resource.get('reasonCode') or [None])[0])}"
            )
    else:
        lines.append("- No encounter recorded for this window.")

    lines += [
        "",
        f"OBSERVATIONS RECORDED BETWEEN {start_time.isoformat()} "
        f"AND {end_time.isoformat()}",
    ]
    observation_lines = _render_observations(observations)
    if observation_lines:
        lines += observation_lines
    else:
        lines.append("No observations were recorded during this period.")

    return "\n".join(lines)


async def list_patients(limit: int = 50) -> list[PatientRef]:
    """List patients available in the FHIR store."""

    async with _session() as session:
        resources = await _search(session, "Patient", {"_count": str(limit)})

    patients = []
    for resource in resources:
        display = "Unknown"
        for entry in resource.get("name", []):
            given = " ".join(entry.get("given", []))
            display = f"{given} {entry.get('family', '')}".strip() or display
            break
        patients.append(
            PatientRef(
                id=str(resource.get("id", "")),
                display=display,
                birth_date=resource.get("birthDate"),
                gender=resource.get("gender"),
            )
        )
    return patients


async def list_shifts(patient_id: str | None = None) -> list[Shift]:
    """Derive shift windows from Encounter periods."""

    params: dict[str, str | list[str]] = {"_count": "50"}
    if patient_id:
        params["patient"] = validate_patient_id(patient_id)

    async with _session() as session:
        resources = await _search(session, "Encounter", params)

    shifts = []
    for resource in resources:
        period = resource.get("period") or {}
        start, end = period.get("start"), period.get("end")
        if not start or not end:
            continue
        subject = (resource.get("subject") or {}).get("reference", "")
        shifts.append(
            Shift(
                start_time=str(start),
                end_time=str(end),
                patient_id=subject.removeprefix("Patient/"),
                description=coding_text((resource.get("type") or [None])[0]),
            )
        )
    return shifts


async def fetch_maternal_bundle(
    patient_id: str,
) -> dict[str, list[dict[str, Any]]]:
    """Pull the resources behind a pregnancy risk classification.

    Unlike `fetch_shift_context` this deliberately does not filter
    observations to a window. The documents need the pre-pregnancy baseline
    alongside prenatal results so that a measurement taken before conception
    is presented as history rather than as a current prenatal value.

    Returns:
        Resource lists keyed by FHIR resource type.
    """

    safe_id = validate_patient_id(patient_id)

    async with _session() as session:
        patients = await _search(session, "Patient", {"_id": safe_id})
        if not patients:
            raise FhirUnavailableError(
                f"No FHIR Patient resource found for id {safe_id}"
            )

        assessments = await _search(
            session,
            "RiskAssessment",
            {"patient": safe_id, "_count": str(_MAX_SUPPORTING)},
        )
        conditions = await _search(
            session,
            "Condition",
            {"patient": safe_id, "_count": str(_MAX_SUPPORTING)},
        )
        allergies = await _search(
            session,
            "AllergyIntolerance",
            {"patient": safe_id, "_count": str(_MAX_SUPPORTING)},
        )
        observations = await _search(
            session,
            "Observation",
            {
                "patient": safe_id,
                "_sort": "-date",
                "_count": str(_MAX_OBSERVATIONS),
            },
        )
        medications = await _search(
            session,
            "MedicationRequest",
            {"patient": safe_id, "_count": str(_MAX_SUPPORTING)},
        )

    return {
        "Patient": patients,
        "RiskAssessment": assessments,
        "Condition": conditions,
        "AllergyIntolerance": allergies,
        "Observation": observations,
        "MedicationRequest": medications,
    }


async def fetch_shift_context(
    patient_id: str,
    start_time: datetime,
    end_time: datetime,
) -> ShiftContext:
    """Pull everything needed to summarise one patient's shift from FHIR."""

    safe_id = validate_patient_id(patient_id)
    window_start = as_utc(start_time).isoformat()
    window_end = as_utc(end_time).isoformat()

    async with _session() as session:
        patients = await _search(session, "Patient", {"_id": safe_id})
        if not patients:
            raise FhirUnavailableError(
                f"No FHIR Patient resource found for id {safe_id}"
            )

        conditions = await _search(
            session,
            "Condition",
            {"patient": safe_id, "_count": str(_MAX_SUPPORTING)},
        )
        allergies = await _search(
            session,
            "AllergyIntolerance",
            {"patient": safe_id, "_count": str(_MAX_SUPPORTING)},
        )
        encounters = await _search(
            session,
            "Encounter",
            {"patient": safe_id, "_count": str(_MAX_SUPPORTING)},
        )
        observations = await _search(
            session,
            "Observation",
            {
                "patient": safe_id,
                "date": [f"ge{window_start}", f"le{window_end}"],
                "_count": str(_MAX_OBSERVATIONS),
            },
        )
        medications = await _search(
            session,
            "MedicationRequest",
            {"patient": safe_id, "_count": str(_MAX_SUPPORTING)},
        )

    narrative = build_narrative(
        patient=patients[0],
        conditions=conditions,
        allergies=allergies,
        encounters=encounters,
        observations=observations,
        start_time=start_time,
        end_time=end_time,
    )

    raw = json.dumps(
        {
            "Patient": patients,
            "Condition": conditions,
            "AllergyIntolerance": allergies,
            "Encounter": encounters,
            "Observation": observations,
            "MedicationRequest": medications,
        },
        indent=2,
    )

    return ShiftContext(
        narrative=narrative,
        med_orders=render_medication_orders(medications),
        raw_resources=raw,
    )
