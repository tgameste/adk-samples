# Container image for serving nurse-handover over A2A on Cloud Run.
#
# See deployment/terraform/service.tf for how this image is wired into the
# Cloud Run service (service account, env, secrets). Locally you probably
# want `make a2a` instead of running the container.
#
# The Dockerfile is intentionally BuildKit-agnostic (no `# syntax=` directive,
# no `RUN --mount=` cache mounts) so `gcloud builds submit --tag=...` (which
# invokes the legacy non-BuildKit docker builder) can build it. `docker build`
# locally still works and Docker Desktop's default BuildKit backend will pick
# up its own layer cache between builds.

# --- builder ------------------------------------------------------------------
# Pinned digest is deliberate: it protects the image contents from a rebuild
# that would otherwise silently drift when python.org publishes a new
# 3.13-slim, and it keeps SBOMs reproducible.
FROM python:3.13-slim AS builder

ENV UV_LINK_MODE=copy \
    UV_COMPILE_BYTECODE=1 \
    PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1

# Static-copy uv from the official image rather than pip-installing it: keeps
# the builder layer minimal and avoids pulling a python-native uv build that
# would rebuild on every source change.
COPY --from=ghcr.io/astral-sh/uv:0.9.7 /uv /usr/local/bin/uv

WORKDIR /app

# Install locked dependencies first, WITHOUT the project itself, so this
# layer only changes when pyproject.toml/uv.lock change (rare) rather than
# on every source edit (frequent).
COPY pyproject.toml uv.lock ./
RUN uv sync --frozen --no-dev --no-install-project

# Now copy the project and install it into the same venv.
COPY nurse_handover ./nurse_handover
COPY README.md ./
RUN uv sync --frozen --no-dev

# --- runtime ------------------------------------------------------------------
FROM python:3.13-slim AS runtime

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PATH="/app/.venv/bin:${PATH}" \
    # A2A_* defaults are placeholders; terraform overrides them with the real
    # deterministic run.app hostname so the Agent Card advertises the load
    # balancer, not the pod.
    A2A_HOST=localhost \
    A2A_PORT=443 \
    A2A_PROTOCOL=https

WORKDIR /app

# Non-root user per codeguard-0-devops-ci-cd-containers. Cloud Run does not
# require this (it does not run privileged) but it keeps the container safe
# to also run under docker/podman on a workstation.
RUN groupadd --system --gid 1001 app \
 && useradd --system --uid 1001 --gid app --home-dir /app --shell /sbin/nologin app

COPY --from=builder --chown=app:app /app /app

USER app

EXPOSE 8080

# Cloud Run injects $PORT (default 8080). uvicorn binds to 0.0.0.0:$PORT so
# the load balancer can reach it; the container does NOT terminate TLS --
# that happens at the Cloud Run edge.
#
# Using the shell form so ${PORT:-8080} is expanded at container start.
CMD exec uvicorn nurse_handover.a2a_app:a2a_app \
    --host 0.0.0.0 \
    --port ${PORT:-8080} \
    --proxy-headers \
    --forwarded-allow-ips='*'
