"""Offline sanity tests for the A2A wrapper.

Importing ``nurse_handover.a2a_app`` calls ``to_a2a()`` at module load,
which touches the ADK's experimental A2A subtree. These tests make sure
the module still loads without a live FHIR MCP configured, that the
returned object is a Starlette ASGI app, and that the Agent Card built
from the LlmAgent metadata carries the description we set on
``root_agent`` (so A2A discovery has something useful to show, instead
of the auto-generated "An ADK Agent" placeholder).
"""

from __future__ import annotations

import asyncio

import pytest

pytest.importorskip("a2a")


def _prime_offline_env(monkeypatch: pytest.MonkeyPatch) -> None:
    """Force fhir_source into offline mode for the whole test.

    Without this the McpToolset build path in ``nurse_handover.agent``
    tries to reach the langcare MCP server (which we do not have in
    CI), and card generation stalls waiting for its ``list_tools`` reply.
    """

    monkeypatch.delenv("FHIR_MCP_URL", raising=False)
    monkeypatch.delenv("FHIR_MCP_COMMAND", raising=False)
    monkeypatch.delenv("FHIR_MCP_TOKEN", raising=False)


def test_a2a_app_is_starlette_application(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """``a2a_app`` must be a real Starlette ASGI app uvicorn can serve."""

    _prime_offline_env(monkeypatch)

    from nurse_handover.a2a_app import a2a_app
    from starlette.applications import Starlette

    assert isinstance(a2a_app, Starlette)
    # to_a2a() attaches the A2A routes lazily via a Starlette lifespan
    # rather than at construction, so we do NOT assert on the initial
    # `routes` list here -- it is populated when the app starts up.


def test_a2a_app_advertises_agent_description(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """AgentCard.description must inherit the LlmAgent's description.

    Without a description on the LlmAgent the ADK card builder falls
    back to a bland "An ADK Agent". Guarding against that regression is
    the whole point of the description= field we set on root_agent.
    """

    _prime_offline_env(monkeypatch)

    from google.adk.a2a.utils.agent_card_builder import AgentCardBuilder
    from nurse_handover.agent import root_agent

    builder = AgentCardBuilder(
        agent=root_agent, rpc_url="http://localhost:8000/"
    )
    card = asyncio.run(builder.build())

    assert card.name == "nurse_handover_assistant"
    assert card.description and "nursing" in card.description.lower()
    # We expect one "model" skill plus one per exposed function tool. FHIR
    # tools are absent here because we forced offline mode.
    assert card.skills is not None
    assert len(card.skills) >= 1
    assert any(skill.name == "model" for skill in card.skills)
