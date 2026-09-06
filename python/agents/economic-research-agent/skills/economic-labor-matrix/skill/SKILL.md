---
name: economic-labor-matrix
description: Analyze labor markets with live BLS wage, unionization, talent pipeline, AI workforce exposure, and labor-shift forecasting tools. Use for site-selection labor cost modeling, union density risk, CS graduate pipeline ROI, or AI displacement outlook by occupation and metro. Requires BLS_API_KEY for BLS-backed tools.
---

# Economic Labor Matrix

## When to use

Load this skill for wage benchmarking, labor force participation, union density, university talent pipelines, O*NET-based AI exposure analysis, and multi-year labor disruption forecasts.

## ERA tools

| Tool | Source | Purpose |
|------|--------|---------|
| `labor_force_stats_skill` | BLS | Unemployment and labor force by city |
| `median_hourly_wages_skill` | BLS | Median hourly wages across occupations |
| `state_union_employment_skill` | BLS | State union membership rates |
| `state_tax_rate_skill` | BLS/state fiscal | State corporate tax (legacy BLS path) |
| `get_talent_pipeline_roi` | IPEDS/Census | CS/engineering graduate pipeline ROI |
| `analyze_workforce_exposure` | O*NET | AI automation vs augmentation by occupation |
| `model_labor_shifts` | Composite | 3-year displacement outlook by metro |
| `analyze_labor_force_quality` | BLS API | Labor quality index for scorecards |

## Workflow

1. Clarify geography (city list vs state list) and occupation/NAICS context if relevant.
2. For wage comparisons, call `median_hourly_wages_skill` and `labor_force_stats_skill`.
3. For Rust Belt / union risk, add `state_union_employment_skill`.
4. For tech hub selection, add `get_talent_pipeline_roi` with degree filters.
5. For AI transition planning, call `analyze_workforce_exposure` with explicit occupations.
6. For disruption forecasting, call `model_labor_shifts` across candidate metros.
7. Synthesize labor cost, resilience, and pipeline depth in a comparison table.

## API keys

- `BLS_API_KEY` — required for BLS tools

## Output rules

- Separate city-level vs state-level metrics; do not conflate scopes.
- Report the observation period returned by each API.
- Flag when union or wage data is unavailable for a region.

## References

- Read `references/occupation-examples.md` for common occupation strings.
