"""Maternal risk-classification documents.

The LangCare classifier persists each pregnancy risk rating as a FHIR
`RiskAssessment`. This module turns those resources plus the surrounding chart
into the evidence set behind two documents: instructions for the pregnant
patient, and a follow-up memo for the OB.

Everything here is pure. The FHIR I/O lives in `fhir_source`, so the parsing,
the disclosure policy and the narrative rendering are all unit-testable
without a FHIR server.
"""

from __future__ import annotations

import re
from collections.abc import Callable, Iterable
from dataclasses import dataclass
from dataclasses import field as dc_field
from typing import Any

from nurse_handover import fhir_source

# Ordered so a classification change can be reported as an escalation or a
# de-escalation rather than just "different".
RISK_ORDER = {"low": 0, "moderate": 1, "high": 2}

# Topics that must not be written into a document the patient may not
# physically control. A printed or mailed letter naming intimate partner
# violence can be read by the abuser, and disclosure through that channel is
# itself a recognised safety risk, so these factors are raised with the
# clinician and reduced to a neutral "discuss privately" prompt for the
# patient. This is a disclosure-channel decision, not withholding: the OB
# document always carries the detail.
SENSITIVE_KEYWORDS = (
    "intimate partner",
    "domestic violence",
    "domestic abuse",
    "partner abuse",
    "partner violence",
    "abuse",
    "ipv",
    "substance use",
    "substance abuse",
    "drug use",
    "alcohol use",
    "hiv",
)

# The classifier records the score, gestational age and contributing factors
# only in `note` prose. Those are recovered by pattern here. The
# classification itself is always read from `prediction.qualitativeRisk`, so a
# note that fails to parse costs detail but never changes the risk level.
_NOTE_SCORE = re.compile(
    r"pregnancy risk\s+\w+\s+\(score\s+(?P<score>-?\d+)\)",
    re.IGNORECASE,
)
_NOTE_GA = re.compile(
    r"at\s+(?P<weeks>\d+(?:\.\d+)?)\s+weeks"
    r"(?:\s*\((?P<trimester>\w+)\s+trimester\))?",
    re.IGNORECASE,
)
_NOTE_FACTORS = re.compile(
    r"contributing factors:\s*(?P<factors>.+)",
    re.IGNORECASE | re.DOTALL,
)
# The factor name itself may contain parentheses, as in "Chronic hypertension
# (pre-pregnancy) (high +3)", so the severity group is anchored to the end.
_FACTOR = re.compile(
    r"^(?P<name>.+?)\s*\("
    r"(?P<severity>info|low|moderate|high)\s*\+?(?P<points>-?\d+)\)$",
    re.IGNORECASE,
)
_NOTE_INITIAL = re.compile(r"initial classification", re.IGNORECASE)
_NOTE_PRIOR = re.compile(
    r"(?:changed|escalated|de-?escalated|revised|up|down)\s*(?:graded)?\s*"
    r"from\s+(?P<prior>low|moderate|high)",
    re.IGNORECASE,
)

# Prenatal data points the documents call out by name when absent, so a gap in
# the record surfaces as an order for the OB to place rather than as silence.
TRACKED_MEASURES = (
    ("blood pressure", "85354-9"),
    ("BMI", "39156-5"),
    ("haemoglobin", "718-7"),
    ("TSH", "3016-3"),
    ("fasting glucose", "1558-6"),
    ("blood type and Rh", "10331-7"),
)

# Any one of these dates the pregnancy. Absent all three, gestational age is
# unverifiable from the chart.
DATING_MEASURES = (
    ("last menstrual period", "8665-2"),
    ("estimated delivery date", "11778-8"),
    ("gestational age", "49051-6"),
)


def is_sensitive(text: str) -> bool:
    """Report whether text names a topic withheld from patient documents."""

    lowered = text.lower()
    return any(keyword in lowered for keyword in SENSITIVE_KEYWORDS)


def resource_label(resource: dict[str, Any]) -> str:
    """Display label for a Condition, Observation or AllergyIntolerance."""

    return fhir_source.coding_text(resource.get("code"))


def medication_label(resource: dict[str, Any]) -> str:
    """Display label for a MedicationRequest."""

    medication = resource.get("medicationCodeableConcept")
    if not medication and resource.get("medicationReference"):
        medication = {"text": resource["medicationReference"].get("display")}
    return fhir_source.coding_text(medication)


