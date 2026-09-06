"""Expose the nurse-handover agent over the A2A protocol.

Wraps the same ``root_agent`` the Agent Engine deployment uses with
``google.adk.a2a.utils.agent_to_a2a.to_a2a()``. The result is a Starlette
ASGI app that advertises an Agent Card at
``/.well-known/agent-card.json`` and serves the A2A JSON-RPC endpoints
(``message/send``, ``message/stream``) so any A2A-aware peer can discover
this agent and drive it.

Same code, different transport
------------------------------
Nothing in ``nurse_handover.agent`` changes: the LLM, tools, INSTRUCTION,
FHIR MCP wiring, and the pre-write "restate and confirm" contract all
carry over unchanged. This module is a *wrapper* around the existing
agent, not a fork of it, so the Agent Engine deployment and the A2A
deployment stay behaviourally identical.

Run locally::

    uv run uvicorn nurse_handover.a2a_app:a2a_app --host 0.0.0.0 --port 8000

Environment
-----------
``A2A_HOST``      Hostname baked into the Agent Card. Defaults to
                  ``"localhost"``. Must NOT include a scheme or port.
                  Behind Cloud Run set this to the deterministic
                  ``SERVICE-PROJECT_NUMBER.REGION.run.app`` hostname so
                  the card advertises the load balancer, not the pod.
``A2A_PORT``      Port advertised in the Agent Card. Defaults to
                  ``"8000"``. Set to ``"443"`` behind Cloud Run because
                  TLS terminates at the load balancer while the
                  container listens on ``$PORT`` internally.
``A2A_PROTOCOL``  Scheme advertised in the Agent Card. Defaults to
                  ``"http"``. Set to ``"https"`` behind Cloud Run.

Host/port/protocol are *cosmetic* to ``to_a2a()`` -- they only affect the
URL baked into the Agent Card. uvicorn's own ``--host``/``--port`` decide
where the ASGI app actually listens.
"""

from __future__ import annotations

import os

from google.adk.a2a.utils.agent_to_a2a import to_a2a

from nurse_handover.agent import root_agent


def _int_env(name: str, default: int) -> int:
    """Read an integer env var with a fallback that also validates."""

    raw = os.environ.get(name)
    if raw is None or raw == "":
        return default
    try:
        return int(raw)
    except ValueError as exc:
        raise ValueError(f"{name} must be an integer, got {raw!r}") from exc


# to_a2a() is marked @a2a_experimental and will emit an experimental-feature
# warning at import time; the wrapper API is stable enough to ship but the
# ADK team reserves the right to move it.
a2a_app = to_a2a(
    root_agent,
    host=os.environ.get("A2A_HOST", "localhost"),
    port=_int_env("A2A_PORT", 8000),
    protocol=os.environ.get("A2A_PROTOCOL", "http"),
)
