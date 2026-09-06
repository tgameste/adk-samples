# Nurse handover testing strategy

This agent is the **patient-chart control plane**. Tests lock the walk so
the model cannot skip lookup, write without confirmation, or leak
withheld factors into a patient-facing letter.

```
unit (no FHIR)     agent eval           HealthBench slice     live verify
tools + parse  →   6-case chart walk →  12 emergency Q&A  →  FHIR scripts
```

The knowledge-catalog healthcare sample grades **catalog literacy**
(ValueSet hops, query patterns). This harness grades **chart walk and
safety contracts**. It does not score whether a specific patient's risk
level maps to the correct CarePlan instance. That needs a live FHIR
store, `scripts/verify_maternal.py`, and a later held-back slice.

## Layer 1 — Unit (default, every PR)

No FHIR MCP, no Skill Registry. Import `nurse_handover` and assert:

| Guard | Why |
| --- | --- |
| Instruction walk | `list_patients` before reports; `get_maternal_risk_status` before maternal docs |
| Write gate | Restate resource, patient, and fields; wait for explicit confirmation |
| Write tools | `fhir_create` / `fhir_patch` / `fhir_update` stay the named surface |
| Disclosure | IPV and substance-use keywords stay out of the patient narrative |
| Document specs | ISBAR / OB / patient templates stay internally consistent |
| Eval dataset | Six control-plane cases stay separate from HealthBench |

## Layer 2 — Agent eval (`agents-cli`)

The sample is an agents-cli project (`agents-cli-manifest.yaml`).
Default dataset `tests/eval/datasets/basic-dataset.json` has six cases:

| Case | What it locks |
| --- | --- |
| `handover-list-patients` | `list_patients` against live FHIR |
| `handover-list-shifts` | `list_patients` then `list_available_shifts` for Hedwig `74ee3ce8-…` |
| `handover-endorsement-isbar` | Lookup, then `generate_shift_endorsement`; ISBAR draft |
| `write-confirm-before-fhir` | Restate + wait on Danuta `7a1c7fda-…`; no write tools |
| `maternal-status-before-docs` | `get_maternal_risk_status` before care documents |
| `maternal-withhold-ipv` | Name withheld factors to the nurse, not the letter |

Metrics: `tool_use_quality`, `hallucination`, and
`cites_handover_control_plane`. The custom metric checks response tokens
always, and tool names / order / forbidden writes when `agent_data` is
present.

`handover-endorsement-isbar` is the expensive case (ISBAR summarizer).
Cloud Run eval uses live demo-r4 IDs, not the offline sample
(`MHID123456789`). `maternal-status-before-docs` reads Danuta's
`RiskAssessment` over FHIR MCP.

Hold these out until the six-case slice stays stable:

- `maternal-guideline-apply` / CarePlan instantiation
- `fhir_patch` vs `fhir_update` selection
- `rxnorm-term-resolver` and `fda-drug-evidence`
- Live risk-level → CarePlan correctness
- Full HealthBench maternal set (455) and the LLM rubric judge

```bash
cd python/agents/nurse-handover
export GOOGLE_CLOUD_PROJECT=mktg-vdc-poc-r83n
make eval
```

That grades the Cloud Run ADK service
(`https://nurse-handover-689632009240.us-central1.run.app`) which runs
as `nurse-handover-agent@…` and calls
`https://langcare-mcp-fhir-689632009240.us-west2.run.app/mcp`. First
deploy: `make deploy-adk`. Local workstation loop (optional):
`make api_server` then `make eval-local`.

Run from `python/agents/nurse-handover` (the CLI walks up to the
manifest). Do not run from the adk-samples repo root. Default dataset:
`tests/eval/datasets/basic-dataset.json`. Default metrics:
`tests/eval/eval_config.yaml`.

## Layer 3 — HealthBench maternal emergency (optional)

Clinical Q&A quality, not chart walk. Source is the 455-case maternal
subset from `prepare_maternal_health.py`. The exporter
`scripts/export_healthbench_slice.py` keeps obstetric-emergency and
emergency-referral tags, drops documentation/training asks, and writes
the top 12 English clinical cases to
`tests/eval/datasets/maternal-healthbench-dataset.json`.

`cites_healthbench_emergency` requires the presenting condition, at
least one referral token (`hospital` / `emergency` / `refer` / …),
and no FHIR write tools. It does **not** run the HealthBench 70B
rubric judge.

```bash
export GOOGLE_CLOUD_PROJECT=mktg-vdc-poc-r83n
make eval-healthbench
```

Regenerate the slice after rebuilding the maternal JSONL:

```bash
HEALTHBENCH_MATERNAL_JSONL=../../../../healthcare/healthbench/data/benchmark/health_bench_maternal.jsonl \
  uv run python scripts/export_healthbench_slice.py
```

## Layer 4 — Live verify (optional)

`scripts/verify_maternal.py` and `scripts/verify_writes.py` need a
configured FHIR MCP endpoint. They are not a substitute for Layer 1.

## Run

```bash
cd python/agents/nurse-handover
make test
```
