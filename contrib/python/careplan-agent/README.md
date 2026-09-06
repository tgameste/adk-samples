# CarePlan Agent — Maternal Health Care Plan Orchestrator

Transforms unstructured maternal health clinical text into a structured,
source-grounded, FHIR-reconciled evidence package.

The orchestrator does not do clinical work itself. It sequences three
specialists and assembles their output into a package where every assertion
carries a verbatim source span and a reconciliation status against the
existing FHIR record.

**This produces candidates for human review, not clinical conclusions.** The
agent does not diagnose, does not assign maternal risk classifications, and
does not recommend treatment.

## Architecture

| Agent | Role |
|---|---|
| **CarePlan_Agent** (root) | Runs the ordered workflow and reconciles results |
| **Maternal Care Knowledge Discovery Agent** | Lists the protocol artifacts the store actually holds |
| **Maternal Clinical Evidence Extraction Agent** | Unstructured text → discrete, citable assertions |
| **Maternal FHIR Grounding Agent** | Read-only lookup of what the record already says |
| **CareFlow Execution Agent** | Reads reconciled state, reports implied work |
| **Specialist Agent Recruiter** | Discovery aid, outside the ordered workflow |

The specialists are wired as `AgentTool`s, not `sub_agents`. ADK's
`sub_agents` transfers control to the child and never returns it, so an
orchestrator built that way cannot sequence steps or assemble a final
package. Tool-style delegation returns control after each call, which the
ordered workflow requires.

## Workflow

1. **Discover** — list the `PlanDefinition` artifacts in the store by name,
   then the other knowledge artifacts. Needs no patient, so it runs first.
2. **Intake** — require the source text and a patient identifier; stop if the
   identifier is missing rather than guessing.
3. **Extract** — delegate to the extraction agent.
4. **Ground** — delegate to the grounding agent.
5. **Reconcile** — assign each assertion one status: `already_represented`,
   `new_candidate`, `conflicting`, or `unresolvable`.
6. **Type** — assign one care-state resource kind, or `unclassified`.
7. **Assemble** — emit the evidence package.
8. **Hand off** — the CareFlow Execution Agent reports implied work.

`conflicting` and `unresolvable` are findings, not failures. The instructions
treat suppressing them as the worst possible outcome, since a package that
hides a gap is more dangerous than one that states it.

## Care knowledge layer

Alongside the patient record the store carries computable protocol content:
`PlanDefinition` (the pathway), `ActivityDefinition` (one action within it),
`Library` (CQL decision logic), `Questionnaire`, and terminology resources.
Discovery lists what is present rather than assuming an inventory, because an
invented pathway name misroutes every later step while looking plausible.
Artifacts are versioned, so they are cited by canonical url and version, and
`draft` artifacts are reported separately since they are not usable for care.

Three operations apply that content to a patient, each behind a skill:

| Operation | Skill |
|---|---|
| `PlanDefinition/{id}/$apply` | `maternal-guideline-apply` |
| `ActivityDefinition/{id}/$apply` | `maternal-activity-apply` |
| `Library/{id}/$evaluate` | `maternal-guideline-evaluate` |

These are **not currently executable**. Each skill routes through a GCP Agent
Registry endpoint whose `urn` is still `null` (`awaiting_registration`), and
the FHIR MCP exposes no clinical-reasoning operation of its own. Discovery
therefore reports that registration is required instead of returning a
hand-written `$apply` result, which downstream could not tell from a real one.

## Care-state model

Assertions are typed against the FHIR vocabulary in `app/care_model.py`:
`PlanDefinition` (protocol-level), `CarePlan` (patient-specific),
`Goal`, `Condition`, `ServiceRequest` / `MedicationRequest` (intent),
`MedicationStatement` (what the patient is actually taking, and how
adherently), `Task` (work item), and `Observation` / `QuestionnaireResponse` /
`DiagnosticReport` (evidence produced by care). The taxonomy is defined once
and injected into every specialist instruction so they cannot drift into
private vocabularies that fail to line up at reconciliation time.

