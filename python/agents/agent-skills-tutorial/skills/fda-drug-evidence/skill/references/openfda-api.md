# openFDA Drug API reference

Verified against openFDA documentation and the FDA/openfda repository on 2026-08-30.

## Architecture-aware source contract

The FDA/openfda repository powers `api.fda.gov` and contains separate JSON schemas and Elasticsearch mappings. Use `*_schema.json` files to understand API result structure. Do not infer evidence semantics from Elasticsearch mappings. See `source-schema-index.md`.

## Base endpoints

- Label: `https://api.fda.gov/drug/label.json`
- Adverse events / FAERS: `https://api.fda.gov/drug/event.json`
- NDC Directory: `https://api.fda.gov/drug/ndc.json`
- Drug enforcement / recalls: `https://api.fda.gov/drug/enforcement.json`
- Drugs@FDA: `https://api.fda.gov/drug/drugsfda.json`

openFDA query syntax uses `search=field:term`; exact phrases can be quoted. A single request can return up to 1000 records. Prefer an API key for sustained use and implement retry/backoff outside this skill if the execution environment supports it.

## Endpoint-specific identifier paths

Do not reuse one identifier path across every endpoint.

| Identifier | Label | FAERS event | NDC | Enforcement | Drugs@FDA |
|---|---|---|---|---|---|
| RxCUI | `openfda.rxcui` | `patient.drug.openfda.rxcui` | `openfda.rxcui` | `openfda.rxcui` | `openfda.rxcui` |
| Product NDC | `openfda.product_ndc` | `patient.drug.openfda.product_ndc` | `product_ndc` | `openfda.product_ndc` | `openfda.product_ndc` |
| Application | `openfda.application_number` | `patient.drug.openfda.application_number` | `application_number` | `openfda.application_number` | `application_number` |
| Generic | `openfda.generic_name` | `patient.drug.openfda.generic_name` | `generic_name` | `openfda.generic_name` | `openfda.generic_name` |
| Brand | `openfda.brand_name` | `patient.drug.openfda.brand_name` | `brand_name` | `openfda.brand_name` | `openfda.brand_name` |

Use `scripts/build_openfda_query.py` to prevent path drift.

## Harmonized identity

The `openfda` annotation can expose RxCUI, generic/brand/substance names, NDCs, application numbers, route, dosage form, manufacturer and pharmacologic classes. Harmonization is not guaranteed. Missing harmonized fields mean unknown/unmapped, not negative evidence.

## Query examples

### Label by RxCUI

`GET /drug/label.json?search=openfda.rxcui:"<RXCUI>"&limit=5`

### FAERS reaction counts for an RxCUI

`GET /drug/event.json?search=patient.drug.openfda.rxcui:"<RXCUI>"&count=patient.reaction.reactionmeddrapt.exact&limit=100`

Count output is report-frequency context, not a rate or causal estimate.

### NDC product by RxCUI

`GET /drug/ndc.json?search=openfda.rxcui:"<RXCUI>"&limit=20`

### Drugs@FDA by application number

`GET /drug/drugsfda.json?search=application_number:"<APPLICATION_NUMBER>"&limit=5`

## Clinical label projection

Consult `evidence-field-map.json` instead of loading every SPL field. For maternal-health questions prioritize the maternal projection plus boxed warning, contraindications, warnings, interactions, and dosage sections. Do not infer safety from an absent section.

## FAERS interpretation

FAERS results contain report-level metadata, one or more drugs, one or more reactions, seriousness attributes, and variable patient information. Inspect `drugcharacterization`; do not assume every listed drug was the suspect drug.

## Normalization

Use `scripts/normalize_openfda.py` when a downstream agent expects stable machine-readable evidence. Validate the shape against `schemas/evidence-envelope.schema.json` when JSON Schema validation is available.

## Primary sources

- `https://open.fda.gov/apis/`
- `https://github.com/FDA/openfda`
- `https://github.com/FDA/openfda/tree/master/schemas`
