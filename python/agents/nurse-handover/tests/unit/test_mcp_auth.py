"""Offline tests for the FHIR MCP transport auth headers.

The deployed MCP server sits behind two independent checks, so these tests pin
down which credentials the agent presents and when. Token minting is stubbed:
nothing here touches the network or a metadata server.
"""

import pytest
from nurse_handover import fhir_source

CLOUD_RUN_URL = "https://langcare-mcp-fhir-abc123-wl.a.run.app/mcp"
CLOUD_RUN_ORIGIN = "https://langcare-mcp-fhir-abc123-wl.a.run.app"


@pytest.fixture(autouse=True)
def _clear_token_cache():
    fhir_source._id_token_cache.clear()
    yield
    fhir_source._id_token_cache.clear()


@pytest.fixture
def minted(monkeypatch: pytest.MonkeyPatch) -> list[str]:
    """Record every audience an ID token was minted for."""

    audiences: list[str] = []

    def fake_mint(audience: str) -> str:
        audiences.append(audience)
        return f"id-token-for-{audience}"

    monkeypatch.setattr(fhir_source, "_mint_id_token", fake_mint)
    return audiences


def test_audience_defaults_to_the_cloud_run_service_root():
    assert fhir_source._cloud_run_audience(CLOUD_RUN_URL) == CLOUD_RUN_ORIGIN


def test_audience_is_derived_for_the_project_number_url_shape():
    # Cloud Run hands out two hostnames per service: an older one carrying a
    # random hash, and this deterministic project-number form. Both must
    # produce an audience, since either may be configured.
    url = "https://langcare-mcp-fhir-689632009240.us-west2.run.app/mcp"

    assert fhir_source._cloud_run_audience(url) == (
        "https://langcare-mcp-fhir-689632009240.us-west2.run.app"
    )


def test_audience_is_skipped_for_a_non_cloud_run_endpoint():
    assert fhir_source._cloud_run_audience("http://localhost:8080/mcp") is None


def test_explicit_audience_overrides_the_derived_one(
    monkeypatch: pytest.MonkeyPatch,
):
    monkeypatch.setenv("FHIR_MCP_AUDIENCE", "https://fhir.example.internal")

    assert (
        fhir_source._cloud_run_audience("http://localhost:8080/mcp")
        == "https://fhir.example.internal"
    )


def test_no_headers_without_a_configured_url(monkeypatch: pytest.MonkeyPatch):
    monkeypatch.delenv("FHIR_MCP_URL", raising=False)

    assert fhir_source.mcp_http_headers() is None


def test_local_endpoint_sends_only_the_server_token(
    monkeypatch: pytest.MonkeyPatch, minted: list[str]
):
    monkeypatch.setenv("FHIR_MCP_URL", "http://localhost:8080/mcp")
    monkeypatch.setenv("FHIR_MCP_TOKEN", "shared-token")
    monkeypatch.delenv("FHIR_MCP_AUDIENCE", raising=False)

    assert fhir_source.mcp_http_headers() == {
        "Authorization": "Bearer shared-token"
    }
    assert minted == []


def test_cloud_run_endpoint_sends_both_credentials(
    monkeypatch: pytest.MonkeyPatch, minted: list[str]
):
    monkeypatch.setenv("FHIR_MCP_URL", CLOUD_RUN_URL)
    monkeypatch.setenv("FHIR_MCP_TOKEN", "shared-token")
    monkeypatch.delenv("FHIR_MCP_AUDIENCE", raising=False)

    headers = fhir_source.mcp_http_headers()

    # The ID token must not land in Authorization: that header carries the
    # server's own token, and Cloud Run only inspects the other one.
    assert headers == {
        "Authorization": "Bearer shared-token",
        "X-Serverless-Authorization": f"Bearer id-token-for-{CLOUD_RUN_ORIGIN}",
    }
    assert minted == [CLOUD_RUN_ORIGIN]


def test_id_token_is_reused_until_it_nears_expiry(
    monkeypatch: pytest.MonkeyPatch, minted: list[str]
):
    monkeypatch.setenv("FHIR_MCP_URL", CLOUD_RUN_URL)
    monkeypatch.delenv("FHIR_MCP_AUDIENCE", raising=False)

    fhir_source.mcp_http_headers()
    fhir_source.mcp_http_headers()

    assert minted == [CLOUD_RUN_ORIGIN]


def test_expired_cache_entry_is_reminted(
    monkeypatch: pytest.MonkeyPatch, minted: list[str]
):
    monkeypatch.setenv("FHIR_MCP_URL", CLOUD_RUN_URL)
    monkeypatch.delenv("FHIR_MCP_AUDIENCE", raising=False)

    fhir_source.mcp_http_headers()
    token, _ = fhir_source._id_token_cache[CLOUD_RUN_ORIGIN]
    fhir_source._id_token_cache[CLOUD_RUN_ORIGIN] = (token, 0.0)

    fhir_source.mcp_http_headers()

    assert minted == [CLOUD_RUN_ORIGIN, CLOUD_RUN_ORIGIN]


def test_minting_failure_is_reported_as_unavailable(
    monkeypatch: pytest.MonkeyPatch,
):
    monkeypatch.setenv("FHIR_MCP_URL", CLOUD_RUN_URL)
    monkeypatch.delenv("FHIR_MCP_AUDIENCE", raising=False)

    def explode(audience: str) -> str:
        raise RuntimeError("no service identity available")

    monkeypatch.setattr(fhir_source, "_mint_id_token", explode)

    # Failing closed matters: a silent fallback would send a request with no
    # ID token and surface as an opaque 403 from Cloud Run.
    with pytest.raises(fhir_source.FhirUnavailableError, match="ID token"):
        fhir_source.mcp_http_headers()
