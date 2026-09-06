# Safety and interpretation rules

## openFDA boundary

openFDA states that its data should not be relied on to make decisions regarding medical care and that results should be treated as unvalidated public data. Preserve this limitation whenever the evidence could be mistaken for clinical advice.

## FAERS / adverse events

Apply all of the following:

1. A report is not proof that a drug caused an event.
2. Multiple drugs and multiple reactions may exist in the same report.
3. Reporting is voluntary/heterogeneous and subject to duplication, under-reporting, stimulated reporting, missing data, and confounding.
4. Report counts do not provide a denominator.
5. Never convert counts into incidence, prevalence, probability, relative risk, or comparative safety without a valid denominator and appropriate epidemiologic design.
6. Never rank drugs as safer or more dangerous solely by FAERS counts.
7. Use `POST_MARKET_REPORTING_SIGNAL` language such as "reported in FAERS" or "reporting signal", not "caused" or "risk is X%".
8. When possible, distinguish suspect drugs from concomitant/interacting drugs using drug characterization.

## FDA label

Treat Structured Product Label content as regulatory labeling evidence. Do not assume:

- every returned label is the exact product the patient received;
- absence of a warning means absence of risk;
- old and current labels are interchangeable;
- a label statement alone resolves patient-specific appropriateness.

Match RxCUI/NDC/application/product identity and inspect relevant effective/version dates when available.

## Pregnancy evidence

Pregnancy labeling has changed over time and may be expressed in different section structures. Retrieve relevant pregnancy, lactation, reproductive, warning, contraindication, and pharmacology content when present. Do not invent a pregnancy category or infer safety from missing text.

For maternal-health use, return FDA labeling as one evidence source to a clinical specialty agent; do not make a final maternal risk classification solely from this skill.

## NDC/product matching

NDC data identifies marketed products and packages but does not by itself establish clinical equivalence. Preserve ingredient, strength, dosage form, route, labeler/manufacturer, and package identity where available.

## Recall matching

A recall applies to identified products/lots/distribution described by the enforcement record. Do not broaden an enforcement record from one manufacturer/package to all products containing the same ingredient.

If the exact NDC/lot cannot be matched, state `POTENTIAL_MATCH_REQUIRES_PRODUCT_VERIFICATION` rather than `RECALLED`.

## Missing records

A no-result response means only that the query did not find a matching record under the queried identifiers and current dataset. Do not interpret it as evidence of no adverse events, no warnings, no approval, or no recall.
