---
name: economic-site-selection
description: Produce 360-degree metro comparison reports for corporate HQ, facility, and data-center site selection by orchestrating macro, labor, housing, utility, and sentiment tools into a unified Metro Matrix. Use when the user asks to compare cities for relocation, HQ siting, or NAICS-specific expansion.
---

# Economic Site Selection

## When to use

Load this skill for comprehensive metro-to-metro comparisons, HQ relocation briefs, company facility relocation reports, and cross-industry site-selection matrices that require multiple ERA data domains in one deliverable.

## ERA tools

| Tool | Purpose |
|------|---------|
| `generate_metro_matrix_report` | 360° MSA comparison (macro + labor + sentiment) |
| `generate_hq_relocation_summary` | HQ-specific relocation synthesis |
| `generate_company_relocation_report` | Broad industrial/facility relocation report |
| `fetch_anthropic_economic_index_data` | Anthropic Economic Index labor/task metrics |

## Workflow

1. Confirm candidate metros (2–5 cities) and industry context (NAICS if known).
2. Start with `generate_metro_matrix_report` for a baseline 360° comparison.
3. For HQ-specific questions, add `generate_hq_relocation_summary`.
4. For manufacturing/logistics expansion, add `generate_company_relocation_report`.
5. Layer domain skills as needed:
   - Macro Hub → GDP/unemployment/education
   - Labor Matrix → wages, pipeline, AI exposure
   - Housing & Infrastructure → FMR, electricity, climate
   - Policy & Volatility → FEC/regulatory risk
   - Quantitative Synthesis → scorecard or underwriting
6. Deliver a McKinsey-style executive brief with recommendation and cited sources.

## Deliverable format

```markdown
## Executive Summary
[Recommendation with primary driver]

## Comparative Matrix
| Criterion | City A | City B | ... |
|-----------|--------|--------|-----|

## Deep Dives
### Labor & Talent
### Fiscal & Utilities
### Housing & COLA
### Political & Regulatory Risk

## Recommendation
[Clear siting recommendation with caveats]

## Sources
- [URL citations for every data point]
```

## Output rules

- Every factual claim must be backed by a tool execution in the session.
- Use tables for side-by-side comparisons.
- Proactively suggest complementary analyses the user has not yet requested.

## References

- Read `references/naics-prompts.md` for industry-specific follow-up questions.
