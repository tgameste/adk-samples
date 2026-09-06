# Copyright 2026 Google LLC
#
# Licensed under the Apache License, Version 2.0 (the "License");
# you may not use this file except in compliance with the License.
# You may obtain a copy of the License at
#
#     https://www.apache.org/licenses/LICENSE-2.0
#
# Unless required by applicable law or agreed to in writing, software
# distributed under the License is distributed on an "AS IS" BASIS,
# WITHOUT WARRANTIES OR CONDITIONS OF ANY KIND, either express or implied.
# See the License for the specific language governing permissions and
# limitations under the License.

"""Client for the remote FHIRDataAgent (Conversational Analytics API).

The remote agent speaks a Google variant of A2A rather than the published
spec, and three differences matter enough to hard-code here:

* The agent card is served from ``{base}/v1/card``, not the well-known path
  ``/.well-known/agent-card.json``, so generic A2A clients cannot discover it.
* The request body is the protobuf JSON form of ``a2a.v1.Message``: parts live
  under ``content``, ``role`` is the enum ``ROLE_USER``, and the spec's
  ``parts`` / ``kind`` fields are rejected outright.
* ``message:send`` returns only the trailing follow-up questions, so the answer
  is reachable only through ``message:stream``. Despite the card advertising an
  SSE extension, ``?sse=true`` is rejected; the response is a single JSON array
  of events.

The stream carries the generated SQL and the BigQuery job id alongside the
prose answer. Those are the reason this client parses the stream rather than
grabbing the final text: a population count with no query behind it cannot be
checked by anyone, and in a clinical setting an unverifiable number is worse
than no number.
"""

from __future__ import annotations

import logging
import os
import uuid
from typing import Any
from urllib.parse import urlparse

import google.auth
import google.auth.transport.requests
import requests

logger = logging.getLogger(__name__)

DEFAULT_AGENT_URL = (
    "https://geminidataanalytics.us.rep.googleapis.com/v1beta/a2a"
    "/projects/mktg-vdc-poc-r83n/locations/us"
    "/dataAgents/agent_eb1786f7-99d2-42ae-9022-f39ebb6fe19c"
)

_SCOPES = ["https://www.googleapis.com/auth/cloud-platform"]

# The endpoint comes from the environment, so it is an outbound request target
# under configuration control. Constrain it rather than trusting it.
_ALLOWED_HOST_SUFFIX = ".googleapis.com"

# Result tables are markdown and can run to thousands of rows. Truncate before
# the model sees them; the BigQuery job id is the route to the full result.
_MAX_TABLE_CHARS = 4000

_credentials: Any = None


def agent_endpoint() -> str:
    """Return the validated base URL of the remote data agent."""
    url = os.environ.get("FHIR_DATA_AGENT_URL", DEFAULT_AGENT_URL).rstrip("/")
    parsed = urlparse(url)
    if parsed.scheme != "https":
        raise ValueError(
            f"FHIR_DATA_AGENT_URL must use https, got {parsed.scheme!r}."
        )
    host = parsed.hostname or ""
    if not host.endswith(_ALLOWED_HOST_SUFFIX):
        raise ValueError(
            f"FHIR_DATA_AGENT_URL host {host!r} is not a Google API host."
        )
    return url


def _authorization() -> str:
    """Mint a bearer token from Application Default Credentials."""
    global _credentials
    if _credentials is None:
        _credentials, _ = google.auth.default(scopes=_SCOPES)
    if not _credentials.valid:
        _credentials.refresh(google.auth.transport.requests.Request())
    return f"Bearer {_credentials.token}"


def _gda_metadata(part: dict) -> dict:
    """Return the ``gda_message`` block that tags every part by subtype."""
    return (part.get("metadata") or {}).get("gda_message") or {}


