# FDA openFDA source schema index

Use the FDA/openfda repository as the canonical structural reference for endpoint output. The repository distinguishes consumer-facing JSON schemas (`*_schema.json`) from Elasticsearch mappings (`*_mapping.json`). Prefer the JSON schemas for parsing API results; consult mappings only when debugging search/index behavior.

Canonical repository: `https://github.com/FDA/openfda`
Canonical schema directory: `https://github.com/FDA/openfda/tree/master/schemas`

| Skill operation | API endpoint | Canonical FDA schema |
|---|---|---|
| `get_label` / `get_pregnancy_label_evidence` | `/drug/label.json` | `schemas/druglabel_schema.json` |
| `get_adverse_event_signals` | `/drug/event.json` | `schemas/drugevent_schema.json` |
| `get_product` | `/drug/ndc.json` | `schemas/ndc_schema.json` |
| `get_recalls` | `/drug/enforcement.json` | `schemas/recall_schema.json` |
| `get_regulatory_status` | `/drug/drugsfda.json` | `schemas/drugsfda_schema.json` |

## Important implementation distinction

- Treat FDA JSON schemas as source-data contracts, not as the skill output contract.
- Normalize each endpoint into `references/schemas/evidence-envelope.schema.json` before handing evidence to another agent when machine consumption is expected.
- Preserve unmapped raw FDA fields only when the caller explicitly needs them.
- Do not copy Elasticsearch mapping semantics into clinical evidence semantics. Search/index configuration is not the same thing as regulatory meaning.
