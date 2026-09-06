# RxNorm / RxTerms Reference

## Registered GCP endpoint

URN:
`urn:endpoint:projects-689632009240:projects:689632009240:locations:global:agentregistry:services:endpoint-rx-norm-8124-e2db87842fbc`

Upstream proxy target:
`https://rxnav.nlm.nih.gov/REST/RxTerms/allconcepts.json`

Expected response outline:

```json
{
  "minConceptGroup": {
    "minConcept": [
      {
        "fullName": "...",
        "termType": "SCD",
        "rxcui": "..."
      }
    ]
  }
}
```

The NLM RxTerms `allconcepts` operation returns all RxTerms concepts. Each minimal concept includes:

- `fullName`: RxTerms FULL_NAME
- `termType`: RxTerms TTY
- `rxcui`: RxNorm concept identifier

NLM documents that this endpoint does not itself exclude all suppressed concepts; richer RxTerms detail operations expose suppression information. Therefore, do not treat the all-concepts feed as a complete medication-safety or active-prescribing validation service.

## RxTerms scope

RxTerms is designed around medication product concepts and includes common product term types:

- `SCD` Semantic Clinical Drug
- `SBD` Semantic Branded Drug
- `GPCK` Generic Pack
- `BPCK` Branded Pack

The richer RxTerms concept-detail operation can additionally provide display name, synonym, generic name, strength, dose form, route, generic RxCUI, and suppression information. The current GCP endpoint proxies only `allconcepts`, so those richer properties may not be available through this skill endpoint.

## RxNorm API capabilities relevant to future endpoints

NLM's RxNorm API also provides targeted operations that are better suited to terminology resolution when exposed through GCP:

- find RxCUI by string (`/rxcui?name=...`)
- approximate term matching (`/approximateTerm`)
- get drugs related to a name (`/drugs`)
- get concept properties (`/rxcui/{rxcui}/properties`)
- get all concept properties (`/rxcui/{rxcui}/allProperties`)
- get RxNorm name (`/rxcui/{rxcui}`)
- get related concepts by term type or relationship
- get current/historical status

If one of these endpoints is registered later, prefer targeted resolution rather than downloading/scanning the full RxTerms catalog.

## FHIR coding

For RxNorm coding in FHIR-compatible output use:

```json
{
  "system": "http://www.nlm.nih.gov/research/umls/rxnorm",
  "code": "<RXCUI>",
  "display": "<returned RxTerms/RxNorm name>"
}
```

Do not treat this terminology coding as a FHIR `Reference`. A coding identifies the medication concept; a FHIR resource reference identifies a patient-specific resource such as `MedicationRequest/123`.

## Matching guidance

Exact textual equality is strong evidence but is not required when formatting differs. Normalize case and whitespace. Compare structured meaning rather than punctuation.

Avoid over-specific resolution:

- Source: `labetalol` -> multiple product concepts may be plausible; return `AMBIGUOUS` if more than one remains.
- Source: `labetalol 200 mg` -> do not infer oral tablet unless the source or candidate uniqueness makes the product representation defensible.
- Source: `labetalol 200 mg oral tablet` -> a matching SCD may be `VERIFIED` when returned by the endpoint.
- Source includes a brand -> prefer an SBD only when the brand is explicit.

## Provenance

Recommended source label:
`NLM RxTerms via GCP endpoint`

Keep the original medication phrase in `sourceText`. Do not replace it with the RxTerms display name.

## NLM attribution

For products using NLM data, NLM asks applications to acknowledge that the product uses publicly available data from the U.S. National Library of Medicine and that NLM does not endorse the product.
