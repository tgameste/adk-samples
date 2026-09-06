"""Manual end-to-end check of the maternal document pipeline.

Requires a configured FHIR MCP endpoint and model credentials, so this is a
developer script rather than a unit test. It exists because the redaction
policy can only be proven against real records: the unit suite gained its
screening-observation case after a live run leaked one.

Writes the generated documents to .verify-output/, which is gitignored
because the contents are derived from a real patient record.

Usage:
    uv run python scripts/verify_maternal.py <patient-id>
"""

import asyncio
import os
import pathlib
import sys

from dotenv import load_dotenv
from google import genai

sys.path.insert(0, str(pathlib.Path(__file__).parent.parent))

from nurse_handover import fhir_source, maternal, summary

OUT_DIR = pathlib.Path(__file__).parent.parent / ".verify-output"


async def main(patient_id: str) -> int:
    load_dotenv()

    bundle = await fhir_source.fetch_maternal_bundle(patient_id)
    print("Fetched resources:")
    for resource_type, resources in bundle.items():
        print(f"  {resource_type}: {len(resources)}")

    context = maternal.build_context(bundle)
    print("\nRisk summary:")
    for key, value in context.summary().items():
        print(f"  {key}: {value}")

    print(f"\nDirection: {context.direction}")
    print(
        f"Withheld from patient letter: "
        f"{[f.name for f in context.sensitive_factors]}"
    )

    leaked = [
        keyword
        for keyword in maternal.SENSITIVE_KEYWORDS
        if keyword in context.patient_narrative.lower()
    ]
    print(
        f"Sensitive keywords leaked into patient narrative: {leaked or 'none'}"
    )
    if leaked:
        print("FAIL: redaction did not hold")
        return 1

    client = genai.Client()
    section_model = os.environ.get("SECTION_MODEL_NAME", "gemini-3.5-flash")
    summary_model = os.environ.get("SUMMARY_MODEL_NAME", "gemini-3.5-flash")
    generated_at = "verification run"

    ob = summary.Summarizer(
        section_model=section_model,
        summary_model=summary_model,
        client=client,
        spec=summary.OB_HANDOFF_SPEC,
    ).render(
        inputs={"time_bound_document": context.clinician_narrative},
        composition_fields={
            "patient_display": context.patient_display,
            "patient_id": context.patient_id,
            "risk_level": context.current.level.upper(),
            "prior_level": (
                context.prior_level or "no previous assessment"
            ).upper(),
            "direction": context.direction,
            "recorded": context.current.recorded,
            "citation": context.current.citation,
            "generated_at": generated_at,
        },
    )
    letter = summary.Summarizer(
        section_model=section_model,
        summary_model=summary_model,
        client=client,
        spec=summary.PATIENT_LETTER_SPEC,
    ).render(
        inputs={"time_bound_document": context.patient_narrative},
        composition_fields={
            "patient_display": context.patient_display,
            "generated_at": generated_at,
        },
    )

    OUT_DIR.mkdir(exist_ok=True)
    (OUT_DIR / "evidence.txt").write_text(context.clinician_narrative)
    (OUT_DIR / "ob-followup.md").write_text(ob.text or "")
    (OUT_DIR / "patient-instructions.md").write_text(letter.text or "")
    print(f"\nWrote three files to {OUT_DIR}")

    letter_text = (letter.text or "").lower()
    letter_leaks = [
        keyword
        for keyword in maternal.SENSITIVE_KEYWORDS
        if keyword in letter_text
    ]
    print(f"Sensitive keywords in generated letter: {letter_leaks or 'none'}")
    return 1 if letter_leaks else 0


if __name__ == "__main__":
    if len(sys.argv) != 2:
        print(__doc__)
        raise SystemExit(2)
    raise SystemExit(asyncio.run(main(sys.argv[1])))
