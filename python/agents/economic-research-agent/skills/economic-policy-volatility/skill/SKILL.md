---
name: economic-policy-volatility
description: Assess political stability, lobbying exposure, and regulatory drift for site-selection risk using FEC campaign finance, Federal Register notices, and lobbying influence search. Use when benchmarking state political volatility, industry-specific regulatory changes, or PAC contribution patterns. Requires FEC_API_KEY.
---

# Economic Policy & Volatility

## When to use

Load this skill when the user asks about political risk, campaign finance stability, lobbying intensity, or live regulatory notices affecting an industry or state.

## ERA tools

| Tool | Source | Purpose |
|------|--------|---------|
| `analyze_political_stability` | FEC | State-level political stability from campaign finance |
| `fetch_regulatory_notices` | Federal Register | Live regulatory notices by keyword/industry |
| `search_lobbying_influence` | LDA/OpenSecrets | Industry lobbying intensity by state |

## Workflow

1. Identify target state (2-letter abbreviation for FEC) and election cycle if relevant.
2. Call `analyze_political_stability` for baseline political risk metrics.
3. For industry-specific regulatory drift, call `fetch_regulatory_notices` with NAICS or keyword filters.
4. For lobbying hub analysis, call `search_lobbying_influence` with industry and state.
5. Summarize volatility drivers separately from macro/labor findings.

## API keys

- `FEC_API_KEY` — required for FEC tools

## Output rules

- Distinguish campaign finance metrics from regulatory text summaries.
- Include notice publication dates for Federal Register results.
- Do not infer policy outcomes beyond what the data supports.

## References

- Read `references/fec-parameters.md` for cycle and state abbreviation guidance.
