# Copyright 2026 Google LLC
#
# Licensed under the Apache License, Version 2.0 (the "License");
# you may not use this file except in compliance with the License.
# You may obtain a copy of the License at
#
#     https://www.apache.org/licenses/LICENSE-2.0
#
# Unless required by applicable law or agreed to in writing, software
# distributed under the License is distributed on an "AS IS" BASIS,
# WITHOUT WARRANTIES OR CONDITIONS OF ANY KIND, either express or implied.
# See the License for the specific language governing permissions and
# limitations under the License.

"""Tests for the orchestrator's structural safety guarantees.

These assert the properties the instructions promise but cannot enforce on
their own: that no FHIR write tool is reachable, that the orchestrator
delegates rather than transferring control, and that the tool names the
instruction tells the model to call actually exist.
"""

from __future__ import annotations

import re

import pytest

from app import agent, care_model, fhir, skills

# langcare's mutating surface. If any of these ever becomes reachable, the
# read-only guarantee in the README and the instructions is void.
WRITE_TOOLS = ("fhir_create", "fhir_update", "fhir_patch", "fhir_delete")


def _tool_names(an_agent) -> set[str]:
    return {
        getattr(tool, "name", type(tool).__name__) for tool in an_agent.tools
    }


class TestReadOnlyGuarantee:
    def test_read_only_surface_excludes_every_write_tool(self) -> None:
        assert not set(fhir.READ_ONLY_TOOLS) & set(WRITE_TOOLS)

    def test_module_defines_no_write_tool_constant(self) -> None:
        """A write-tool constant is the likely first step to exposing one."""
        exported = " ".join(
            str(getattr(fhir, name))
            for name in dir(fhir)
            if name.isupper() and not name.startswith("_")
        )
        for write_tool in WRITE_TOOLS:
            assert write_tool not in exported

    def test_toolset_filter_is_exactly_the_read_only_surface(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        monkeypatch.setenv(
            "FHIR_MCP_URL", "https://example-mcp.us-central1.run.app/mcp"
        )
        # Stubbed so the test never tries to mint a real ID token. Without
        # this it passes only on a machine with FHIR credentials configured,
        # which is exactly the .env dependency the repo forbids in unit tests.
        monkeypatch.setattr(fhir, "mcp_http_headers", dict)

        toolset = fhir.build_fhir_toolset()
        assert toolset is not None

        tool_filter = getattr(toolset, "_tool_filter", None) or getattr(
            toolset, "tool_filter", None
        )
        assert list(tool_filter) == list(fhir.READ_ONLY_TOOLS)

    def test_unconfigured_fhir_degrades_instead_of_raising(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """No endpoint must not break import; grounding reports the gap."""
        monkeypatch.delenv("FHIR_MCP_URL", raising=False)
        assert fhir.build_fhir_toolset() is None

    def test_auth_headers_reach_the_initial_connection(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """Regression: header_provider alone leaves the first connection
        unauthenticated and the langcare server rejects the handshake. The
        headers must also be set on the connection params."""
        sentinel = {"Authorization": "Bearer test-only-not-a-real-token"}
        monkeypatch.setenv(
            "FHIR_MCP_URL", "https://example-mcp.us-central1.run.app/mcp"
        )
        monkeypatch.setattr(fhir, "mcp_http_headers", lambda: sentinel)

        toolset = fhir.build_fhir_toolset()
        assert toolset is not None
        assert toolset._connection_params.headers == sentinel

    def test_header_provider_is_set_for_token_refresh(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """Cloud Run ID tokens expire hourly, so a long-lived process needs
        the per-session provider as well as the handshake headers."""
        monkeypatch.setenv(
            "FHIR_MCP_URL", "https://example-mcp.us-central1.run.app/mcp"
        )
        monkeypatch.setattr(fhir, "mcp_http_headers", lambda: {"A": "b"})

        toolset = fhir.build_fhir_toolset()
        assert toolset is not None
        assert toolset._header_provider is not None


class TestCloudRunAuth:
    def test_run_app_host_gets_service_root_audience(self) -> None:
        audience = fhir._cloud_run_audience(
            "https://svc-abc.us-central1.run.app/mcp"
        )
        assert audience == "https://svc-abc.us-central1.run.app"

    def test_non_cloud_run_host_needs_no_id_token(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        monkeypatch.delenv("FHIR_MCP_AUDIENCE", raising=False)
        assert fhir._cloud_run_audience("http://localhost:8080/mcp") is None

    def test_explicit_audience_overrides_host_inference(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        monkeypatch.setenv("FHIR_MCP_AUDIENCE", "https://override.example")
        assert (
            fhir._cloud_run_audience("https://svc.us-central1.run.app")
            == "https://override.example"
        )

    def test_headers_are_absent_without_configuration(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        monkeypatch.delenv("FHIR_MCP_URL", raising=False)
        assert fhir.mcp_http_headers() is None


class TestDelegationShape:
    def test_orchestrator_delegates_rather_than_transferring_control(
        self,
    ) -> None:
        """sub_agents would hand off control and never get it back, which
        would make the ordered workflow impossible to run."""
        assert not agent.root_agent.sub_agents

    def test_workflow_tool_names_exist_on_the_orchestrator(self) -> None:
        names = _tool_names(agent.root_agent)
        for expected in (
            "extract_clinical_evidence",
            "ground_against_fhir",
            "plan_careflow_execution",
            "recruit_specialist_agents",
        ):
            assert expected in names

    @pytest.mark.parametrize(
        "tool_name",
        [
            "extract_clinical_evidence",
            "ground_against_fhir",
            "plan_careflow_execution",
        ],
    )
    def test_instruction_references_each_workflow_tool(
        self, tool_name: str
    ) -> None:
        assert tool_name in agent.ORCHESTRATOR_INSTRUCTION

    def test_extraction_agent_has_no_fhir_access(self) -> None:
        """Extraction must not ground; that is the grounding agent's job."""
        for tool in agent.extraction_agent.tools:
            assert "Mcp" not in type(tool).__name__


class TestInstructionGuardrails:
    @pytest.mark.parametrize(
        "prohibition",
        [
            "diagnose a patient",
            "assign maternal risk classifications",
            "recommend treatment",
            "invent clinical findings",
            "invent terminology codes",
            "invent FHIR resources or identifiers",
            "create, update, or delete FHIR resources",
        ],
    )
    def test_orchestrator_states_every_prohibition(
        self, prohibition: str
    ) -> None:
        assert prohibition in agent.ORCHESTRATOR_INSTRUCTION

    def test_care_state_model_is_shared_by_all_specialists(self) -> None:
        """A private vocabulary per agent would break reconciliation."""
        marker = "Computable care-state model"
        for instruction in (
            agent.ORCHESTRATOR_INSTRUCTION,
            agent.EXTRACTION_INSTRUCTION,
            agent.GROUNDING_INSTRUCTION,
            agent.CAREFLOW_INSTRUCTION,
        ):
            assert marker in instruction

    def test_every_reconciliation_status_is_defined_in_the_rubric(
        self,
    ) -> None:
        for status in care_model.RECONCILIATION_STATUSES:
            assert status in care_model.RECONCILIATION_RUBRIC

    def test_orchestrator_carries_the_reconciliation_rubric(self) -> None:
        for status in care_model.RECONCILIATION_STATUSES:
            assert status in agent.ORCHESTRATOR_INSTRUCTION


class TestAbsenceCannotBeConfirmed:
    """Regression cover for a false negation observed in a live run.

    Grounding returned `existing: none` together with
    `match_quality: equivalent` for "denies any prior pregnancy losses",
    justifying it by a resource count it had not retrieved — while an active
    Condition recording a second-trimester miscarriage sat on the first page
    of that patient's Condition search. CareFlow then proposed documenting
    the false negation into the chart. Two independent guards now block it:
    a quality that names a resource must cite one, and a negation can never
    be `equivalent`.
    """

    def test_every_match_quality_is_defined_in_the_rubric(self) -> None:
        for quality in care_model.MATCH_QUALITIES:
            assert quality in care_model.MATCH_QUALITY_RUBRIC

    def test_qualities_exist_for_an_uncited_result(self) -> None:
        """Without these the model has no admissible way to say "nothing"."""
        assert {"none", "not_searched"} <= set(care_model.MATCH_QUALITIES)

    def test_rubric_requires_a_citation_for_resource_qualities(self) -> None:
        rubric = care_model.MATCH_QUALITY_RUBRIC
        assert "non-empty `existing`" in rubric
        for quality in ("equivalent", "partial", "contradictory"):
            assert quality in rubric

    def test_rubric_rejects_equivalent_without_a_resource(self) -> None:
        assert "`equivalent` with an" in care_model.MATCH_QUALITY_RUBRIC

    def test_grounding_forbids_confirming_an_absence(self) -> None:
        rules = care_model.GROUNDING_EVIDENCE_RULES
        assert "Assertions of absence" in rules
        assert "never `equivalent`" in rules
        assert 'confirms" an absence' in rules

    def test_grounding_distrusts_self_composed_code_filters(self) -> None:
        """The miss survived the first fix: grounding searched Condition for
        six pregnancy-loss SNOMED codes it invented, got `total: 0`, and read
        that as absence. The recorded code was 85116003, which was not among
        them, and a `clinical-status=active` filter omitted the resource too.
        """
        rules = care_model.GROUNDING_EVIDENCE_RULES
        assert "codes you composed yourself" in rules
        assert "*without* a code filter" in rules

    def test_grounding_warns_that_searches_are_truncated(self) -> None:
        """The false negation was drawn from a 100-entry slice of 352."""
        rules = care_model.GROUNDING_EVIDENCE_RULES
        assert "100 entries" in rules
        assert "`total`" in rules

    def test_grounding_agent_carries_both_rule_sets(self) -> None:
        for marker in ("Grounding match qualities", "Assertions of absence"):
            assert marker in agent.GROUNDING_INSTRUCTION

    def test_orchestrator_carries_the_match_qualities(self) -> None:
        """It consumes them, so it must share the producer's vocabulary."""
        for quality in care_model.MATCH_QUALITIES:
            assert quality in agent.ORCHESTRATOR_INSTRUCTION

    def test_orchestrator_downgrades_uncited_annotations(self) -> None:
        instruction = agent.ORCHESTRATOR_INSTRUCTION
        assert "no\n   cited resource id" in instruction
        assert "downgrade it to `unresolvable`" in instruction

    def test_reconciliation_rubric_blocks_absence_from_being_represented(
        self,
    ) -> None:
        rubric = care_model.RECONCILIATION_RUBRIC
        assert "absence is never `already_represented`" in rubric
        assert "requires a cited `ResourceType/id`" in rubric


class TestCareKnowledgeDiscovery:
    """The knowledge layer is protocol content, not patient data.

    Discovery runs first so later steps route to pathways the store actually
    holds. The store's real inventory routinely differs from the one a caller
    expects, so the agent must list rather than assume.
    """

    def test_discovery_is_reachable_from_the_orchestrator(self) -> None:
        assert "discover_care_knowledge" in _tool_names(agent.root_agent)

    def test_discovery_is_the_first_workflow_step(self) -> None:
        instruction = agent.ORCHESTRATOR_INSTRUCTION
        assert "1. **Discover.**" in instruction
        assert instruction.index("**Discover.**") < instruction.index(
            "**Intake.**"
        )

    def test_discovery_reads_fhir(self) -> None:
        """Listing PlanDefinitions is a FHIR search, not recall."""
        assert any(
            "Mcp" in type(tool).__name__ for tool in agent.knowledge_agent.tools
        )

    def test_discovery_stays_within_the_read_only_surface(self) -> None:
        """It reads knowledge artifacts, so it must not gain write tools."""
        assert not set(fhir.READ_ONLY_TOOLS) & set(WRITE_TOOLS)
        for tool in agent.knowledge_agent.tools:
            filtered = getattr(tool, "tool_filter", None)
            if filtered is not None:
                assert set(filtered) == set(fhir.READ_ONLY_TOOLS)

    @pytest.mark.parametrize(
        "resource",
        ["PlanDefinition", "ActivityDefinition", "Library", "Questionnaire"],
    )
    def test_knowledge_model_covers_each_artifact(self, resource: str) -> None:
        assert resource in care_model.CARE_KNOWLEDGE_MODEL

    @pytest.mark.parametrize(
        "skill",
        [
            "maternal-guideline-apply",
            "maternal-activity-apply",
            "maternal-guideline-evaluate",
        ],
    )
    def test_each_reasoning_skill_is_declared_and_referenced(
        self, skill: str
    ) -> None:
        """Listing a skill without naming it in an instruction is dead code."""
        assert skill in skills.MATERNAL_SKILLS
        assert skill in care_model.CARE_KNOWLEDGE_MODEL
        assert skill in agent.KNOWLEDGE_INSTRUCTION
        assert skill in agent.ORCHESTRATOR_INSTRUCTION

    @pytest.mark.parametrize(
        "operation",
        [
            "PlanDefinition/<id>/$apply",
            "ActivityDefinition/<id>/$apply",
            "Library/<id>/$evaluate",
        ],
    )
    def test_knowledge_model_names_each_operation(self, operation: str) -> None:
        assert operation in care_model.CARE_KNOWLEDGE_MODEL

    @pytest.mark.parametrize(
        "instruction_name",
        [
            "KNOWLEDGE_INSTRUCTION",
            "EXTRACTION_INSTRUCTION",
            "GROUNDING_INSTRUCTION",
            "CAREFLOW_INSTRUCTION",
            "ORCHESTRATOR_INSTRUCTION",
            "RECRUITER_INSTRUCTION",
        ],
    )
    def test_no_instruction_leaves_a_brace_placeholder(
        self, instruction_name: str
    ) -> None:
        """ADK reads `{word}` as session state and errors when it is absent.

        `PlanDefinition/{id}/$apply` shipped once and took the whole agent
        down with "Context variable not found: `id`" on the first call.
        """
        instruction = getattr(agent, instruction_name)
        leftovers = re.findall(r"\{[A-Za-z_][A-Za-z0-9_]*\??\}", instruction)
        assert not leftovers, f"{instruction_name} has {leftovers}"

    def test_discovery_refuses_to_fake_an_unregistered_operation(self) -> None:
        """Every endpoint currently reports `urn: null`, so this is live."""
        instruction = agent.KNOWLEDGE_INSTRUCTION
        assert "registration is required" in instruction
        assert "Do not invent an endpoint" in instruction

    def test_discovery_refuses_to_invent_an_artifact(self) -> None:
        assert "never invent an artifact" in agent.KNOWLEDGE_INSTRUCTION

    def test_careflow_routes_actions_through_activity_apply(self) -> None:
        assert "maternal-activity-apply" in agent.CAREFLOW_INSTRUCTION
