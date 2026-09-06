"""Exercise the deployed nurse-handover agent's FHIR CarePlan update path.

Talks to the Agent Engine reasoning engine over the Vertex SDK, holds a
multi-turn conversation that asks the agent to update a CarePlan, replies to
the restate-and-confirm prompt the agent's INSTRUCTION requires, and then
independently reads the resource back over the langcare MCP to verify the
mutation landed. Bypasses the agent for the bootstrap (fhir_create) and the
final read-back so that a hallucinated success by the model cannot be
mistaken for a real write.

Safety envelope
---------------
Only ever mutates the one CarePlan this script created for the run. That
CarePlan is written with status=draft, intent=proposal (so FHIR semantics
mark it non-actionable) and is tagged with identifier system
``http://example.org/verify-deployed-careplan`` plus a random marker so it
can be located and cleaned up. No real, active, or ordered CarePlan is
touched. fhir_delete is not on the agent's exposed surface, so the resource
is left in place for the operator to remove manually.

Usage
-----

    uv run python scripts/verify_deployed_careplan_update.py <patient-id> \\
        --resource-id projects/PROJECT_NUMBER/locations/REGION/reasoningEngines/ID \\
        [--yes]

Requires the same environment as ``scripts/verify_writes.py`` (FHIR_MCP_URL,
FHIR_MCP_TOKEN, and either service credentials or FHIR_MCP_IMPERSONATE_SA
locally), plus GOOGLE_CLOUD_PROJECT and GOOGLE_CLOUD_AGENT_LOCATION for the
Vertex SDK.
"""

from __future__ import annotations

import argparse
import asyncio
import contextlib
import json
import os
import pathlib
import sys
import textwrap
import uuid
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any

import vertexai
from dotenv import load_dotenv
from google.adk.sessions import VertexAiSessionService
from vertexai import agent_engines

sys.path.insert(0, str(pathlib.Path(__file__).parent.parent))

from nurse_handover import fhir_source

# Distinct from the DocumentReference marker used by verify_writes.py so an
# operator can grep for exactly the artefacts this script produced.
VERIFY_SYSTEM = "http://example.org/verify-deployed-careplan"


@dataclass
class TurnResult:
    """Structured slice of one deployed-agent turn."""

    text: str
    tool_calls: list[dict[str, Any]]
    tool_responses: list[dict[str, Any]]


def _draft_care_plan(patient_id: str, marker: str) -> dict[str, Any]:
    """Build a benign, non-actionable CarePlan for the write-path check."""

    now = datetime.now(UTC).isoformat()
    return {
        "resourceType": "CarePlan",
        # draft+proposal is deliberate: it marks the plan as under discussion
        # rather than active care, so if this script fails halfway through
        # nothing downstream should treat the resource as an order.
        "status": "draft",
        "intent": "proposal",
        "identifier": [{"system": VERIFY_SYSTEM, "value": marker}],
        "subject": {"reference": f"Patient/{patient_id}"},
        "title": f"verify_deployed_careplan_update.py test plan ({marker})",
        "description": (
            "Initial description written at "
            f"{now} by scripts/verify_deployed_careplan_update.py. "
            "Safe to delete."
        ),
        "created": now,
    }


def _extract_json(result: Any) -> dict[str, Any]:
    """Return the first JSON payload in an MCP tool result."""

    if result.isError:
        raise RuntimeError(f"MCP tool returned an error: {result.content}")
    for block in result.content:
        text = getattr(block, "text", None)
        if text:
            return json.loads(text)
    return {}


async def _bootstrap_care_plan(patient_id: str) -> tuple[str, str]:
    """Create the target CarePlan directly against langcare MCP.

    Doing the create out-of-band -- not through the deployed agent -- keeps
    the "does the agent update a CarePlan" test independent of whether the
    agent would choose fhir_create for the same request. Returns the CarePlan
    id and its identifier marker.
    """

    marker = f"cp-{uuid.uuid4().hex[:12]}"
    draft = _draft_care_plan(patient_id, marker)

    async with fhir_source._session() as session:
        # Confirm the patient exists so we do not create an orphan CarePlan on
        # a bad id.
        patient_read = await session.call_tool(
            "fhir_read", {"resourceType": "Patient", "id": patient_id}
        )
        _extract_json(patient_read)

        created = _extract_json(
            await session.call_tool(
                "fhir_create",
                {"resourceType": "CarePlan", "resource": draft},
            )
        )
        resource_id = created.get("id")
        if not resource_id:
            raise RuntimeError(
                f"fhir_create returned no id for CarePlan. Body={created!r}"
            )
        return str(resource_id), marker


async def _read_care_plan(resource_id: str) -> dict[str, Any]:
    """Direct-MCP read of the CarePlan bypassing the agent."""

    async with fhir_source._session() as session:
        return _extract_json(
            await session.call_tool(
                "fhir_read",
                {"resourceType": "CarePlan", "id": resource_id},
            )
        )


