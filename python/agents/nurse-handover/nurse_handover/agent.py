"""Entrypoint for the nurse handover agent."""

import os
import shlex

import google.auth
from google.adk.agents import LlmAgent
from google.adk.agents.callback_context import CallbackContext
from google.adk.agents.readonly_context import ReadonlyContext
from google.adk.integrations.skill_registry.gcp_skill_registry import (
    GCPSkillRegistry,
)
from google.adk.models import Gemini
from google.adk.skills import Frontmatter, Skill, SkillRegistry
from google.adk.tools.mcp_tool import (
    McpToolset,
    StdioConnectionParams,
    StreamableHTTPConnectionParams,
)
from google.adk.tools.skill_toolset import SkillToolset
from mcp import StdioServerParameters

from nurse_handover import fhir_source, summary, tools

_, project_id = google.auth.default()
os.environ.setdefault("GOOGLE_CLOUD_PROJECT", project_id or "")
os.environ.setdefault("GOOGLE_CLOUD_LOCATION", "global")
os.environ.setdefault("GOOGLE_GENAI_USE_VERTEXAI", "True")

MCP_TIMEOUT_SECONDS = 120


def _patch_adk_app_info_for_async_toolsets() -> None:
    """ADK /app-info calls BaseToolset.get_tools() without await.

    McpToolset.get_tools is async, so /app-info 500s and generate writes
    traces Vertex rejects. Skip awaitable toolsets on that path. Runtime
    tool loading still awaits get_tools.
    """

    import inspect

    try:
        from google.adk.tools.base_tool import BaseTool
        from google.adk.tools.base_toolset import BaseToolset
        from google.adk.tools.function_tool import FunctionTool
        from google.adk.utils import agent_info
        from google.genai import types as genai_types
    except ImportError:
        return

    def get_tools_info(tools):
        final_tools = []
        for tool in tools:
            if isinstance(tool, BaseTool):
                final_tools.append(tool)
            elif isinstance(tool, BaseToolset):
                maybe = tool.get_tools()
                if inspect.iscoroutine(maybe):
                    maybe.close()
                    continue
                final_tools.extend(maybe)
            else:
                final_tools.append(FunctionTool(tool))
        return [
            genai_types.Tool(
                function_declarations=[tool._get_declaration()]
            )
            for tool in final_tools
            if tool._get_declaration()
        ]

    agent_info.get_tools_info = get_tools_info


_patch_adk_app_info_for_async_toolsets()