def _disclosable(
    resources: Iterable[dict[str, Any]],
    include_sensitive: bool,
    label: Callable[[dict[str, Any]], str] = resource_label,
) -> list[dict[str, Any]]:
    """Drop resources that would reveal a withheld topic.

    Screening the factor list alone is not enough. A problem-list entry, a
    screening-questionnaire observation, or a medication characteristic of a
    withheld topic each discloses it just as effectively, so every clinical
    list rendered into the patient document passes through here.
    """

    if include_sensitive:
        return list(resources)
    return [
        resource for resource in resources if not is_sensitive(label(resource))
    ]


@dataclass(frozen=True)
class RiskFactor:
    """One contributor to a pregnancy risk classification."""

    name: str
    severity: str
    points: int

    @property
    def sensitive(self) -> bool:
        return is_sensitive(self.name)

    def as_dict(self) -> dict[str, Any]:
        return {
            "name": self.name,
            "severity": self.severity,
            "points": self.points,
            "sensitive": self.sensitive,
        }


@dataclass(frozen=True)
class RiskAssessmentRecord:
    """A persisted pregnancy risk classification."""

    resource_id: str
    level: str
    recorded: str
    version_id: str = ""
    score: int | None = None
    gestational_weeks: float | None = None
    trimester: str | None = None
    factors: tuple[RiskFactor, ...] = ()
    method: str = ""
    note: str = ""
    stated_prior_level: str | None = None
    states_initial: bool = False

    @property
    def citation(self) -> str:
        """Provenance string so every claim is traceable to a resource."""

        version = f" version {self.version_id}" if self.version_id else ""
        return f"RiskAssessment/{self.resource_id}{version}"

    def as_dict(self) -> dict[str, Any]:
        return {
            "resource_id": self.resource_id,
            "level": self.level,
            "recorded": self.recorded,
            "score": self.score,
            "gestational_weeks": self.gestational_weeks,
            "trimester": self.trimester,
            "factors": [factor.as_dict() for factor in self.factors],
            "method": self.method,
            "citation": self.citation,
        }


def parse_factors(note: str) -> tuple[RiskFactor, ...]:
    """Recover contributing factors from classifier note prose."""

    match = _NOTE_FACTORS.search(note)
    if not match:
        return ()

    factors = []
    blob = match.group("factors").strip().rstrip(".")
    for chunk in blob.split(";"):
        candidate = chunk.strip()
        if not candidate:
            continue
        parsed = _FACTOR.match(candidate)
        if parsed:
            factors.append(
                RiskFactor(
                    name=parsed.group("name").strip(),
                    severity=parsed.group("severity").lower(),
                    points=int(parsed.group("points")),
                )
            )
        else:
            # Keep an unparseable factor rather than dropping it: a clinician
            # reading the OB document needs to see everything the classifier
            # counted, even when the wording does not match the pattern.
            factors.append(
                RiskFactor(name=candidate, severity="unknown", points=0)
            )
    return tuple(factors)


def _first_note_text(resource: dict[str, Any]) -> str:
    for note in resource.get("note") or []:
        text = note.get("text")
        if text:
            return str(text)
    return ""


def _qualitative_risk(resource: dict[str, Any]) -> str:
    for prediction in resource.get("prediction") or []:
        concept = prediction.get("qualitativeRisk") or {}
        for coding in concept.get("coding") or []:
            if coding.get("code"):
                return str(coding["code"]).lower()
        if concept.get("text"):
            return str(concept["text"]).lower()
    return "unknown"


def parse_risk_assessment(resource: dict[str, Any]) -> RiskAssessmentRecord:
    """Build a record from a FHIR RiskAssessment resource."""

    note = _first_note_text(resource)

    score = None
    if score_match := _NOTE_SCORE.search(note):
        score = int(score_match.group("score"))

    weeks: float | None = None
    trimester: str | None = None
    if ga_match := _NOTE_GA.search(note):
        weeks = float(ga_match.group("weeks"))
        if raw_trimester := ga_match.group("trimester"):
            trimester = raw_trimester.capitalize()

    prior_match = _NOTE_PRIOR.search(note)

    return RiskAssessmentRecord(
        resource_id=str(resource.get("id", "")),
        version_id=str((resource.get("meta") or {}).get("versionId", "")),
        level=_qualitative_risk(resource),
        recorded=str(
            resource.get("occurrenceDateTime")
            or (resource.get("occurrencePeriod") or {}).get("start")
            or (resource.get("meta") or {}).get("lastUpdated")
            or ""
        ),
        score=score,
        gestational_weeks=weeks,
        trimester=trimester,
        factors=parse_factors(note),
        method=fhir_source.coding_text(resource.get("method")),
        note=note,
        stated_prior_level=(
            prior_match.group("prior").lower() if prior_match else None
        ),
        states_initial=bool(_NOTE_INITIAL.search(note)),
    )


