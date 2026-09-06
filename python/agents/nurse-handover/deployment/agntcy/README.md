# AGNTCY Directory Registration

This directory holds the OASF (Open Agentic Schema Format) record that
describes `nurse_handover_assistant` for the [AGNTCY
Directory](https://github.com/agntcy/dir). The Directory is a
content-addressable index of agent capability records that peer agents
consult during discovery — think npm registry, for agents.

## What's here

- [`record.json`](./record.json) — the pretty-printed OASF 1.0.0 record for
  the deployed A2A endpoint. Regenerate it from the ADK agent's
  `AgentCardBuilder` output when the agent's public surface (name,
  description, function tools) changes; hand-tune the top-level
  `authors`, `domains`, `skills`, and `locators`.

## Current registration

- **CID**: `baeareici36tevg5vcy3gykao3o6lovvc7msaltn2yn7g2525vme64s2x5e`
- **Directory node**: `127.0.0.1:18888` (the `agntcy-dir-gke` MCP server
  is configured against this address; adjust
  `DIRECTORY_CLIENT_SERVER_ADDRESS` for a different node)
- **Endpoint advertised**: `https://nurse-handover-a2a-689632009240.us-central1.run.app`

The CID is deterministic — re-pushing an unchanged record returns the
same CID; changing any field produces a new CID.

## Enrichment choices

Two decisions were manual (the a2a → oasf translator emits an
under-specified record on purpose):

**Domains** (OASF 1.0.0 healthcare sub-taxonomy):
- `healthcare/health_information_systems` (id 905) — ISBAR handover and
  maternal follow-up documents are clinical-documentation output
- `healthcare/patient_management_systems` (id 904) — supports the
  nursing shift-handover and patient care-continuity workflow

**Skills** (OASF 1.0.0):
- `natural_language_processing/natural_language_generation/summarization`
  (id 10202) — the ISBAR summary is the core capability
- `natural_language_processing/information_retrieval_synthesis/knowledge_synthesis`
  (id 10303) — combining FHIR chart evidence into structured documents
- `natural_language_processing/information_retrieval_synthesis/fact_extraction`
  (id 10301) — pulling classification factors and observations from the
  chart
- `tool_interaction/tool_use_planning` (id 1403) — picking between
  fhir_create/patch/update and the ADK function tools
- `tool_interaction/workflow_automation` (id 1402) — multi-step maternal
  document workflow (classify → letter → memo)

## Re-registering after a change

Use the `agntcy-dir-gke` MCP server's tools from an assistant session:

1. **Validate** — call `agntcy_oasf_validate_record` with the contents of
   `record.json` inline as the `record_json` argument. Expect two
   non-blocking warnings (deprecated `modules[0].data.card_data` — see
   caveat below — and the recommended-but-numeric `modules[0].id`).
2. **Push** — call `agntcy_dir_push_record` with the same payload. The
   response includes the new `cid`; if the record content is unchanged
   the CID is identical.
3. **Verify** — call `agntcy_dir_pull_record` with the returned CID and
   diff against `record.json`, or `agntcy_dir_search_local` with
   `names: ["nurse_handover_assistant"]` to confirm it's discoverable.

## Rebuilding `record.json` from the deployed agent card

Handy when the agent gains a new tool or the `LlmAgent.description`
changes. Run from the recipe root; requires `.venv` synced:

```bash
uv run python - <<'PY'
"""Rebuild deployment/agntcy/record.json from ADK's AgentCardBuilder."""
import asyncio
import json
import os

for k in ("FHIR_MCP_URL", "FHIR_MCP_COMMAND", "FHIR_MCP_TOKEN"):
    os.environ.pop(k, None)
os.environ["A2A_HOST"] = "nurse-handover-a2a-689632009240.us-central1.run.app"
os.environ["A2A_PORT"] = "443"
os.environ["A2A_PROTOCOL"] = "https"

from google.adk.a2a.utils.agent_card_builder import AgentCardBuilder
from nurse_handover.agent import root_agent

builder = AgentCardBuilder(agent=root_agent, rpc_url="https://nurse-handover-a2a-689632009240.us-central1.run.app/")
card = asyncio.run(builder.build()).model_dump(mode="json", by_alias=True, exclude_none=True)
if card.get("url", "").endswith(":443"):
    card["url"] = card["url"][:-len(":443")]

with open("deployment/agntcy/agent_card.json", "w") as fh:
    json.dump(card, fh, indent=2)
print("wrote deployment/agntcy/agent_card.json -- feed this to agntcy_oasf_import_record next")
PY
```

Then feed the resulting `agent_card.json` into the `agntcy_oasf_import_record`
MCP tool with `source_format: "a2a"`, layer the enrichment back on (domains,
skills, authors, locators, and re-add the module `data.card_data` from the
base64 artifact — the validator currently *requires* it while also warning
that it's deprecated), and overwrite `record.json`.

## Caveats

- **`card_data` is required-and-deprecated.** OASF 1.0.0's validator errors
  out if `modules[0].data.card_data` is missing but warns that it's
  deprecated in favour of `modules[0].artifact` when present. We ship both.
- **The Directory endpoint is local.** `agntcy_dir_push_record` writes to
  `127.0.0.1:18888` — the tool description says the server address comes
  from `DIRECTORY_CLIENT_SERVER_ADDRESS`; point it at your production
  Directory node before re-pushing.
- **No name-ownership proof yet.** `agntcy_dir_verify_name` expects a
  domain-scoped record name plus a `/.well-known/jwks.json` published on
  that domain to prove ownership. Our record uses the bare name
  `nurse_handover_assistant`, which is fine for local development but
  should become `example.com/nurse_handover_assistant` before publishing
  to a shared Directory.
- **The URL locator points at Cloud Run.** Any peer that resolves this
  record will attempt to invoke the A2A endpoint, which requires
  `roles/run.invoker` on the service. Callers without that grant will
  hit `403 Forbidden` from Cloud Run's edge before the agent ever runs.
