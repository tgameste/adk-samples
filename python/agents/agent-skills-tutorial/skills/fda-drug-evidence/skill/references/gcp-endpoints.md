# GCP Agent Registry endpoint mapping

Use registered GCP Agent Registry endpoints as the execution targets when available. Treat the public openFDA URL as source provenance and fallback documentation, not the preferred runtime target.

## Current mapping

| Skill operation | GCP endpoint URN | Upstream dataset | Status |
|---|---|---|---|
| `get_label` | `urn:endpoint:projects-689632009240:projects:689632009240:locations:global:agentregistry:services:endpoint-fda-drug-lable-8c53-c9cd17f071be` | `https://api.fda.gov/drug/label.json` | registered |
| `get_pregnancy_label_evidence` | `urn:endpoint:projects-689632009240:projects:689632009240:locations:global:agentregistry:services:endpoint-fda-drug-lable-8c53-c9cd17f071be` | `https://api.fda.gov/drug/label.json` | registered; same source with maternal field projection |
| `get_adverse_event_signals` | not yet mapped | `https://api.fda.gov/drug/event.json` | public-source fallback only |
| `get_product` | not yet mapped | `https://api.fda.gov/drug/ndc.json` | public-source fallback only |
| `get_recalls` | not yet mapped | `https://api.fda.gov/drug/enforcement.json` | public-source fallback only |
| `get_regulatory_status` | not yet mapped | `https://api.fda.gov/drug/drugsfda.json` | public-source fallback only |

The spelling `lable` in the registered endpoint name is intentional because it is part of the supplied registry URN. Do not silently correct it when resolving the endpoint.

## Routing contract

1. Select the skill operation.
2. Resolve its execution target from this mapping before constructing a public URL.
3. If a registered GCP endpoint exists, invoke that endpoint and pass the openFDA query parameters required by the operation.
4. Preserve both `execution_target` and `source_dataset` in provenance.
5. If no registered GCP endpoint exists, use the public openFDA endpoint only when the runtime permits direct public HTTP access; otherwise return `ENDPOINT_NOT_REGISTERED` with the required upstream dataset.
6. Do not substitute another registered endpoint merely because it serves FDA data; endpoint-to-dataset mapping is explicit.

## Provenance fields

For normalized evidence, include:

```json
{
  "execution_target": {
    "kind": "gcp_agent_registry_endpoint",
    "urn": "urn:endpoint:projects-689632009240:projects:689632009240:locations:global:agentregistry:services:endpoint-fda-drug-lable-8c53-c9cd17f071be"
  },
  "source_dataset": "https://api.fda.gov/drug/label.json"
}
```

The registry endpoint identifies how the request was executed. The openFDA URL identifies the authoritative public dataset behind the result. Preserve both.