def classify_direction(level: str, prior_level: str | None) -> str:
    """Describe a classification relative to the one before it."""

    if not prior_level or prior_level == "unknown":
        return "initial"

    now = RISK_ORDER.get(level)
    before = RISK_ORDER.get(prior_level)
    if now is None or before is None:
        return "changed"
    if now > before:
        return "escalated"
    if now < before:
        return "de-escalated"
    return "unchanged"


def sort_assessments(
    resources: list[dict[str, Any]],
) -> list[RiskAssessmentRecord]:
    """Parse and order assessments newest first."""

    records = [parse_risk_assessment(resource) for resource in resources]
    return sorted(records, key=lambda record: record.recorded, reverse=True)


@dataclass
class MaternalContext:
    """The single evidence set behind both maternal care documents.

    Both documents render from this one object so that the patient
    instructions and the OB memo can never disagree about what changed or
    why.
    """

    patient_display: str
    patient_id: str
    current: RiskAssessmentRecord
    prior: RiskAssessmentRecord | None
    pregnancy_onset: str | None
    clinician_narrative: str
    patient_narrative: str
    med_orders: list[dict[str, str]]
    data_gaps: list[str]
    stale_measures: list[str] = dc_field(default_factory=list)
    raw_resources: str = ""

    @property
    def prior_level(self) -> str | None:
        level = (
            self.prior.level if self.prior else self.current.stated_prior_level
        )
        return None if level == "unknown" else level

    @property
    def direction(self) -> str:
        """How this classification relates to the one before it."""

        return classify_direction(self.current.level, self.prior_level)

    @property
    def sensitive_factors(self) -> tuple[RiskFactor, ...]:
        return tuple(f for f in self.current.factors if f.sensitive)

    @property
    def disclosable_factors(self) -> tuple[RiskFactor, ...]:
        return tuple(f for f in self.current.factors if not f.sensitive)

    def summary(self) -> dict[str, Any]:
        """Compact description for the tool response and session state."""

        return {
            "patient": self.patient_display,
            "patient_id": self.patient_id,
            "risk_level": self.current.level,
            "prior_risk_level": self.prior_level,
            "direction": self.direction,
            "score": self.current.score,
            "gestational_weeks": self.current.gestational_weeks,
            "trimester": self.current.trimester,
            "recorded": self.current.recorded,
            "citation": self.current.citation,
            "factors": [f.as_dict() for f in self.current.factors],
            "withheld_from_patient_document": [
                f.name for f in self.sensitive_factors
            ],
            "data_gaps": self.data_gaps,
            "stale_measures": self.stale_measures,
        }


def _condition_onset(resource: dict[str, Any]) -> str:
    return str(
        resource.get("onsetDateTime")
        or (resource.get("onsetPeriod") or {}).get("start")
        or resource.get("recordedDate")
        or ""
    )


def _is_active(resource: dict[str, Any]) -> bool:
    status = fhir_source.coding_text(resource.get("clinicalStatus")).lower()
    return status in {"active", "recurrence", "relapse"}


def pregnancy_onset(conditions: list[dict[str, Any]]) -> str | None:
    """Onset of the latest active pregnancy condition, if one is recorded."""

    onsets = [
        _condition_onset(resource)
        for resource in conditions
        if _is_active(resource)
        and "pregnan" in fhir_source.coding_text(resource.get("code")).lower()
    ]
    return max((onset for onset in onsets if onset), default=None)


def _has_code(observations: list[dict[str, Any]], loinc: str) -> bool:
    for resource in observations:
        for coding in (resource.get("code") or {}).get("coding") or []:
            if coding.get("code") == loinc:
                return True
    return False


def _latest_recorded(
    observations: list[dict[str, Any]], loinc: str
) -> str | None:
    times = [
        fhir_source.observation_time(resource)
        for resource in observations
        if any(
            coding.get("code") == loinc
            for coding in (resource.get("code") or {}).get("coding") or []
        )
    ]
    return max((time for time in times if time), default=None)


def find_stale_measures(
    observations: list[dict[str, Any]],
    onset: str | None,
) -> list[str]:
    """Name tracked measures whose most recent value predates conception.

    Scoped to the tracked prenatal measures rather than every observation, so
    the resulting list stays short enough for a clinician to act on.
    """

    if not onset:
        return []

    stale = []
    for label, loinc in TRACKED_MEASURES:
        latest = _latest_recorded(observations, loinc)
        if latest and latest < onset:
            stale.append(
                f"Most recent {label} ({latest[:10]}) predates conception; "
                f"a current value is needed."
            )
    return stale


