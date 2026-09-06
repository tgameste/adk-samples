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

"""Read-only access to a FHIR server via the langcare FHIR MCP service.

The orchestrator reconciles extracted assertions against the existing record
but never writes to it. That guarantee is enforced here rather than in the
prompt: ``READ_ONLY_TOOLS`` is the complete set of tools this module will
expose, and the langcare write tools (``fhir_create``, ``fhir_update``,
``fhir_patch``) are deliberately absent, so a model that decides to persist a
resource has no tool to do it with.
"""

from __future__ import annotations

import logging
import os
import time
from urllib.parse import urlsplit

import google.auth
import google.auth.transport.requests
import google.oauth2.id_token
from google.adk.tools.mcp_tool.mcp_session_manager import (
    StreamableHTTPConnectionParams,
)
from google.adk.tools.mcp_tool.mcp_toolset import McpToolset
from google.auth import impersonated_credentials

logger = logging.getLogger(__name__)

# The complete tool surface exposed to the model. Every entry is non-mutating.
# Adding a write tool here would silently revoke the read-only guarantee the
# orchestrator's instructions promise, so this tuple is the control point.
READ_ONLY_TOOLS = (
    "fhir_read",
    "fhir_search",
    "patient_chart_review",
    "pregnancy_risk_assessment",
)

# Cloud Run runs an IAM check in front of the container. Presenting the
# Google-signed OIDC token in X-Serverless-Authorization rather than
# Authorization leaves the standard header free for the MCP server's own token
# middleware, so both checks apply to every request instead of one replacing
# the other.
_CLOUD_RUN_AUTH_HEADER = "X-Serverless-Authorization"

# ID tokens live for an hour. Re-minting well before that keeps a long-running
# session from presenting a token that expires mid-request.
_ID_TOKEN_TTL_SECONDS = 40 * 60

_id_token_cache: dict[str, tuple[str, float]] = {}


class FhirUnavailableError(RuntimeError):
    """Raised when the FHIR MCP service is not configured or unreachable."""


def _cloud_run_audience(url: str) -> str | None:
    """Return the `aud` claim the endpoint requires, or None if unneeded.

    Cloud Run expects the service root URL. A local or self-hosted endpoint
    gets no ID token, so setting FHIR_MCP_AUDIENCE is the way to opt one in.
    """

    explicit = os.environ.get("FHIR_MCP_AUDIENCE")
    if explicit:
        return explicit

    parts = urlsplit(url)
    if (parts.hostname or "").endswith(".run.app"):
        return f"{parts.scheme}://{parts.netloc}"
    return None


def _mint_id_token(audience: str) -> str:
    """Mint a Google-signed OIDC ID token for the given audience."""

    request = google.auth.transport.requests.Request()
    impersonate = os.environ.get("FHIR_MCP_IMPERSONATE_SA")

    if impersonate:
        # Local development runs on user credentials, which cannot mint an ID
        # token for an arbitrary audience, so borrow a service account.
        source, _ = google.auth.default(
            scopes=["https://www.googleapis.com/auth/cloud-platform"]
        )
        credentials = impersonated_credentials.IDTokenCredentials(
            impersonated_credentials.Credentials(
                source_credentials=source,
                target_principal=impersonate,
                target_scopes=[],
            ),
            target_audience=audience,
            include_email=True,
        )
        credentials.refresh(request)
        token = credentials.token
    else:
        # Works anywhere a service identity is attached: Agent Engine, Cloud
        # Run, GCE, or an explicit service account credential.
        token = google.oauth2.id_token.fetch_id_token(request, audience)

    if not token:
        raise FhirUnavailableError(
            f"No ID token was issued for audience {audience}."
        )
    return token


def _id_token(audience: str) -> str:
    cached = _id_token_cache.get(audience)
    now = time.monotonic()
    if cached is not None and cached[1] > now:
        return cached[0]

    token = _mint_id_token(audience)
    _id_token_cache[audience] = (token, now + _ID_TOKEN_TTL_SECONDS)
    return token


def mcp_http_headers() -> dict[str, str] | None:
    """Build auth headers for the HTTP transport, or None when none apply.

    Credentials are read from the environment on every call so a rotated
    token is picked up without a redeploy.

    Raises:
        FhirUnavailableError: If an ID token is required but cannot be minted.
    """

    url = os.environ.get("FHIR_MCP_URL")
    if not url:
        return None

    headers: dict[str, str] = {}

    token = os.environ.get("FHIR_MCP_TOKEN")
    if token:
        headers["Authorization"] = f"Bearer {token}"

    audience = _cloud_run_audience(url)
    if audience:
        try:
            headers[_CLOUD_RUN_AUTH_HEADER] = f"Bearer {_id_token(audience)}"
        except Exception as exc:
            raise FhirUnavailableError(
                f"Could not mint an ID token for {audience}. Set "
                "FHIR_MCP_IMPERSONATE_SA to a service account you may "
                "impersonate when running on user credentials."
            ) from exc

    return headers or None


MCP_TIMEOUT_SECONDS = 120


def _header_provider(_: object) -> dict[str, str]:
    """Supply fresh auth headers each time an MCP session is opened."""

    return mcp_http_headers() or {}


def build_fhir_toolset() -> McpToolset | None:
    """Return the read-only FHIR toolset, or None when FHIR is unconfigured.

    Returning None rather than raising keeps the recipe importable — and the
    runnability test green — on a machine with no FHIR endpoint. The grounding
    agent reports that it cannot reconcile instead of failing at import.
    """

    url = os.environ.get("FHIR_MCP_URL")
    if not url:
        logger.info(
            "FHIR_MCP_URL is unset; the grounding agent will run without "
            "FHIR access and cannot reconcile against the live record."
        )
        return None

    try:
        return McpToolset(
            connection_params=StreamableHTTPConnectionParams(
                url=url,
                # Both are required. The connection params authenticate the
                # initial handshake; header_provider is consulted per session
                # afterwards, which is what keeps a long-lived process working
                # once the hour-long Cloud Run ID token expires. Supplying only
                # the provider leaves the first connection unauthenticated and
                # the server rejects it.
                headers=mcp_http_headers(),
                timeout=MCP_TIMEOUT_SECONDS,
            ),
            tool_filter=list(READ_ONLY_TOOLS),
            header_provider=_header_provider,
        )
    except Exception:
        logger.exception(
            "Could not build the FHIR toolset; grounding will report every "
            "assertion as not-searched."
        )
        return None
