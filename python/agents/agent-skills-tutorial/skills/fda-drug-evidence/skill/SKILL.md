---
name: fda-drug-evidence
description: Retrieve, normalize, and interpret public FDA drug evidence from openFDA for medication labeling, pregnancy/lactation labeling, FAERS adverse-event reports, NDC/product identity, recall enforcement, and Drugs@FDA regulatory records. Use when an agent needs FDA regulatory evidence for a normalized medication, when raw openFDA JSON must be converted into a typed evidence envelope, or when an orchestrator needs machine-consumable evidence with provenance. Prefer RxNorm/RxCUI or NDC identity. Never treat FAERS reports or counts as causation, incidence, prevalence, comparative safety, or patient-specific risk, and never use openFDA alone to make medical-care decisions.
---

# FDA Drug Evidence

Use openFDA as a typed regulatory-evidence provider. Keep medication identity resolution, FDA source retrieval, evidence normalization, and patient-specific clinical reasoning separate.

## Required workflow

1. Resolve medication identity before broad FDA search whenever possible. Prefer RxCUI, then NDC, application number, exact generic name, exact brand name.
2. Select exactly the FDA operation needed; do not query every endpoint by default.
3. Resolve the runtime target from `references/endpoint-routing.json`. Prefer a registered GCP Agent Registry endpoint when mapped, while preserving the upstream openFDA dataset as source provenance.
4. Use endpoint-specific search paths from `references/openfda-api.md`; do not assume `openfda.rxcui` is at the same path in FAERS as in label/NDC records.
5. Treat canonical FDA `*_schema.json` files as the source-data contracts. Read `references/source-schema-index.md` when field structure is uncertain.
6. Project only task-relevant fields using `references/evidence-field-map.json`.
7. Normalize raw results with `scripts/normalize_openfda.py` when evidence will be handed to another agent or machine workflow.
8. Preserve query, GCP execution endpoint URN when used, upstream source dataset, dataset update date, record dates, and medication identifiers in provenance.
9. Apply `references/safety-and-interpretation.md` before interpreting results.
10. Return no-result queries as `unknown/not found under this query`, never as proof of absence.

## Operations

### `get_label`
Route through `urn:endpoint:projects-689632009240:projects:689632009240:locations:global:agentregistry:services:endpoint-fda-drug-lable-8c53-c9cd17f071be`. The upstream source dataset is `/drug/label.json`. Return identity and only relevant SPL sections. Match `set_id`, label version, `effective_time`, RxCUI/NDC/application/product identity when available. Prefer current/relevant product labeling; do not silently merge contradictory labels.

### `get_pregnancy_label_evidence`
Route through `urn:endpoint:projects-689632009240:projects:689632009240:locations:global:agentregistry:services:endpoint-fda-drug-lable-8c53-c9cd17f071be`. The upstream source dataset is `/drug/label.json`; apply the maternal field projection rather than treating this as a separate FDA dataset. Project pregnancy, pregnancy-or-breast-feeding, labor/delivery, nursing/lactation, fertility/reproductive, specific-population, contraindication, warning, interaction, and dosage sections that are present. Do not invent pregnancy categories or infer safety from missing text.

### `get_adverse_event_signals`
Use `/drug/event.json`. Prefer count queries for exploratory signal questions and case retrieval only for case-level questions. Distinguish suspect/concomitant roles with `drugcharacterization`. Set `evidence_class=POST_MARKET_REPORTING_SIGNAL`, `causality_established=false`, and `incidence_estimate=false` for normalized output.

### `get_product`
Use `/drug/ndc.json` for product NDC, ingredient, strength when present, dosage form, route, labeler, packaging, marketing category, application number, and harmonized identifiers. Use this endpoint as a product-resolution bridge, not a clinical-equivalence assertion.

### `get_recalls`
Use `/drug/enforcement.json`. Return recall number, classification, status, reason, firm, product description, distribution, code/lot information, and dates. Require product-specific matching before claiming the patient's exact product is recalled. Otherwise state `POTENTIAL_MATCH_REQUIRES_PRODUCT_VERIFICATION`.

### `get_regulatory_status`
Use `/drug/drugsfda.json`. Return application number, sponsor, products, relevant submissions, and harmonized identifiers. Absence from this endpoint is not a blanket conclusion about legality, approval of every formulation, or clinical appropriateness.

## Runtime routing

Read `references/gcp-endpoints.md` and `references/endpoint-routing.json` before execution. For `get_label` and `get_pregnancy_label_evidence`, use the registered GCP endpoint URN as the execution target. Do not rewrite the supplied `lable` spelling in that URN. If an operation has no registered endpoint mapping, return `ENDPOINT_NOT_REGISTERED` when direct public HTTP is unavailable.

## Query construction

Use `scripts/build_openfda_query.py` for deterministic URLs. Prefer `--identifier-type` and `--identifier-value` instead of manually composing field paths.

Example:

```bash
python scripts/build_openfda_query.py event --identifier-type rxcui --identifier-value 617314 --count patient.reaction.reactionmeddrapt.exact --limit 100
```

Fallback one identifier level at a time and record each fallback. Never silently broaden from an exact product to every product sharing an ingredient.

## Typed evidence contract

For machine workflows, conform to `references/schemas/evidence-envelope.schema.json`. Use evidence classes:

- `FDA_LABELING`
- `POST_MARKET_REPORTING_SIGNAL`
- `FDA_PRODUCT_IDENTITY`
- `FDA_RECALL_ENFORCEMENT`
- `FDA_REGULATORY_RECORD`

A normalized response must contain operation, evidence class, medication identity, findings, limitations, provenance, and safety semantics when relevant.

## Clinical-agent boundary

Provide regulatory/public-data evidence; do not make the final patient-specific risk classification solely from this skill. A clinical specialty agent must combine FDA evidence with the patient record, FHIR context, current clinical guidelines, gestational age where relevant, comorbidities, and clinician review.

## References and scripts

- Read `references/gcp-endpoints.md` and `references/endpoint-routing.json` for runtime GCP endpoint resolution.
- Read `references/openfda-api.md` for upstream datasets and endpoint-specific query fields.
- Read `references/source-schema-index.md` for canonical FDA repository schema locations.
- Read `references/evidence-field-map.json` to project high-value fields from raw records.
- Read `references/safety-and-interpretation.md` before interpreting FAERS, missing records, pregnancy labeling, or recalls.
- Use `references/schemas/evidence-envelope.schema.json` as the stable downstream contract.
- Use `scripts/build_openfda_query.py` to build URLs.
- Use `scripts/normalize_openfda.py` to convert raw openFDA payloads into evidence envelopes.
