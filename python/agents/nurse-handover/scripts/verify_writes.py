"""Manual end-to-end check of the FHIR write path via the langcare MCP.

Exercises the three write verbs the agent now exposes -- fhir_create,
fhir_patch, and fhir_update -- against a real patient. Run this after IAM
setup and before cutting user traffic to a freshly deployed agent, so any
authorisation gap on the langcare or FHIR-store side surfaces here rather
than mid-conversation.

The script creates one clearly labelled DocumentReference (docStatus
preliminary, identifier system http://example.org/verify-writes) on the
target patient's chart, then patches and updates that resource. It never
touches Observation/Condition/MedicationRequest/etc., so a run cannot
influence clinical decision-making. The resource is left in place because
fhir_delete is not exposed to the agent; ops can locate and remove it by
searching DocumentReference?patient=<id>&identifier=verify-writes.

Requires a configured FHIR MCP endpoint (FHIR_MCP_URL/FHIR_MCP_TOKEN etc.),
so this is a developer script rather than a unit test.

Usage:
    uv run python scripts/verify_writes.py <patient-id> [--yes]
    uv run python scripts/verify_writes.py <patient-id> --schemas-only

--schemas-only prints the input schema of each write tool and exits without
writing anything. Use it to sanity-check that the argument shapes below still
match the deployed langcare MCP server before trusting the write attempts.
"""

import argparse
import asyncio
import base64
import json
import pathlib
import sys
import uuid
from datetime import UTC, datetime
from typing import Any

from dotenv import load_dotenv

sys.path.insert(0, str(pathlib.Path(__file__).parent.parent))

from nurse_handover import fhir_source

# Any identifier value grepable enough to distinguish this resource from
# real chart data. Ops can search DocumentReference?identifier=... to find
# and remove verify-writes artefacts.
VERIFY_SYSTEM = "http://example.org/verify-writes"

REQUIRED_TOOLS = ("fhir_read", "fhir_create", "fhir_patch", "fhir_update")


def _extract_json(result: Any) -> dict[str, Any]:
    """Return the first JSON payload in an MCP tool result."""

    if result.isError:
        raise RuntimeError(f"Tool returned an error: {result.content}")
    for block in result.content:
        text = getattr(block, "text", None)
        if text:
            return json.loads(text)
    return {}


def _test_document_reference(patient_id: str, marker: str) -> dict[str, Any]:
    """Build a benign DocumentReference for the write-path check."""

    now = datetime.now(UTC).isoformat()
    note = (
        f"This DocumentReference was created by scripts/verify_writes.py at "
        f"{now}. It exists only to verify the langcare MCP write path and "
        f"carries no clinical information. Safe to delete."
    )
    # base64 encoding matches FHIR Attachment.data. Kept small so the
    # resource rejects on size limits reveal themselves clearly rather than
    # silently.
    return {
        "resourceType": "DocumentReference",
        "status": "current",
        # preliminary blocks any clinical inference from the document
        # existing; entered-in-error would work too but obscures the purpose.
        "docStatus": "preliminary",
        "identifier": [{"system": VERIFY_SYSTEM, "value": marker}],
        "subject": {"reference": f"Patient/{patient_id}"},
        "date": now,
        "description": (
            f"verify_writes.py smoke test -- safe to delete (marker={marker})"
        ),
        "content": [
            {
                "attachment": {
                    "contentType": "text/plain",
                    "data": base64.b64encode(note.encode()).decode(),
                    "title": "verify-writes note",
                }
            }
        ],
    }


def _confirm(patient_id: str) -> None:
    """Prompt the operator before touching the FHIR store."""

    print(
        "\nAbout to write a preliminary DocumentReference to the langcare "
        f"FHIR store for patient {patient_id!r}, then patch and update it. "
        "The resource is tagged and non-clinical, but it is a real write.\n"
    )
    reply = input("Type 'yes' to proceed, anything else to abort: ").strip()
    if reply.lower() != "yes":
        print("Aborted.")
        raise SystemExit(2)


async def _list_and_print_schemas(
    session: fhir_source.ClientSession,
) -> None:
    """Print each write tool's input schema so shape mismatches are visible."""

    tools = await session.list_tools()
    available = {tool.name for tool in tools.tools}
    missing = [name for name in REQUIRED_TOOLS if name not in available]
    if missing:
        raise SystemExit(
            f"Langcare MCP is missing required tool(s): {missing}. "
            f"Available: {sorted(available)}"
        )

    print("Tool input schemas (langcare MCP):")
    for tool in tools.tools:
        if tool.name in REQUIRED_TOOLS:
            print(f"\n  {tool.name}: {tool.description or '(no description)'}")
            print(
                "    input_schema: "
                + json.dumps(tool.inputSchema, indent=6)[:800]
            )


