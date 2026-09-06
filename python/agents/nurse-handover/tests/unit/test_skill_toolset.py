"""Tests for Skill Registry integration."""

import asyncio

import pytest

from nurse_handover import agent


@pytest.mark.asyncio
async def test_skill_toolset_exposes_discovery_tools(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Skill toolset should expose registry discovery and load tools."""

    monkeypatch.setattr(agent, "project_id", "test-project")
    toolset = agent.build_skill_toolset()
    assert toolset is not None

    tools = await toolset.get_tools()
    names = {t.name for t in tools}
    assert "search_skills" in names
    assert "load_skill" in names
    assert "load_skill_resource" in names


def test_instruction_references_skill_finder() -> None:
    """Agent instructions should direct the model to skill-finder."""

    assert "skill-finder" in agent.INSTRUCTION
    assert "search_skills" in agent.INSTRUCTION
    assert "rxnorm-term-resolver" in agent.INSTRUCTION
    assert "get_maternal_risk_status" in agent.INSTRUCTION
    assert "explicit confirmation" in agent.INSTRUCTION
    assert "maternal-detect-hypertension-risk" in agent.INSTRUCTION
