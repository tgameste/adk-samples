# FHIR Data Agent

Answers natural-language questions about FHIR healthcare data held in
BigQuery, and returns the SQL and the BigQuery job id that produced every
answer.

The agent itself is deliberately thin. The analytical work happens in a remote
[Conversational Analytics API](https://cloud.google.com/gemini/docs/conversational-analytics-api)
data agent (`FHIRDataAgent`) that writes and runs BigQuery SQL over
`mktg-vdc-poc-r83n.synth_healthcare` — 44 tables of FHIR resources: `Patient`,
`Condition`, `Observation`, `CarePlan`, `Encounter`, `MedicationRequest`,
`PlanDefinition`, and so on.

## Why a wrapper at all

The remote agent returns prose. "There are 10 Patient records" is useless on
its own, because nobody can tell a correct count from a wrong one without
seeing the query. The stream also carries the generated SQL, the BigQuery job
id, and the result table — this agent's job is to make sure those travel with
the answer instead of being discarded.

## Talking to the remote agent

The remote service speaks a Google variant of A2A rather than the published
spec. Three differences are load-bearing, and all three were found by probing
the live endpoint:

| | Published A2A | This endpoint |
|---|---|---|
| Agent card | `/.well-known/agent-card.json` | `/v1/card` (well-known path 404s) |
| Message body | `{"role": "user", "parts": [...], "kind": "message"}` | `{"message": {"role": "ROLE_USER", "content": [...]}}` |
| Streaming | SSE via `?sse=true` | `?sse=true` is rejected; one JSON array of events |

`message:send` also exists but returns only the trailing follow-up questions,
never the answer, so `message:stream` is the only usable entry point.

Events arrive as `task`, `statusUpdate`, and `artifactUpdate`. The parts that
matter are tagged by `metadata.gda_message.subType`:

| Subtype | Carries |
|---|---|
| `final_response` | The prose answer |
| `generated_sql` | The SQL, in `metadata.value` rather than the part text |
| `big_query_job` | `projectId` / `jobId` / `location` |
| `result_data` | The result as a markdown table |
| `thought` | Progress narration |

`app/data_agent.py` folds all of that into one dict, and `parse_stream` is
split out from the HTTP call so `tests/unit/test_data_agent.py` can exercise
the wire format against a recorded response without touching the network.

## Data source and freshness

This is a BigQuery **export** of FHIR resources, not the live FHIR store, so
the two can disagree. The agent will answer per-patient questions from it, but
is instructed to name the source when it does, so a reader knows whether they
are looking at analytics data or the record of care.

## Authentication

Application Default Credentials throughout — no key or token is stored. The
caller needs permission to invoke the data agent, and because the remote agent
runs its queries as the caller, also BigQuery read access:

```
roles/geminidataanalytics.dataAgentUser
roles/geminidataanalytics.viewer
roles/cloudaicompanion.user
roles/bigquery.jobUser
BigQuery read on mktg-vdc-poc-r83n.synth_healthcare
```

`cloudaicompanion.user` is the one worth remembering. Conversational Analytics
opens a Gemini for Google Cloud topic per conversation, so without it the agent
card still reads back fine and every actual question fails with a bare
`HTTP 500: Internal error encountered`. No permission is named in the response;
the denial appears only in the audit log:

```bash
gcloud logging read \
  'protoPayload.authenticationInfo.principalEmail="<caller>"' \
  --project mktg-vdc-poc-r83n --freshness=30m \
  --format='value(protoPayload.methodName,protoPayload.status.message)'
```

`setup_sa.sh` provisions a dedicated service account with all of the above.

`FHIR_DATA_AGENT_URL` is an outbound request target under configuration
control, so `agent_endpoint()` requires https on a `*.googleapis.com` host and
raises otherwise.

## Layout

```
app/data_agent.py   A2A client: auth, request shape, stream parsing
app/agent.py        The ADK agent and its instruction
main.py             Agent Engine entrypoint (main:app)
deploy.py           Create or update the reasoning engine
```

## Setup

Prerequisites: Python 3.11+, [uv](https://docs.astral.sh/uv/), the `gcloud`
CLI, and a Google Cloud project with the Conversational Analytics API enabled
and a data agent already created over the target BigQuery dataset.

```bash
gcloud auth application-default login
cp .env.example .env      # point FHIR_DATA_AGENT_URL at your data agent
uv sync --all-groups
uv run pytest tests -q    # hermetic: no network, no cloud access needed
```

## Running

```bash
uv run adk web
```

Then ask something like "How many Condition records are there, and what are
the 3 most common condition display names?" The answer comes back with the
`UNNEST(t.code.coding)` query that produced it and the BigQuery job id that
ran it.

## Deploying

```bash
./setup_sa.sh                              # once, provisions the identity
uv run python deploy.py                    # create
uv run python deploy.py --engine-id 12345  # update in place
```

Currently deployed to `us-central1` as reasoning engine
`5634765645154353152`, running as `fhir-data-agent-sa`.