def parse_stream(events: list[dict]) -> dict[str, Any]:
    """Fold the event array into one auditable result.

    Split out from the HTTP call so the wire format can be tested against
    recorded events without reaching the network.
    """
    answer: list[str] = []
    sql: list[str] = []
    jobs: list[dict] = []
    tables: list[str] = []
    thoughts: list[str] = []
    suggestions: list[str] = []
    context_id = ""
    failed = False

    for event in events:
        if "task" in event:
            context_id = event["task"].get("contextId") or context_id

        status_update = event.get("statusUpdate") or {}
        if status_update:
            context_id = status_update.get("contextId") or context_id
            status = status_update.get("status") or {}
            if status.get("state") == "TASK_STATE_FAILED":
                failed = True
            for part in (status.get("message") or {}).get("content", []):
                if _gda_metadata(part).get("subType") == "thought":
                    text = (part.get("text") or "").strip()
                    if text:
                        thoughts.append(text)
                payload = (part.get("data") or {}).get("data") or {}
                recommended = payload.get("recommendedQuestionsResponse") or {}
                suggestions.extend(recommended.get("questions", []))

        artifact = (event.get("artifactUpdate") or {}).get("artifact") or {}
        for part in artifact.get("parts", []):
            meta = _gda_metadata(part)
            subtype = meta.get("subType")
            if subtype == "final_response":
                answer.append((part.get("text") or "").strip())
            elif subtype == "generated_sql":
                statement = (meta.get("value") or "").strip()
                if statement:
                    sql.append(statement)
            elif subtype == "result_data":
                tables.append((part.get("text") or "").strip())
            elif subtype == "big_query_job":
                payload = (part.get("data") or {}).get("data") or {}
                # The same artifact also carries the scratch destination
                # table, which has no jobId and is not worth surfacing.
                if payload.get("jobId"):
                    jobs.append(payload)

    table = "\n\n".join(t for t in tables if t)
    truncated = len(table) > _MAX_TABLE_CHARS
    if truncated:
        table = table[:_MAX_TABLE_CHARS]

    return {
        "status": "error" if failed else "ok",
        "answer": "\n".join(a for a in answer if a),
        "sql": sql,
        "bigquery_jobs": jobs,
        "result_table": table,
        "result_truncated": truncated,
        "thoughts": thoughts,
        "suggested_followups": suggestions,
        "conversation_id": context_id,
    }


def query_fhir_data(question: str, conversation_id: str = "") -> dict[str, Any]:
    """Ask the FHIRDataAgent a question about the FHIR healthcare dataset.

    The remote agent writes and runs BigQuery SQL over FHIR resources exported
    to `mktg-vdc-poc-r83n.synth_healthcare` (44 tables: Patient, Condition,
    Observation, CarePlan, Encounter, MedicationRequest, and so on).

    Args:
      question: A natural-language question about the data.
      conversation_id: The `conversation_id` from a previous call, to ask a
        follow-up in the same context. Empty string starts a new conversation.

    Returns:
      A dict with `status`, the prose `answer`, the `sql` that produced it,
      the `bigquery_jobs` that ran, a markdown `result_table`, the agent's
      `thoughts`, `suggested_followups`, and the `conversation_id` to continue.
    """
    if not question.strip():
        return {"status": "error", "error": "question must not be empty."}

    message: dict[str, Any] = {
        "role": "ROLE_USER",
        "content": [{"text": question}],
        "messageId": uuid.uuid4().hex,
    }
    if conversation_id:
        message["contextId"] = conversation_id

    timeout = float(os.environ.get("FHIR_DATA_AGENT_TIMEOUT", "300"))

    try:
        endpoint = agent_endpoint()
        response = requests.post(
            f"{endpoint}/v1/message:stream",
            headers={
                "Authorization": _authorization(),
                "Content-Type": "application/json",
            },
            json={"message": message},
            timeout=timeout,
        )
    except Exception as exc:
        logger.exception("Call to the FHIR data agent failed.")
        return {"status": "error", "error": f"{type(exc).__name__}: {exc}"}

    if response.status_code != 200:
        # The body carries a google.rpc.Status explaining the rejection, and
        # it is far more useful to the model than the bare status code.
        return {
            "status": "error",
            "error": f"HTTP {response.status_code}: {response.text[:800]}",
        }

    try:
        events = response.json()
    except ValueError:
        return {
            "status": "error",
            "error": f"Response was not JSON: {response.text[:800]}",
        }

    if not isinstance(events, list):
        events = [events]

    return parse_stream(events)
