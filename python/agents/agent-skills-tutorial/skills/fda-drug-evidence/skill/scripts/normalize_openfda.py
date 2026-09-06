#!/usr/bin/env python3
"""Normalize raw openFDA drug responses into stable agent evidence envelopes."""

from __future__ import annotations

import argparse
import json
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

ENDPOINT_TO_OPERATION = {
    "label": "get_label",
    "pregnancy-label": "get_pregnancy_label_evidence",
    "event": "get_adverse_event_signals",
    "ndc": "get_product",
    "enforcement": "get_recalls",
    "drugsfda": "get_regulatory_status",
}
ENDPOINT_URL = {
    "label": "/drug/label.json",
    "pregnancy-label": "/drug/label.json",
    "event": "/drug/event.json",
    "ndc": "/drug/ndc.json",
    "enforcement": "/drug/enforcement.json",
    "drugsfda": "/drug/drugsfda.json",
}
EVIDENCE_CLASS = {
    "label": "FDA_LABELING",
    "pregnancy-label": "FDA_LABELING",
    "event": "POST_MARKET_REPORTING_SIGNAL",
    "ndc": "FDA_PRODUCT_IDENTITY",
    "enforcement": "FDA_RECALL_ENFORCEMENT",
    "drugsfda": "FDA_REGULATORY_RECORD",
}
LABEL_SECTIONS = [
    "indications_and_usage", "boxed_warning", "contraindications", "warnings",
    "warnings_and_cautions", "precautions", "adverse_reactions", "drug_interactions",
    "drug_and_or_laboratory_test_interactions", "dosage_and_administration",
    "dosage_forms_and_strengths", "clinical_pharmacology", "mechanism_of_action",
    "pharmacodynamics", "pharmacokinetics", "overdosage",
]
MATERNAL_SECTIONS = [
    "pregnancy", "pregnancy_or_breast_feeding", "labor_and_delivery", "nursing_mothers",
    "use_in_specific_populations", "teratogenic_effects", "nonteratogenic_effects",
    "carcinogenesis_and_mutagenesis_and_impairment_of_fertility",
]


def first(value: Any) -> Any:
    if isinstance(value, list):
        return value[0] if value else None
    return value


def medication_from_openfda(obj: dict[str, Any] | None) -> dict[str, Any]:
    obj = obj or {}
    return {
        "name": first(obj.get("generic_name")) or first(obj.get("brand_name")) or first(obj.get("substance_name")),
        "rxcui": first(obj.get("rxcui")),
        "ndc": first(obj.get("product_ndc")) or first(obj.get("package_ndc")),
        "application_number": first(obj.get("application_number")),
        "brand_name": first(obj.get("brand_name")),
        "generic_name": first(obj.get("generic_name")),
        "route": obj.get("route") or [],
        "dosage_form": obj.get("dosage_form") or [],
    }


def record_dates(records: list[dict[str, Any]]) -> list[str]:
    keys = ["effective_time", "receivedate", "receiptdate", "transmissiondate", "report_date", "recall_initiation_date"]
    vals: list[str] = []
    for rec in records:
        for key in keys:
            value = rec.get(key)
            if isinstance(value, str) and value and value not in vals:
                vals.append(value)
    return vals


def normalize_label(records: list[dict[str, Any]], pregnancy_only: bool) -> tuple[dict[str, Any], list[dict[str, Any]]]:
    med = medication_from_openfda(records[0].get("openfda") if records else {})
    sections = MATERNAL_SECTIONS + ["boxed_warning", "contraindications", "warnings", "warnings_and_cautions", "drug_interactions", "dosage_and_administration"] if pregnancy_only else LABEL_SECTIONS + MATERNAL_SECTIONS
    findings: list[dict[str, Any]] = []
    for idx, rec in enumerate(records):
        selected = {name: rec[name] for name in sections if rec.get(name)}
        if selected:
            findings.append({
                "record_index": idx,
                "set_id": rec.get("set_id"),
                "id": rec.get("id"),
                "version": rec.get("version"),
                "effective_time": rec.get("effective_time"),
                "sections": selected,
            })
    return med, findings


