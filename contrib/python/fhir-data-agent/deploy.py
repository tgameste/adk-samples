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

"""Deploy or update the FHIR Data Agent reasoning engine.

Pass ``--engine-id`` to update an existing engine in place, keeping its
resource ID (and therefore its URN); omit it to create a new one. Agent Engine
resources are regional and cannot be moved.

    uv run python deploy.py                       # create
    uv run python deploy.py --engine-id 12345     # update in place

The runtime service account needs `roles/geminidataanalytics.dataAgentUser`
(to call the remote agent) and `roles/bigquery.jobUser` plus read access on the
`synth_healthcare` dataset, since the remote agent runs queries as the caller.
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
    f"fhir-data-agent-sa@{PROJECT}.iam.gserviceaccount.com",
)
STAGING_BUCKET = os.getenv("STAGING_BUCKET", f"gs://{PROJECT}-agent-engine-v16")

# The Conversational Analytics agent lives in the multi-region `us`, not in
# REGION, so this is not derived from the deployment region.
FHIR_DATA_AGENT_URL = os.getenv(
    "FHIR_DATA_AGENT_URL",
    "https://geminidataanalytics.us.rep.googleapis.com/v1beta/a2a"
    "/projects/mktg-vdc-poc-r83n/locations/us"
    "/dataAgents/agent_eb1786f7-99d2-42ae-9022-f39ebb6fe19c",
)


def build_config() -> dict:
    return {
        "display_name": "FHIR Data Agent",
        "description": (
            "Answers natural-language questions about FHIR healthcare data "
            "in BigQuery, returning the generated SQL and BigQuery job id "
            "alongside every result."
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
            "GOOGLE_API_USE_MTLS_ENDPOINT": "never",
            "FHIR_DATA_AGENT_URL": FHIR_DATA_AGENT_URL,
        },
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