async def main(patient_id: str, yes: bool, schemas_only: bool) -> int:
    load_dotenv()

    safe_id = fhir_source.validate_patient_id(patient_id)

    async with fhir_source._session() as session:
        await _list_and_print_schemas(session)

        if schemas_only:
            print("\n--schemas-only requested; not writing anything.")
            return 0

        # Confirm the patient actually exists before we start writing to it.
        patient_read = await session.call_tool(
            "fhir_read", {"resourceType": "Patient", "id": safe_id}
        )
        try:
            patient = _extract_json(patient_read)
        except RuntimeError as exc:
            print(f"\nFAIL: fhir_read on Patient/{safe_id} failed: {exc}")
            return 1
        print(
            f"\nPatient found: {patient.get('id')} "
            f"(gender={patient.get('gender')}, "
            f"birthDate={patient.get('birthDate')})"
        )

        if not yes:
            _confirm(safe_id)

        marker = f"verify-{uuid.uuid4().hex[:12]}"
        draft = _test_document_reference(safe_id, marker)
        print(f"\n[1/3] fhir_create -- DocumentReference marker={marker}")
        created = _extract_json(
            await session.call_tool(
                "fhir_create",
                {"resourceType": "DocumentReference", "resource": draft},
            )
        )
        resource_id = created.get("id")
        if not resource_id:
            print(f"FAIL: fhir_create returned no id. Body: {created}")
            return 1
        print(f"      created DocumentReference/{resource_id}")

        print("\n[2/3] fhir_patch -- change description")
        patched_description = (
            f"verify-writes patched at {datetime.now(UTC).isoformat()}"
        )
        try:
            _ = await session.call_tool(
                "fhir_patch",
                {
                    "resourceType": "DocumentReference",
                    "id": resource_id,
                    # JSON Patch (RFC 6902). Langcare may instead expect
                    # FHIRPath Patch as a Parameters resource; if this fails
                    # with "unsupported patch format", check the schema
                    # printed above and adjust the shape.
                    "patch": [
                        {
                            "op": "replace",
                            "path": "/description",
                            "value": patched_description,
                        }
                    ],
                },
            )
        except Exception as exc:
            print(f"FAIL: fhir_patch failed: {exc}")
            print(
                "Check the fhir_patch input schema printed above; the "
                "langcare server may accept a different patch encoding "
                "(FHIRPath Patch, JSON Merge Patch, etc.)."
            )
            return 1
        read_back = _extract_json(
            await session.call_tool(
                "fhir_read",
                {"resourceType": "DocumentReference", "id": resource_id},
            )
        )
        if read_back.get("description") != patched_description:
            print(
                "FAIL: patch did not stick. "
                f"description={read_back.get('description')!r}"
            )
            return 1
        print("      patch confirmed")

        print("\n[3/3] fhir_update -- whole-resource replace, add note")
        # fhir_update replaces the entire resource, so any field omitted here
        # would be dropped. Round-tripping the read-back body is the safe
        # pattern: mutate one field, send everything else unchanged.
        replacement = dict(read_back)
        replacement["description"] = (
            f"verify-writes updated at {datetime.now(UTC).isoformat()}"
        )
        _ = _extract_json(
            await session.call_tool(
                "fhir_update",
                {
                    "resourceType": "DocumentReference",
                    "id": resource_id,
                    "resource": replacement,
                },
            )
        )
        read_final = _extract_json(
            await session.call_tool(
                "fhir_read",
                {"resourceType": "DocumentReference", "id": resource_id},
            )
        )
        if read_final.get("description") != replacement["description"]:
            print(
                "FAIL: update did not stick. "
                f"description={read_final.get('description')!r}"
            )
            return 1
        print("      update confirmed")

        print(
            f"\nOK. All three write verbs work for the deployed identity.\n"
            f"Left in place for manual cleanup: "
            f"DocumentReference/{resource_id} "
            f"(identifier system {VERIFY_SYSTEM}, value {marker})."
        )
    return 0


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("patient_id")
    parser.add_argument(
        "--yes",
        action="store_true",
        help="Skip the interactive confirmation prompt.",
    )
    parser.add_argument(
        "--schemas-only",
        action="store_true",
        help="Print the write tool schemas and exit without writing.",
    )
    args = parser.parse_args()
    raise SystemExit(
        asyncio.run(main(args.patient_id, args.yes, args.schemas_only))
    )
