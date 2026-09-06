---
name: economic-housing-infrastructure
description: Evaluate housing affordability, utility costs, and climate resilience for site selection using HUD FMR/income limits, EIA electricity rates, MLS property analysis, and climate risk indices. Use for workforce COLA, cap-rate modeling, ZIP-to-FIPS resolution, and industrial energy benchmarking. Requires HUD_API_KEY and EIA_API_KEY.
---

# Economic Housing & Infrastructure

## When to use

Load this skill for Fair Market Rent analysis, AMI workforce burden, USPS crosswalk lookups, CHAS cost-burden metrics, industrial electricity rates, real estate ROI, MLS cap-rate estimation, and climate risk screening.

## ERA tools

| Tool | Source | Purpose |
|------|--------|---------|
| `fetch_hud_fmr_data` | HUD | Fair Market Rents by county FIPS or city name |
| `fetch_hud_income_limits` | HUD | Area Median Income limits |
| `analyze_housing_affordability` | HUD | FMR vs AMI burden analysis |
| `fetch_hud_usps_crosswalk` | HUD/USPS | ZIP to county FIPS lookup |
| `fetch_hud_chas_data` | HUD CHAS | Cost-burdened household percentages |
| `fetch_state_electricity_rates` | EIA | Industrial/commercial electricity ($/kWh) |
| `get_real_estate_roi` | Composite | Real estate acquisition ROI modeling |
| `fetch_mls_property_listings` | MLS | Active listings + cap-rate estimation |
| `get_climate_risk_index` | Climate data | Regional climate resilience screening |

## Workflow

1. Resolve geography: use `fetch_hud_usps_crosswalk` when only a ZIP is known.
2. Fetch FMR and income limits for each county FIPS (`fetch_hud_fmr_data`, `fetch_hud_income_limits`).
3. For workforce retention questions, run `analyze_housing_affordability`.
4. For supply burden, add `fetch_hud_chas_data`.
5. For data center / manufacturing siting, call `fetch_state_electricity_rates` with `sector=industrial`.
6. For investment sourcing, call `fetch_mls_property_listings` and correlate with HUD rents.
7. Present housing burden and utility costs in a unified comparison table.

## API keys

- `HUD_API_KEY` — required for HUD tools
- `EIA_API_KEY` — required for EIA electricity tools

## Output rules

- Always show county FIPS used after resolution.
- Separate rent burden from utility OPEX in the narrative.
- Cap rates must cite both listing price and HUD rent inputs.

## References

- Read `references/city-fips-map.md` for common city-to-FIPS shortcuts.
