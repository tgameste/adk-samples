---
name: rxnorm-term-resolver
description: Resolve medication and drug-product phrases to authoritative RxTerms/RxNorm concepts through the registered GCP endpoint proxy. Use when an agent needs to normalize medication text, identify an RxCUI, distinguish generic versus branded drug products, validate a medication concept before FHIR grounding, or enrich extracted medication evidence with RxNorm terminology. Prefer this skill for medication terminology resolution; do not use it to diagnose, recommend treatment, or infer a drug that is not supported by the source text.
---

# RxNorm Term Resolver

Resolve medication phrases to RxTerms concepts using the registered GCP endpoint:

`urn:endpoint:projects-689632009240:projects:689632009240:locations:global:agentregistry:services:endpoint-rx-norm-8124-e2db87842fbc`

The endpoint proxies the NLM RxTerms all-concepts resource and returns RxTerms concepts containing `fullName`, `termType`, and `rxcui`.

## Workflow

1. Extract the medication phrase exactly as supplied by the caller. Preserve dose, strength, route, dosage form, brand name, and frequency when present.
2. Invoke the registered endpoint to retrieve the RxTerms concept catalog.
3. Match the source medication phrase against returned `fullName` values. Normalize case and whitespace for comparison, but preserve the source phrase separately.
4. Prefer the most specific concept supported by the source text. Do not select a strength, dose form, route, or brand that the source did not state.
5. Return the RxCUI only when the selected concept is adequately supported by the source phrase.
6. If multiple concepts remain plausible, return `AMBIGUOUS` with the leading candidates instead of choosing arbitrarily.
7. If no defensible concept is found, return `UNRESOLVED`.

## Matching priorities

Rank candidate agreement in this order:

1. Ingredient or drug name
2. Strength
3. Dose form
4. Route
5. Brand name
6. Pack information

Treat omitted information as unknown, not as a mismatch. Treat contradictory information as a mismatch.

Examples:

- `labetalol` may match multiple products. Do not promote a specific strength or dose form without additional source evidence.
- `labetalol 200 mg oral tablet` may resolve to a specific clinical-drug concept when the returned catalog contains an exact or semantically equivalent RxTerms product.
- A source that says only `aspirin` is insufficient to select an `81 MG Oral Tablet` product unless the source also states the strength/form.

## Term types

RxTerms product concepts commonly use:

- `SCD` - Semantic Clinical Drug, an unbranded clinical drug product.
- `SBD` - Semantic Branded Drug, a branded clinical drug product.
- `GPCK` - Generic Pack.
- `BPCK` - Branded Pack.

Prefer `SCD` for a generic medication phrase when strength and dose form are supplied and no brand is stated. Prefer `SBD` only when the source explicitly supports the brand. Use pack concepts only when pack information is explicitly present.

## Grounding rules

- Treat RxCUI as authoritative only when returned by the endpoint.
- Never invent, recall, or synthesize an RxCUI from model knowledge.
- Never change an RxCUI returned by the endpoint.
- Preserve the returned RxTerms `fullName` and `termType` with the RxCUI.
- Use the canonical RxNorm coding system URI `http://www.nlm.nih.gov/research/umls/rxnorm` when producing FHIR-compatible terminology grounding.
- Keep source grounding, terminology grounding, and FHIR-resource grounding independent.
- A verified RxNorm concept does not prove that the patient's FHIR record contains the medication.

## Resolution statuses

Use exactly one:

- `VERIFIED` - one returned RxTerms concept is adequately supported by the source medication phrase.
- `AMBIGUOUS` - multiple returned concepts remain plausible and the source lacks enough detail to select one.
- `UNRESOLVED` - no defensible matching concept was found or the endpoint could not provide usable data.

Do not use a numerical confidence score unless the calling application provides a calibrated scoring method.

## Output contract

Return terminology grounding in this shape:

```json
{
  "sourceText": "labetalol 200 mg oral tablet",
  "terminologyGrounding": {
    "status": "VERIFIED | AMBIGUOUS | UNRESOLVED",
    "preferredSystem": "RxNorm",
    "system": "http://www.nlm.nih.gov/research/umls/rxnorm",
    "code": null,
    "display": null,
    "termType": null,
    "source": "NLM RxTerms via GCP endpoint"
  },
  "candidates": []
}
```

For `VERIFIED`, populate `code` with the returned RxCUI, `display` with returned `fullName`, and `termType` with returned `termType`.

For `AMBIGUOUS`, leave the top-level `code` null and return a short candidate list containing only endpoint-returned concepts.

For `UNRESOLVED`, leave `code`, `display`, and `termType` null.

## Interaction with clinical agents

When used by a clinical evidence workflow:

1. Accept medication evidence from the extraction agent without rewriting its source grounding.
2. Resolve only the medication terminology.
3. Return the terminology result to the orchestrator.
4. Let a separate FHIR grounding agent determine whether a matching `MedicationRequest`, `MedicationStatement`, or other patient-specific resource exists.

Do not create, update, or delete FHIR resources.
Do not diagnose, assign risk, or recommend medication therapy.

## Endpoint limitation

The registered endpoint exposes RxTerms `allconcepts`, which is a catalog operation rather than a targeted name-search operation. It is useful for candidate matching but can be inefficient and ambiguous for broad ingredient-only phrases. If a future endpoint becomes available for targeted RxNorm operations such as name-to-RxCUI search, approximate matching, or RxCUI detail lookup, prefer that endpoint for resolution while retaining this output contract.

For API semantics and term-type details, read `references/rxnorm-reference.md` when needed.