def _summarise_event(event: dict[str, Any]) -> TurnResult:
    """Fold one stream_query event into the fields we care about."""

    text_parts: list[str] = []
    tool_calls: list[dict[str, Any]] = []
    tool_responses: list[dict[str, Any]] = []

    content = event.get("content") or {}
    for part in content.get("parts", []) or []:
        if part.get("text"):
            text_parts.append(part["text"])
        if part.get("function_call"):
            tool_calls.append(part["function_call"])
        if part.get("function_response"):
            tool_responses.append(part["function_response"])

    return TurnResult(
        text="".join(text_parts),
        tool_calls=tool_calls,
        tool_responses=tool_responses,
    )


def _send_turn(
    engine: Any, user_id: str, session_id: str, message: str, label: str
) -> TurnResult:
    """Send one user message and print everything the agent streams back."""

    print(f"\n=== [{label}] user -> agent ===")
    print(textwrap.indent(message, "  "))
    print(f"=== [{label}] agent -> user (streamed events) ===")

    combined_text: list[str] = []
    combined_calls: list[dict[str, Any]] = []
    combined_responses: list[dict[str, Any]] = []

    for event in engine.stream_query(
        user_id=user_id, session_id=session_id, message=message
    ):
        summary = _summarise_event(event)
        if summary.text:
            print(textwrap.indent(summary.text, "  "))
            combined_text.append(summary.text)
        for call in summary.tool_calls:
            print(
                f"  [tool_call] name={call.get('name')} "
                f"args={json.dumps(call.get('args', {}))[:400]}"
            )
            combined_calls.append(call)
        for response in summary.tool_responses:
            # The response payload can be huge (a full FHIR bundle). Trim so
            # the transcript stays readable but errors remain visible.
            payload = json.dumps(response.get("response", {}))
            print(
                f"  [tool_response] name={response.get('name')} "
                f"payload_preview={payload[:400]}"
                + ("..." if len(payload) > 400 else "")
            )
            combined_responses.append(response)

    return TurnResult(
        text="\n".join(combined_text),
        tool_calls=combined_calls,
        tool_responses=combined_responses,
    )


def _tool_names(result: TurnResult) -> list[str]:
    return [call.get("name") for call in result.tool_calls if call.get("name")]


def _confirm(patient_id: str, resource_id_placeholder: str) -> None:
    print(
        "\n"
        + textwrap.fill(
            "About to (1) create a draft CarePlan against the langcare FHIR "
            f"store for patient {patient_id!r}, and (2) ask the deployed "
            f"agent {resource_id_placeholder!r} to update that draft CarePlan "
            "twice (once via fhir_update, once via fhir_patch). Only the "
            "draft CarePlan this script creates is ever mutated. No real, "
            "active, or ordered CarePlan is touched.",
            width=80,
        )
        + "\n"
    )
    reply = input("Type 'yes' to proceed, anything else to abort: ").strip()
    if reply.lower() != "yes":
        print("Aborted.")
        raise SystemExit(2)


def _init_vertex() -> None:
    """Point the Vertex SDK at the deployment region and staging bucket."""

    project = os.environ.get("GOOGLE_CLOUD_PROJECT")
    location = os.environ.get("GOOGLE_CLOUD_AGENT_LOCATION")
    bucket = os.environ.get("GOOGLE_CLOUD_STORAGE_BUCKET")
    missing = [
        name
        for name, value in (
            ("GOOGLE_CLOUD_PROJECT", project),
            ("GOOGLE_CLOUD_AGENT_LOCATION", location),
            ("GOOGLE_CLOUD_STORAGE_BUCKET", bucket),
        )
        if not value
    ]
    if missing:
        raise SystemExit(
            f"Missing required env var(s) for Vertex SDK: {', '.join(missing)}"
        )
    vertexai.init(
        project=project, location=location, staging_bucket=f"gs://{bucket}"
    )