def find_data_gaps(observations: list[dict[str, Any]]) -> list[str]:
    """Name the prenatal measures absent from the record."""

    gaps = [
        f"No {label} recorded."
        for label, loinc in TRACKED_MEASURES
        if not _has_code(observations, loinc)
    ]
    if not any(_has_code(observations, loinc) for _, loinc in DATING_MEASURES):
        gaps.append(
            "Pregnancy is undated: no last menstrual period, estimated "
            "delivery date, or gestational age observation is recorded."
        )
    return gaps


def _render_risk_block(
    context_current: RiskAssessmentRecord,
    prior_level: str | None,
    direction: str,
    include_sensitive: bool,
) -> list[str]:
    lines = ["RISK CLASSIFICATION"]
    lines.append(f"Current classification: {context_current.level.upper()}")
    if context_current.score is not None:
        lines.append(f"Score: {context_current.score}")
    if prior_level:
        lines.append(f"Previous classification: {prior_level.upper()}")
    lines.append(f"Change: {direction}")
    lines.append(f"Recorded: {context_current.recorded}")
    if context_current.gestational_weeks is not None:
        trimester = context_current.trimester or "unknown"
        lines.append(
            f"Gestational age at assessment: "
            f"{context_current.gestational_weeks} weeks ({trimester} "
            f"trimester)"
        )
    if include_sensitive:
        lines.append(f"Assessment method: {context_current.method}")
        lines.append(f"Source: {context_current.citation}")

    lines += ["", "CONTRIBUTING FACTORS"]
    factors = (
        context_current.factors
        if include_sensitive
        else tuple(f for f in context_current.factors if not f.sensitive)
    )
    if factors:
        for factor in factors:
            lines.append(
                f"- {factor.name} (severity: {factor.severity}, "
                f"+{factor.points})"
            )
    else:
        lines.append("- No contributing factors were recorded.")

    if not include_sensitive:
        withheld = sum(1 for f in context_current.factors if f.sensitive)
        if withheld:
            # Each section is generated independently, so without an explicit
            # single-mention rule every section adds its own reference and the
            # letter ends up drawing attention to the withheld topic.
            lines += [
                "",
                f"NOTE FOR THE DOCUMENT AUTHOR: {withheld} additional "
                "factor(s) contributed to this classification but must not "
                "be named, described, or hinted at in this document. Only "
                'the "What has changed" section may acknowledge that such a '
                "topic exists, in exactly one plain sentence addressed to "
                "her in the second person, saying her care team would like "
                "to talk something through with her privately at her next "
                "visit. Every other section must not reference it at "
                "all, must not add a closing note about it, and must not "
                "add an action item for it.",
            ]

    return lines


def build_narratives(
    patient: dict[str, Any],
    current: RiskAssessmentRecord,
    prior: RiskAssessmentRecord | None,
    prior_level: str | None,
    direction: str,
    conditions: list[dict[str, Any]],
    observations: list[dict[str, Any]],
    allergies: list[dict[str, Any]],
    medications: list[dict[str, Any]],
    onset: str | None,
    data_gaps: list[str],
    stale_measures: list[str],
) -> tuple[str, str]:
    """Render the clinician and patient-safe views of the same evidence.

    Returns:
        A (clinician_narrative, patient_narrative) pair. The patient view
        omits sensitive factors along with the conditions, medications and
        screening observations that would otherwise reveal them.
    """

    def render(include_sensitive: bool) -> str:
        lines = fhir_source.render_patient_header(patient)
        lines += [""]
        lines += _render_risk_block(
            current, prior_level, direction, include_sensitive
        )

        if prior and include_sensitive:
            lines += [
                "",
                "PREVIOUS ASSESSMENT",
                f"- {prior.level.upper()} (score {prior.score}) recorded "
                f"{prior.recorded}, {prior.citation}",
            ]

        lines += ["", "PREGNANCY"]
        lines.append(
            f"- Active pregnancy onset recorded: {onset}"
            if onset
            else "- No active pregnancy condition is recorded."
        )

        lines += ["", "PROBLEM LIST"]
        visible = _disclosable(conditions, include_sensitive)
        if visible:
            for resource in sorted(visible, key=_condition_onset):
                status = fhir_source.coding_text(resource.get("clinicalStatus"))
                lines.append(
                    f"- {resource_label(resource)} (status: {status}, "
                    f"onset: {_condition_onset(resource) or 'unknown'})"
                )
        else:
            lines.append("- No conditions recorded.")

        lines += ["", "ALLERGIES"]
        if allergies:
            for resource in allergies:
                lines.append(f"- {resource_label(resource)}")
        else:
            lines.append("- No known allergies recorded.")

        lines += ["", "ACTIVE MEDICATION ORDERS"]
        visible_medications = _disclosable(
            [
                resource
                for resource in medications
                if resource.get("status") == "active"
            ],
            include_sensitive,
            medication_label,
        )
        if visible_medications:
            for resource in visible_medications:
                lines.append(
                    f"- {medication_label(resource)} "
                    f"(ordered {resource.get('authoredOn', 'unknown')})"
                )
        else:
            lines.append("- No active medication orders recorded.")

        # Every measurement is dated and marked against the pregnancy onset.
        # Without this a value taken years before conception reads as current
        # prenatal data, which is exactly how the classifier under-rates
        # risk.
        lines += ["", "MEASUREMENTS (dated, marked relative to conception)"]
        measurement_lines = []
        for resource in sorted(
            _disclosable(observations, include_sensitive),
            key=fhir_source.sort_key,
        ):
            taken = fhir_source.observation_time(resource)
            if onset and taken:
                phase = (
                    "PRE-PREGNANCY BASELINE" if taken < onset else "PRENATAL"
                )
            else:
                phase = "UNDATED"
            measurement_lines.append(
                f"[{taken or 'undated'}] ({phase}) "
                f"{resource_label(resource)}: "
                f"{fhir_source.observation_value(resource)}"
            )
        lines += measurement_lines or ["- No observations recorded."]

        lines += ["", "GAPS IN THE RECORD"]
        lines += [f"- {gap}" for gap in data_gaps + stale_measures] or [
            "- No tracked prenatal measure is missing or out of date."
        ]

        return "\n".join(lines)

    return render(True), render(False)


