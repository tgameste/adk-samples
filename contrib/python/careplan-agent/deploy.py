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

"""Deploy or update the CarePlan Agent reasoning engine.

Runs as the dedicated ``careplan-agent-sa`` service account rather than the
default Agent Engine service agent, and pins ``VERTEX_SESSION_ENDPOINT`` to the
deployment region so sessions are written in-region.

Pass ``--engine-id`` to update an existing engine in place, keeping its
resource ID (and therefore its URN); omit it to create a new one. Agent Engine
resources are regional and cannot be moved — relocating means creating in the
new region and deleting the old engine.

    uv run python deploy.py                       # create
    uv run python deploy.py --engine-id 12345     # update in place
"""

import argparse
import logging
import os

import vertexai

logging.basicConfig(
    level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s"
)

PROJECT = os.getenv("GOOGLE_CLOUD_PROJECT", "mktg-vdc-poc-r83n")
PROJECT_NUMBER = os.getenv("GOOGLE_CLOUD_PROJECT_NUMBER", "689632009240")
REGION = os.getenv("GOOGLE_CLOUD_LOCATION", "us-central1")
SERVICE_ACCOUNT = os.getenv(
    "AGENT_SERVICE_ACCOUNT",
    f"careplan-agent-sa@{PROJECT}.iam.gserviceaccount.com",
)
STAGING_BUCKET = os.getenv("STAGING_BUCKET", f"gs://{PROJECT}-agent-engine-v16")

# The langcare FHIR MCP service is deployed in us-west2 and is not co-located
# with the reasoning engine, so this is not derived from REGION.
FHIR_MCP_URL = os.getenv(
    "FHIR_MCP_URL",
    "https://langcare-mcp-fhir-689632009240.us-west2.run.app/mcp",
)
FHIR_TOKEN_SECRET = os.getenv("FHIR_TOKEN_SECRET", "langcare-mcp-auth-token")
SKILL_REGISTRY_LOCATION = os.getenv("SKILL_REGISTRY_LOCATION", "us-central1")


def build_config() -> dict:
    return {
        "display_name": "CarePlan Agent",
        "description": (
            "CarePlan orchestration agent that recruits specialized agents "
            "from the GCP Agent Registry and the AGNTCY Directory."
        ),
        "agent_framework": "google-adk",
        "staging_bucket": STAGING_BUCKET,
        "service_account": SERVICE_ACCOUNT,
        "source_packages": ["main.py", "app", "requirements.txt"],
        "requirements_file": "requirements.txt",
        "entrypoint_module": "main",
        "entrypoint_object": "app",
        "python_version": "3.12",
        # The ADK app serves its own HTTP surface, so no class methods are
        # projected onto the engine.
        "class_methods": [],
        "agent_server_mode": "STABLE",
        "env_vars": {
            "GOOGLE_CLOUD_AGENT_ENGINE_ENABLE_TELEMETRY": "true",
            "OTEL_INSTRUMENTATION_GENAI_CAPTURE_MESSAGE_CONTENT": "true",
            "VERTEX_SESSION_ENDPOINT": f"https://{REGION}-aiplatform.googleapis.com/",
            "GOOGLE_API_PREVENT_AGENT_TOKEN_SHARING_FOR_GCP_SERVICES": "false",
            "GOOGLE_API_USE_MTLS_ENDPOINT": "never",
            # The langcare FHIR MCP is in us-west2 regardless of REGION.
            "FHIR_MCP_URL": FHIR_MCP_URL,
            # A dict value is converted to a SecretRef, so the token is
            # resolved by the runtime and never stored in the engine
            # config. Requires roles/secretmanager.secretAccessor on the
            # runtime service account (granted by setup_sa.sh).
            "FHIR_MCP_TOKEN": {
                "secret": FHIR_TOKEN_SECRET,
                "version": "latest",
            },
            # FHIR_MCP_IMPERSONATE_SA is deliberately unset. It exists for
            # local development on user credentials; in the runtime the
            # attached service account mints its own ID token directly.
            "SKILL_REGISTRY_LOCATION": SKILL_REGISTRY_LOCATION,
        },
        "context_spec": {"memory_bank_config": {"generation_config": {}}},
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--engine-id",
        help="Update this existing reasoning engine instead of creating one.",
    )
    args = parser.parse_args()

    client = vertexai.Client(project=PROJECT, location=REGION)
    config = build_config()

    if args.engine_id:
        name = (
            f"projects/{PROJECT_NUMBER}/locations/{REGION}"
            f"/reasoningEngines/{args.engine_id}"
        )
        engine = client.agent_engines.update(name=name, config=config)
    else:
        engine = client.agent_engines.create(config=config)

    resource = engine.api_resource.name
    engine_id = resource.split("/")[-1]
    print()
    print("resource :", resource)
    print(
        "urn      :",
        f"urn:agent:projects-{PROJECT_NUMBER}:projects:{PROJECT_NUMBER}"
        f":locations:{REGION}:aiplatform:reasoningEngines:{engine_id}",
    )


if __name__ == "__main__":
    main()