def normalize_event(records: list[dict[str, Any]]) -> tuple[dict[str, Any], list[dict[str, Any]]]:
    med: dict[str, Any] = {"name": None, "rxcui": None, "ndc": None, "application_number": None}
    findings: list[dict[str, Any]] = []
    for rec in records:
        patient = rec.get("patient") or {}
        drugs = patient.get("drug") or []
        reactions = [r.get("reactionmeddrapt") for r in (patient.get("reaction") or []) if r.get("reactionmeddrapt")]
        normalized_drugs = []
        for drug in drugs:
            ofda = drug.get("openfda") or {}
            m = medication_from_openfda(ofda)
            if not med.get("rxcui") and (m.get("rxcui") or m.get("name")):
                med = m
            normalized_drugs.append({
                "medicinalproduct": drug.get("medicinalproduct"),
                "drugcharacterization": drug.get("drugcharacterization"),
                "drugindication": drug.get("drugindication"),
                "openfda": m,
            })
        findings.append({
            "safetyreportid": rec.get("safetyreportid"),
            "serious": rec.get("serious") == "1" or rec.get("serious") == 1,
            "death_reported": rec.get("seriousnessdeath") == "1" or rec.get("seriousnessdeath") == 1,
            "receivedate": rec.get("receivedate"),
            "reactions": reactions,
            "drugs": normalized_drugs,
        })
    return med, findings


def normalize_generic(records: list[dict[str, Any]], endpoint: str) -> tuple[dict[str, Any], list[dict[str, Any]]]:
    rec0 = records[0] if records else {}
    if endpoint == "ndc":
        ofda = rec0.get("openfda") or {}
        med = medication_from_openfda(ofda)
        med["name"] = med.get("name") or rec0.get("generic_name") or rec0.get("brand_name")
        med["ndc"] = med.get("ndc") or rec0.get("product_ndc")
        fields = ["product_ndc", "generic_name", "brand_name", "labeler_name", "dosage_form", "route", "active_ingredients", "packaging", "marketing_category", "application_number", "openfda"]
    elif endpoint == "enforcement":
        med = medication_from_openfda(rec0.get("openfda") or {})
        fields = ["recall_number", "classification", "status", "reason_for_recall", "recalling_firm", "product_description", "product_quantity", "distribution_pattern", "code_info", "recall_initiation_date", "report_date", "event_id", "openfda"]
    else:
        med = medication_from_openfda(rec0.get("openfda") or {})
        med["application_number"] = med.get("application_number") or rec0.get("application_number")
        fields = ["application_number", "sponsor_name", "products", "submissions", "openfda"]
    return med, [{k: rec.get(k) for k in fields if k in rec} for rec in records]


def normalize(payload: dict[str, Any], endpoint: str, query: str | None = None) -> dict[str, Any]:
    records = payload.get("results") or []
    if not isinstance(records, list):
        raise ValueError("openFDA payload 'results' must be an array")
    if endpoint in {"label", "pregnancy-label"}:
        med, findings = normalize_label(records, endpoint == "pregnancy-label")
    elif endpoint == "event":
        med, findings = normalize_event(records)
    else:
        med, findings = normalize_generic(records, endpoint)

    meta = payload.get("meta") or {}
    limitations = ["openFDA public data must not be used alone to make medical-care decisions."]
    semantics = {"patient_specific_decision": False}
    if endpoint == "event":
        limitations.extend([
            "FAERS reports do not establish that a drug caused an event.",
            "Report counts do not estimate incidence, prevalence, or comparative risk.",
        ])
        semantics.update({"causality_established": False, "incidence_estimate": False})
    if not records:
        limitations.append("No matching records were returned for this query; this is not evidence of absence.")

    return {
        "operation": ENDPOINT_TO_OPERATION[endpoint],
        "evidence_class": EVIDENCE_CLASS[endpoint],
        "medication": med,
        "summary": f"Normalized {len(records)} openFDA record(s).",
        "findings": findings,
        "limitations": limitations,
        "provenance": {
            "source": "openFDA",
            "endpoint": ENDPOINT_URL[endpoint],
            "query": query,
            "retrieved_at": datetime.now(timezone.utc).isoformat(),
            "meta_last_updated": meta.get("last_updated"),
            "record_dates": record_dates(records),
            "result_count": len(records),
        },
        "semantics": semantics,
    }


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("endpoint", choices=sorted(ENDPOINT_TO_OPERATION))
    parser.add_argument("input", type=Path)
    parser.add_argument("--query")
    parser.add_argument("--output", type=Path)
    args = parser.parse_args()
    payload = json.loads(args.input.read_text())
    result = normalize(payload, args.endpoint, args.query)
    text = json.dumps(result, indent=2, ensure_ascii=False)
    if args.output:
        args.output.write_text(text + "\n")
    else:
        print(text)


if __name__ == "__main__":
    main()