## Read-only guarantee

The agent never writes to the medical record, and that is enforced
structurally rather than by prompt. `app/fhir.py` defines `READ_ONLY_TOOLS`
as its complete exposed surface:

```
fhir_read   fhir_search   patient_chart_review   pregnancy_risk_assessment
```

The langcare write tools (`fhir_create`, `fhir_update`, `fhir_patch`) are
never passed to `tool_filter` and no constant for them exists in the module.
A model that decides to persist a resource has no tool available to do it.

Terminology is handled the same way: the orchestrator is instructed never to
emit a code it was not given, and to delegate coding to `rxnorm-term-resolver`.
A null code is correct; a plausible-looking invented code is a patient-safety
defect that is hard to catch downstream.

## Skills

Domain playbooks live in the Agent Platform Skill Registry rather than in this
repo, so they can be revised without redeploying. The agents use
`maternal-detect-hypertension-risk`, `maternal-guideline-evaluate`,
`maternal-guideline-apply`, `maternal-activity-apply`,
`maternal-measure-evaluate`, `rxnorm-term-resolver`, `fda-drug-evidence`, and
`skill-finder` for anything outside those.

## Layout

| Path | Purpose |
|---|---|
| `app/agent.py` | Instructions, specialists, and `root_agent` |
| `app/care_model.py` | Shared care-state taxonomy and reconciliation rubric |
| `app/fhir.py` | Read-only FHIR MCP toolset and dual-auth headers |
| `app/skills.py` | Skill Registry access (lazy, pickle-safe) |
| `main.py` | Agent Engine entrypoint (`main:app`) |
| `deploy.py` | Deploys / updates the reasoning engine |
| `setup_sa.sh` | Provisions the service account and its IAM |

`main.py` and the `app` symbol are part of the deployment contract — the
engine is configured with `entrypoint_module=main` and
`entrypoint_object=app`. The entrypoint wraps `root_agent` in `AdkApp` rather
than a bare `google.adk.apps.App`, because the runtime registers its default
operations by introspecting for `query`/`stream_query`; an `App` has neither
and the container fails its startup probe.

## Model routing

The agents use `gemini-3.5-flash`, served only from the `global` location. The
`GlobalGemini` subclass pins the underlying `google.genai.Client` to `global`
so the agent runs in a regional Agent Engine instance while its model calls
route to the global endpoint.

## Configuration

Copy `.env.example` to `.env` and fill it in. FHIR is optional: with
`FHIR_MCP_URL` unset the grounding agent reports every assertion as
not-searched rather than failing, so the recipe stays runnable offline.

The langcare FHIR MCP lives in **us-west2** while the engine runs in
us-central1, so `FHIR_MCP_URL` is not derived from the deployment region and
the `run.invoker` grant is against a different region than the AGNTCY one.

Never commit `FHIR_MCP_TOKEN`. `deploy.py` binds it to the Secret Manager
secret `langcare-mcp-auth-token` (a dict value in `env_vars` becomes a
`SecretRef`), so the token is resolved by the runtime and never stored in the
engine config. Locally, set `FHIR_MCP_IMPERSONATE_SA` to a service account you
can impersonate — user credentials cannot mint a Cloud Run ID token directly.
That variable must stay unset in the runtime, where the attached service
account mints its own.

## Deploying

Provision the dedicated service account first:

```bash
./setup_sa.sh
```

That grants the runtime roles, object access on the staging bucket,
`roles/run.invoker` on the AGNTCY Cloud Run service, and lets the Agent Engine
service agent impersonate the account.

> The AGNTCY Directory and langcare FHIR services both require authentication.
> Without `roles/run.invoker` the MCP toolsets fail with a 403 at call time
> rather than at deploy time, so the agent starts cleanly and then cannot
> reach them.

Then deploy:

```bash
uv run python deploy.py                    # create
uv run python deploy.py --engine-id <id>   # update in place
```

Agent Engine resources are regional and cannot be moved between regions.