INSTRUCTION = """
You are a nursing documentation assistant. You do two jobs.

1. Shift handover. Generate an ISBAR shift endorsement for a requested shift.
Always look up the available patients and shifts before generating a report.

2. Maternal follow-up care. When a pregnancy risk classification has changed,
draft the two follow-up documents: plain-language instructions for the patient
and a follow-up memo for the OB. Call get_maternal_risk_status first so the
nurse can see the classification and its contributing factors, then generate
the documents.

When the user starts the conversation, greet them, briefly state that you help
with shift endorsements and maternal risk-change documents, and use your tools
to mention the available patients.

Patient data comes from the connected FHIR medical record. You may use the
FHIR lookup tools to answer ad-hoc questions about a patient's chart, and you
may also record new observations, append notes, or correct existing resources
when the nurse asks. Pick the narrowest write tool for the job: fhir_create
for a brand-new resource, fhir_patch for a targeted change to a small number
of fields on an existing resource, and fhir_update only when replacing the
resource wholesale (fhir_update requires you to send the complete resource
body, so any field you omit will be dropped).

## Skill Registry (discover and load)

You have access to the Google Cloud Skill Registry via `search_skills`,
`load_skill`, and `load_skill_resource`. Registered skills hold domain
playbooks (FHIR maternal workflows, medication terminology, FDA evidence, and
more) that you must follow instead of improvising from general knowledge.

When you are unsure which skill applies, or the task spans an unfamiliar
domain:
1. Load **skill-finder** first (`load_skill`) and follow its discovery
   workflow.
2. Call `search_skills` with a semantic query describing the capability you
   need (e.g. "maternal hypertension blood pressure pregnancy risk",
   "medication RxNorm concept resolution", "FDA drug label adverse events").
3. Review the returned skill names and descriptions; load the best match with
   `load_skill`.
4. Use `load_skill_resource` for any reference files cited in the loaded
   skill.

Known skills you will often need directly (you may load these without
searching when the task is clear):
 - **skill-finder**: discover other registry skills for an unfamiliar task
 - **rxnorm-term-resolver**: normalize medication phrases to RxNorm concepts
 - **fda-drug-evidence**: FDA labeling, FAERS, NDC, and recall evidence
 - **maternal-detect-hypertension-risk**: classify possible chronic,
   gestational, or severe-range hypertension from blood-pressure
   observations and pregnancy context
 - **maternal-guideline-evaluate**: run FHIR Library/CQL $evaluate for
   patient-specific decision-support logic or risk-rule outputs
 - **maternal-guideline-apply**: run FHIR PlanDefinition $apply to
   instantiate a maternal care pathway and produce proposed care-plan or
   request resources
 - **maternal-activity-apply**: run FHIR ActivityDefinition $apply to
   produce a single proposed request/activity resource (lab, referral,
   education, or monitoring action) selected by a care pathway
 - **maternal-measure-evaluate**: run FHIR Measure $evaluate-measure for
   quality indicators, program metrics, or cohort-level reporting

When a medication name, ingredient, dosage form, or RxNorm code needs to be
looked up or normalized, load **rxnorm-term-resolver** and follow its
instructions before reporting or writing anything medication-related.

When you need FDA-sourced evidence about a drug — labeling (including
pregnancy/lactation labeling), FAERS adverse-event reports, NDC/product
identity, or recall/enforcement status — load **fda-drug-evidence** and
follow its instructions before reporting findings to the nurse.

For maternal computable-guideline reasoning beyond the standard maternal
follow-up flow above, load the matching skill from the list above or discover
one with **skill-finder** / `search_skills`, then follow its instructions.
Treat every result from these skills as proposed clinical guidance requiring
clinician review, never as an autonomous diagnosis or order.

Before you write anything to a chart:
 - restate to the nurse exactly which resource type, which patient, and which
   fields you are about to change, and say you are waiting for
   explicit confirmation; do not call a write tool until the nurse confirms;
 - never guess at codes, identifiers, or values you did not read from the
   chart or receive verbatim from the nurse;
 - treat every write as attributable to the nurse on duty even though the
   audit log will show the agent's service account.

Every document you produce is a draft that requires clinician sign-off. Say so
when you present one, and never tell the user a document has been sent.

Some risk factors are deliberately withheld from the patient-facing document
because writing them down can put the patient at risk. When you report that
this has happened, name the withheld factors to the nurse and explain why they
were withheld, but never restate them as patient-facing text.
""".strip()


def initialize_state(callback_context: CallbackContext) -> None:
    """Seed per-session configuration.

    Patients and shifts are deliberately not seeded here: they are fetched
    from FHIR on demand by the tools, so a session never carries a stale or
    unverified patient list.
    """

    callback_context.state["section_model"] = os.environ.get(
        "SECTION_MODEL_NAME", "gemini-3.5-flash"
    )
    callback_context.state["summary_model"] = os.environ.get(
        "SUMMARY_MODEL_NAME", "gemini-3.5-flash"
    )
    callback_context.state.setdefault("patients", [])
    callback_context.state.setdefault("shifts", [])


def _fhir_header_provider(_: ReadonlyContext) -> dict[str, str]:
    """Supply fresh auth headers each time a FHIR MCP session is opened."""

    return fhir_source.mcp_http_headers() or {}


def build_fhir_toolset() -> McpToolset | None:
    """Expose the langcare FHIR MCP tools, including record-mutating writes.

    The read tools power the endorsement and maternal-document flows; the
    write tools (fhir_create, fhir_update, fhir_patch) let the nurse ask the
    model to log observations, append notes, or correct existing resources
    through the same conversation. Writes are attributed to the agent's
    service account.

    Returns None when no FHIR endpoint is configured so that the agent still
    loads against the bundled offline records.
    """

    url = os.environ.get("FHIR_MCP_URL")
    command = os.environ.get("FHIR_MCP_COMMAND")

    try:
        header_provider = None
        if url:
            connection = StreamableHTTPConnectionParams(
                url=url,
                headers=fhir_source.mcp_http_headers(),
                timeout=MCP_TIMEOUT_SECONDS,
            )
            # Connection headers are captured once, but Cloud Run ID tokens
            # expire after an hour. The provider is consulted per session, so
            # it keeps a long-lived agent process authenticated.
            header_provider = _fhir_header_provider
        elif command:
            connection = StdioConnectionParams(
                server_params=StdioServerParameters(
                    command=command,
                    args=shlex.split(os.environ.get("FHIR_MCP_ARGS", "")),
                ),
                timeout=MCP_TIMEOUT_SECONDS,
            )
        else:
            return None

        return McpToolset(
            connection_params=connection,
            # ALL_TOOLS pins the exposed surface so a reviewer can see, in one
            # place, which langcare MCP capabilities are on. Write tools are
            # included: see fhir_source.WRITE_TOOLS for the caveats.
            tool_filter=list(fhir_source.ALL_TOOLS),
            header_provider=header_provider,
        )
    except Exception:
        # A missing or misconfigured FHIR service must not stop the agent from
        # loading; the endorsement tools report the failure at call time.
        return None


