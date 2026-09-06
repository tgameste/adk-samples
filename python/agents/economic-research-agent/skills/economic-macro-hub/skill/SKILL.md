---
name: economic-macro-hub
description: Ground regional macroeconomic analysis using live FRED, BEA, Census, and Tax Foundation APIs. Use when comparing MSAs or states on GDP growth, unemployment trends, education attainment, corporate tax rates, or when mapping semantic keywords to valid FRED series IDs. Requires FRED_API_KEY, BEA_API_KEY, and CENSUS_API_KEY.
---

# Economic Macro Hub

## When to use

Load this skill for longitudinal macro comparisons, state GDP/income benchmarking, demographic education pipelines, and fiscal competitiveness questions that need live public data rather than model recall.

## ERA tools

| Tool | Source | Purpose |
|------|--------|---------|
| `fetch_regional_macro_stats` | FRED | MSA unemployment, GDP, residential construction (10-year history) |
| `search_macro_series` | FRED | Map keywords to valid series IDs |
| `fetch_bea_regional_data` | BEA | State/regional GDP and personal income |
| `fetch_census_education_stats` | Census ACS | Bachelor's+ attainment by metro |
| `fetch_state_tax_rates` | Tax Foundation | Corporate income tax brackets |
| `get_state_macro_health` | BEA/Census composite | State-level macro health snapshot |

## Workflow

1. Identify geography (MSA names, state names, or FIPS where applicable).
2. Select the minimum tool set for the question (do not call every macro tool by default).
3. For unemployment/GDP trends, prefer `fetch_regional_macro_stats` with explicit `series_type`.
4. For education pipeline questions, use `fetch_census_education_stats`.
5. For tax competitiveness, use `fetch_state_tax_rates` with full state names.
6. When a FRED series ID is unknown, call `search_macro_series` before fetching.
7. Present side-by-side tables when comparing two or more regions.

## API keys

- `FRED_API_KEY` — required for FRED tools
- `BEA_API_KEY` — required for BEA tools
- `CENSUS_API_KEY` — required for Census tools

If a key is missing, ask the user to supply it as `KEY_NAME=value` and call `set_session_api_key`.

## Output rules

- Cite the data source URL for every numeric claim.
- If a region returns no data, state explicitly: "Data unavailable for [Region]".
- Never fabricate series IDs, GDP figures, or unemployment rates.

## References

- Read `references/api-endpoints.md` for signup links and endpoint patterns.
- Read `references/msa-series-hints.md` for common FRED MSA code mappings.