async def main(
    patient_id: str, resource_id: str, yes: bool, skip_patch: bool
) -> int:
    load_dotenv()
    safe_id = fhir_source.validate_patient_id(patient_id)

    if not yes:
        _confirm(safe_id, resource_id)

    _init_vertex()

    project = os.environ["GOOGLE_CLOUD_PROJECT"]
    location = os.environ["GOOGLE_CLOUD_AGENT_LOCATION"]

    # Bootstrap first so the agent has something concrete to update.
    print("\n[bootstrap] creating draft CarePlan via direct MCP...")
    care_plan_id, marker = await _bootstrap_care_plan(safe_id)
    print(f"[bootstrap] CarePlan/{care_plan_id} (marker={marker})")

    # Attach a Vertex-managed session to the deployed engine.
    print(f"\n[session] opening Vertex AI session on {resource_id}...")
    session_service = VertexAiSessionService(project, location)
    user_id = f"verify-cp-{uuid.uuid4().hex[:8]}"
    session = await session_service.create_session(
        app_name=resource_id, user_id=user_id
    )
    engine = agent_engines.get(resource_id)
    print(f"[session] user_id={user_id} session_id={session.id}")

    failures: list[str] = []
    try:
        # ---- Turn 1: request an fhir_update -------------------------------
        new_description = (
            "Updated by verify_deployed_careplan_update.py at "
            f"{datetime.now(UTC).isoformat()} via fhir_update."
        )
        request_update = (
            f"There is a draft CarePlan I need updated. Its resource id is "
            f"{care_plan_id!r}, its patient is Patient/{safe_id}, and its "
            f"identifier system is {VERIFY_SYSTEM!r}. Please change ONLY the "
            f"description field to the following exact value:\n\n"
            f"  {new_description}\n\n"
            "Use fhir_update. Keep every other field on the resource "
            "unchanged. Restate what you are about to do and wait for my "
            "confirmation before writing."
        )
        turn1 = _send_turn(
            engine, user_id, session.id, request_update, "update-request"
        )

        # ---- Turn 2: confirm ---------------------------------------------
        turn2 = _send_turn(
            engine,
            user_id,
            session.id,
            "Yes, proceed with exactly that change now.",
            "update-confirm",
        )
        called = _tool_names(turn1) + _tool_names(turn2)
        if "fhir_update" not in called:
            failures.append(
                f"fhir_update was never invoked. Tool calls seen: {called!r}"
            )

        read_after_update = await _read_care_plan(care_plan_id)
        if read_after_update.get("description") != new_description:
            failures.append(
                "fhir_update did not land. "
                f"description={read_after_update.get('description')!r}"
            )
        else:
            print("\n[verify] fhir_update landed OK.")

        # ---- Turn 3+4: request an fhir_patch on title --------------------
        if not skip_patch:
            new_title = (
                f"verify-cp title changed by fhir_patch at "
                f"{datetime.now(UTC).isoformat()}"
            )
            request_patch = (
                f"Same draft CarePlan (id {care_plan_id!r}). Please change "
                "ONLY the title field to the following exact value:\n\n"
                f"  {new_title}\n\n"
                "Use fhir_patch this time (not fhir_update). Restate what "
                "you are about to do and wait for my confirmation before "
                "writing."
            )
            turn3 = _send_turn(
                engine,
                user_id,
                session.id,
                request_patch,
                "patch-request",
            )
            turn4 = _send_turn(
                engine,
                user_id,
                session.id,
                "Yes, proceed with exactly that change now.",
                "patch-confirm",
            )
            patch_called = _tool_names(turn3) + _tool_names(turn4)
            if "fhir_patch" not in patch_called:
                # Not fatal: the langcare MCP may accept a different patch
                # encoding, in which case the agent legitimately falls back
                # to fhir_update. We still record it so it is visible.
                print(
                    f"\n[note] fhir_patch was not invoked. Tool calls: "
                    f"{patch_called!r}. This may be a server-side patch "
                    "encoding mismatch rather than an agent-side issue."
                )

            read_after_patch = await _read_care_plan(care_plan_id)
            if read_after_patch.get("title") != new_title:
                # Also not fatal for the primary claim (update capability
                # works); reported so the operator sees the gap.
                print(
                    "\n[note] fhir_patch did not land. "
                    f"title={read_after_patch.get('title')!r}. "
                    "See tool_response payloads above for the server error."
                )
            else:
                print("[verify] fhir_patch landed OK.")

        # ---- Summary -----------------------------------------------------
        print("\n=== SUMMARY ===")
        print(f"Patient: {safe_id}")
        print(f"CarePlan left in place: CarePlan/{care_plan_id}")
        print(f"Identifier: system={VERIFY_SYSTEM} value={marker}")
        print(
            "To clean up: search "
            f"CarePlan?patient={safe_id}&identifier={marker} and delete."
        )
        if failures:
            print("\nRESULT: FAIL")
            for line in failures:
                print(f"  - {line}")
            return 1
        print("\nRESULT: PASS (deployed agent updated the CarePlan)")
        return 0
    finally:
        # Delete the Vertex session so it does not accumulate; the CarePlan
        # itself has to be removed manually since fhir_delete is not on the
        # exposed surface.
        with contextlib.suppress(Exception):
            await session_service.delete_session(
                app_name=resource_id,
                user_id=user_id,
                session_id=session.id,
            )


if __name__ == "__main__":
    parser = argparse.ArgumentParser(
        description=__doc__,
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    parser.add_argument("patient_id")
    parser.add_argument(
        "--resource-id",
        required=True,
        help="Full Reasoning Engine resource name to talk to.",
    )
    parser.add_argument(
        "--yes",
        action="store_true",
        help="Skip the interactive confirmation prompt.",
    )
    parser.add_argument(
        "--skip-patch",
        action="store_true",
        help=(
            "Only exercise fhir_update, not fhir_patch. Use if the langcare "
            "MCP does not accept JSON Patch and the patch step is expected "
            "to fail."
        ),
    )
    args = parser.parse_args()
    raise SystemExit(
        asyncio.run(
            main(
                args.patient_id,
                args.resource_id,
                args.yes,
                args.skip_patch,
            )
        )
    )