class NoRiskAssessmentError(RuntimeError):
    """Raised when a patient has no persisted pregnancy risk classification."""


def _display_name(patient: dict[str, Any]) -> str:
    for entry in patient.get("name", []):
        given = " ".join(entry.get("given", []))
        name = f"{given} {entry.get('family', '')}".strip()
        if name:
            return name
    return "Unknown"


def build_context(
    bundle: dict[str, list[dict[str, Any]]],
    raw_resources: str = "",
) -> MaternalContext:
    """Assemble the evidence set both maternal documents render from.

    Args:
        bundle: Resource lists keyed by FHIR resource type.
        raw_resources: Serialised bundle retained as the document audit trail.

    Raises:
        NoRiskAssessmentError: If the patient has no pregnancy risk
            classification on file, since there is then no change to report.
    """

    patients = bundle.get("Patient") or []
    if not patients:
        raise NoRiskAssessmentError("No Patient resource in the bundle.")
    patient = patients[0]

    assessments = sort_assessments(
        [
            resource
            for resource in bundle.get("RiskAssessment") or []
            if "pregnan"
            in (
                fhir_source.coding_text(resource.get("code")).lower()
                + fhir_source.coding_text(resource.get("method")).lower()
            )
        ]
    )
    if not assessments:
        raise NoRiskAssessmentError(
            f"No pregnancy RiskAssessment recorded for patient "
            f"{patient.get('id', 'unknown')}."
        )

    current = assessments[0]
    prior = assessments[1] if len(assessments) > 1 else None

    conditions = bundle.get("Condition") or []
    observations = bundle.get("Observation") or []
    allergies = bundle.get("AllergyIntolerance") or []
    medications = bundle.get("MedicationRequest") or []

    onset = pregnancy_onset(conditions)
    data_gaps = find_data_gaps(observations)
    stale_measures = find_stale_measures(observations, onset)

    prior_level = prior.level if prior else current.stated_prior_level
    if prior_level == "unknown":
        prior_level = None
    direction = classify_direction(current.level, prior_level)

    clinician_narrative, patient_narrative = build_narratives(
        patient=patient,
        current=current,
        prior=prior,
        prior_level=prior_level,
        direction=direction,
        conditions=conditions,
        observations=observations,
        allergies=allergies,
        medications=medications,
        onset=onset,
        data_gaps=data_gaps,
        stale_measures=stale_measures,
    )

    return MaternalContext(
        patient_display=_display_name(patient),
        patient_id=str(patient.get("id", "")),
        current=current,
        prior=prior,
        pregnancy_onset=onset,
        clinician_narrative=clinician_narrative,
        patient_narrative=patient_narrative,
        med_orders=fhir_source.render_medication_orders(medications),
        data_gaps=data_gaps,
        stale_measures=stale_measures,
        raw_resources=raw_resources,
    )