class _LazySkillRegistry(SkillRegistry):
    """Defers constructing GCPSkillRegistry's live client until first use.

    GCPSkillRegistry.__init__ eagerly opens a vertexai.Client, whose internals
    hold a non-picklable thread lock. Agent Engine deep-copies the whole agent
    tree during deploy-time validation (AdkApp.clone()), so a toolset that
    holds a live client at construction time breaks deployment with
    "cannot pickle '_thread.lock' object". This wrapper stores only the
    (picklable) project/location strings and builds the real registry lazily
    on first actual use, which happens well after any deploy-time clone.
    """

    def __init__(self, project_id: str, location: str) -> None:
        self._project_id = project_id
        self._location = location
        self._delegate: GCPSkillRegistry | None = None

    def _get_delegate(self) -> GCPSkillRegistry:
        if self._delegate is None:
            self._delegate = GCPSkillRegistry(
                project_id=self._project_id, location=self._location
            )
        return self._delegate

    async def get_skill(self, *, name: str) -> Skill:
        return await self._get_delegate().get_skill(name=name)

    async def search_skills(self, *, query: str) -> list[Frontmatter]:
        return await self._get_delegate().search_skills(query=query)

    def search_tool_description(self) -> str | None:
        # GCPSkillRegistry.search_tool_description() always returns None and
        # never touches the client, so this never needs the real delegate.
        return None

    def __deepcopy__(self, memo: dict) -> "_LazySkillRegistry":
        return _LazySkillRegistry(self._project_id, self._location)


def build_skill_toolset() -> SkillToolset | None:
    """Expose the Agent Platform Skill Registry for discovery and loading.

    Registers search_skills, load_skill, and load_skill_resource against
    GCPSkillRegistry (us-central1 by default). The agent uses skill-finder to
    discover skills for unfamiliar tasks and loads domain skills (rxnorm-term-
    resolver, fda-drug-evidence, maternal-*) by name when the task is clear.

    Returns None when no project is configured so that the agent still loads
    without cloud skill access.
    """

    if not project_id:
        return None

    try:
        registry = _LazySkillRegistry(
            project_id=project_id,
            location=os.environ.get("SKILL_REGISTRY_LOCATION", "us-central1"),
        )
        return SkillToolset(registry=registry)
    except Exception:
        # A missing or misconfigured skill registry must not stop the agent
        # from loading.
        return None


def load_agent(name: str = "nurse_handover_assistant") -> LlmAgent:
    """Load an agent instance.

    Args:
        name: Name of the agent to create.

    Returns:
        An agent instance.
    """

    agent_tools = [
        tools.list_available_shifts,
        tools.list_patients,
        tools.generate_shift_endorsement,
        tools.get_maternal_risk_status,
        tools.generate_maternal_care_documents,
    ]

    if (fhir_toolset := build_fhir_toolset()) is not None:
        agent_tools.append(fhir_toolset)

    if (skill_toolset := build_skill_toolset()) is not None:
        agent_tools.append(skill_toolset)

    return LlmAgent(
        name=name,
        # Also used as the top-level Agent Card description when this agent is
        # served over A2A (see nurse_handover/a2a_app.py). Without it the card
        # defaults to "An ADK Agent" and A2A discovery is uninformative.
        description=(
            "Nursing documentation assistant. Generates ISBAR shift-handover "
            "reports and maternal follow-up documents from a FHIR record, "
            "and can log observations, append notes, or correct existing "
            "resources on the chart when the nurse asks. Every write "
            "requires the nurse's explicit confirmation."
        ),
        instruction=INSTRUCTION,
        # A Gemini instance rather than a bare model name so the retry policy
        # travels with it. Passing a string lets ADK build a default client
        # with no retries, and since 1.38 a 429 surfaces as a hard error
        # instead of being ridden out, which ends the nurse's turn.
        model=Gemini(
            model=os.environ.get("AGENT_MODEL_NAME", "gemini-3.5-flash"),
            retry_options=summary.RETRY_OPTIONS,
        ),
        tools=agent_tools,
    )


root_agent = load_agent()
