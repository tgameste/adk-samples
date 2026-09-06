---
name: economic-quantitative-synthesis
description: Run econometric regressions, real-estate deal underwriting, weighted location scorecards, employee relocation COLA estimates, and regional trade flow analysis. Use for formal statistical tests, DSCR/NOI modeling, multi-criteria site ranking, and cross-border supply chain benchmarking.
---

# Economic Quantitative Synthesis

## When to use

Load this skill when the user needs statistical rigor (OLS, correlation, stationarity), acquisition underwriting, weighted state scorecards, employee relocation net-income modeling, or USITC trade flow analysis beyond descriptive macro tables.

## ERA tools

| Tool | Purpose |
|------|---------|
| `run_econometric_regression` | OLS, Pearson/Spearman correlation, ADF stationarity on live vectors |
| `underwrite_deal_leverage` | NOI, DSCR, debt yield from HUD/MLS inputs |
| `generate_location_scorecard` | Weighted multi-criteria state ranking |
| `estimate_employee_relocation` | State tax + HUD rent COLA for relocating employees |
| `fetch_regional_trade_data` | Regional import/export trade flows (USITC) |

## Workflow

1. Confirm whether the question needs inference (regression) or decision support (scorecard/underwriting).
2. For statistical tests, assemble aligned time series then call `run_econometric_regression`.
3. For acquisitions, gather purchase price, rent, and leverage assumptions; call `underwrite_deal_leverage`.
4. For site selection across states, define weights and call `generate_location_scorecard`.
5. For talent relocation, provide origin/destination counties and call `estimate_employee_relocation`.
6. For semiconductor/logistics hubs, add `fetch_regional_trade_data`.
7. Present quantitative outputs with assumptions explicitly stated.

## Output rules

- Show regression diagnostics (R², p-values) when returned by the tool.
- Normalize scorecard weights to sum to 1.0 and disclose the weight vector used.
- Underwriting tables must include DSCR and debt yield columns.

## References

- Read `references/scorecard-weights.md` for default scorecard criteria.
