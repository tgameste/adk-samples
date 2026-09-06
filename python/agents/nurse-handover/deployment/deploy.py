# Copyright 2026 Google LLC
#
# Licensed under the Apache License, Version 2.0 (the "License");
# you may not use this file except in compliance with the License.
# You may obtain a copy of the License at
#
#     http://www.apache.org/licenses/LICENSE-2.0
#
# Unless required by applicable law or agreed to in writing, software
# distributed under the License is distributed on an "AS IS" BASIS,
# WITHOUT WARRANTIES OR CONDITIONS OF ANY KIND, either express or implied.
# See the License for the specific language governing permissions and
# limitations under the License.

"""Deploy the nurse-handover agent to Vertex AI Agent Engine.

Run deployment/setup_iam.sh first; it provisions the runtime service account,
the staging bucket, and the grants this script assumes.
"""

import argparse
import contextlib
import os
import pathlib
import shutil
import tempfile
from collections.abc import Iterator

import vertexai
from dotenv import load_dotenv
from google.cloud.aiplatform_v1.types import SecretRef
from vertexai import agent_engines
from vertexai.preview.reasoning_engines import AdkApp

PACKAGE_DIR = pathlib.Path(__file__).resolve().parent.parent / "nurse_handover"

# The MCP server's own bearer token. Passed by reference so the value stays in
# Secret Manager and never reaches this repo, the staging bucket, or the agent's
# deployment config.
TOKEN_SECRET_ID = "langcare-mcp-auth-token"

# Local state that lives inside the package directory but must not be uploaded.
# .adk/ holds the dev session database, which accumulates patient records from
# local runs; __pycache__ is rebuilt on the server anyway.
EXCLUDE_FROM_PACKAGE = shutil.ignore_patterns(
    ".adk", "__pycache__", "*.pyc", ".DS_Store"
)

# Pinned rather than lower-bounded. google-adk exposes McpToolset from
# google.adk.tools.mcp_tool only if importing mcp succeeds, and swallows the
# failure otherwise -- so a resolution mismatch here does not fail the install,
# it fails much later when the runtime unpickles the agent and cannot find
# McpToolset. These are the versions the agent is verified against locally.
REQUIREMENTS = [
    "google-adk==1.34.0",
    "mcp==1.27.1",
    "google-genai==1.75.0",
    "google-auth==2.53.0",
    "pyyaml==6.0.3",
    "google-cloud-aiplatform[agent_engines]==1.153.1",
    "pydantic==2.13.4",
]


@contextlib.contextmanager
def staged_package() -> Iterator[str]:
    """Yield an importable relative path to a cleaned copy of the package.

    Agent Engine preserves the relative path of each entry in extra_packages, so
    an absolute path lands somewhere the runtime cannot import and startup fails
    with ModuleNotFoundError. Working from inside the staging directory keeps the
    path a bare package name while still excluding local dev state.
    """

    original_cwd = pathlib.Path.cwd()
    with tempfile.TemporaryDirectory() as tmp:
        shutil.copytree(
            PACKAGE_DIR,
            pathlib.Path(tmp) / PACKAGE_DIR.name,
            ignore=EXCLUDE_FROM_PACKAGE,
        )
        os.chdir(tmp)
        try:
            yield PACKAGE_DIR.name
        finally:
            os.chdir(original_cwd)


def runtime_env() -> dict[str, str | SecretRef]:
    """Build the deployed agent's environment.

    FHIR_MCP_IMPERSONATE_SA is deliberately absent: impersonation exists only so
    a developer's user credentials can borrow a service identity. The deployed
    agent already has one and mints its own ID token.
    """

    fhir_mcp_url = os.environ.get("FHIR_MCP_URL")
    if not fhir_mcp_url:
        raise SystemExit(
            "FHIR_MCP_URL is not set. Without it the deployed agent would "
            "silently fall back to the bundled offline sample record."
        )

    return {
        # The agent module defaults this to "global" via setdefault, but Agent
        # Engine injects its own region first, which would quietly reroute model
        # calls. Setting it explicitly keeps deployed and local behaviour equal.
        "GOOGLE_CLOUD_LOCATION": "global",
        "GOOGLE_GENAI_USE_VERTEXAI": "True",
        "AGENT_MODEL_NAME": os.environ.get(
            "AGENT_MODEL_NAME", "gemini-3.5-flash"
        ),
        "SECTION_MODEL_NAME": os.environ.get(
            "SECTION_MODEL_NAME", "gemini-3.5-flash"
        ),
        "SUMMARY_MODEL_NAME": os.environ.get(
            "SUMMARY_MODEL_NAME", "gemini-3.5-flash"
        ),
        "FHIR_MCP_URL": fhir_mcp_url,
        "FHIR_MCP_TOKEN": SecretRef(secret=TOKEN_SECRET_ID, version="latest"),
    }


def create(service_account: str | None) -> None:
    """Package the agent and create a new Agent Engine deployment.

    A None service_account leaves Agent Engine to use the project's shared
    service agent.
    """

    # Imported here, not at module scope: nurse_handover.agent pins
    # GOOGLE_CLOUD_PROJECT to the Application Default Credentials project at
    # import time. Importing before main() resolves the target project sends the
    # whole deployment into whichever project gcloud happens to point at.
    from nurse_handover.agent import root_agent

    app = AdkApp(agent=root_agent, enable_tracing=True)

    with staged_package() as package_path:
        remote_agent = agent_engines.create(
            app,
            display_name=root_agent.name,
            description=(
                "Generates nurse shift handover and maternal follow-up "
                "documents from a FHIR record."
            ),
            requirements=REQUIREMENTS,
            extra_packages=[package_path],
            env_vars=runtime_env(),
            service_account=service_account,
        )

    print(f"Created: {remote_agent.resource_name}")


def update(resource_id: str, service_account: str | None) -> None:
    """Package the agent and push it to an existing Agent Engine deployment.

    Updates in place so the resource name, Agent Registry entry, and any
    existing sessions/state stay associated with the same reasoning engine
    instead of orphaning it behind a newly created one.
    """

    # See the comment in create(): import after main() has resolved the
    # target project via GOOGLE_CLOUD_PROJECT, not at module scope.
    from nurse_handover.agent import root_agent

    app = AdkApp(agent=root_agent, enable_tracing=True)

    with staged_package() as package_path:
        remote_agent = agent_engines.update(
            resource_id,
            agent_engine=app,
            requirements=REQUIREMENTS,
            extra_packages=[package_path],
            env_vars=runtime_env(),
            service_account=service_account,
        )

    print(f"Updated: {remote_agent.resource_name}")


def delete(resource_id: str) -> None:
    agent_engines.get(resource_id).delete(force=True)
    print(f"Deleted: {resource_id}")


def list_agents() -> None:
    found = list(agent_engines.list())
    if not found:
        print("No deployed agents.")
        return
    for agent in found:
        print(
            f"{agent.name} ({agent.display_name}) created {agent.create_time}"
        )


def main() -> None:
    load_dotenv()

    parser = argparse.ArgumentParser(description=__doc__)
    action = parser.add_mutually_exclusive_group(required=True)
    action.add_argument("--create", action="store_true")
    action.add_argument("--update", metavar="RESOURCE_ID")
    action.add_argument("--list", action="store_true")
    action.add_argument("--delete", metavar="RESOURCE_ID")

    parser.add_argument("--project_id", default=None)
    parser.add_argument("--location", default=None)
    parser.add_argument("--bucket", default=None)
    parser.add_argument(
        "--service_account",
        default=None,
        help="Runtime identity; defaults to AGENT_SERVICE_ACCOUNT.",
    )
    parser.add_argument(
        "--shared_service_agent",
        action="store_true",
        help=(
            "Run as the project's shared Agent Engine service agent instead of "
            "a dedicated identity. Every agent engine in the project shares it, "
            "so its FHIR and secret access is inherited by any deployed later."
        ),
    )
    args = parser.parse_args()

    project_id = args.project_id or os.environ.get("GOOGLE_CLOUD_PROJECT")
    location = args.location or os.environ.get("GOOGLE_CLOUD_AGENT_LOCATION")
    bucket = args.bucket or os.environ.get("GOOGLE_CLOUD_STORAGE_BUCKET")

    missing = [
        name
        for name, value in (
            ("GOOGLE_CLOUD_PROJECT", project_id),
            ("GOOGLE_CLOUD_AGENT_LOCATION", location),
            ("GOOGLE_CLOUD_STORAGE_BUCKET", bucket),
        )
        if not value
    ]
    if missing:
        raise SystemExit(f"Missing required setting(s): {', '.join(missing)}")

    assert project_id and location and bucket

    print(f"project={project_id} location={location} bucket={bucket}")

    # Pinned before the agent module is imported, so its setdefault sees the
    # deployment target rather than the ADC project.
    os.environ["GOOGLE_CLOUD_PROJECT"] = project_id

    vertexai.init(
        project=project_id,
        location=location,
        staging_bucket=f"gs://{bucket}",
    )

    if args.list:
        list_agents()
    elif args.delete:
        delete(args.delete)
    elif args.update:
        service_account = args.service_account or os.environ.get(
            "AGENT_SERVICE_ACCOUNT"
        )
        update(args.update, service_account)
    else:
        if args.shared_service_agent:
            print(
                "Running as the shared Agent Engine service agent; its FHIR "
                "and secret access extends to every agent engine here."
            )
            create(None)
            return

        service_account = args.service_account or os.environ.get(
            "AGENT_SERVICE_ACCOUNT"
        )
        if not service_account:
            raise SystemExit(
                "No runtime service account. Pass --service_account, set "
                "AGENT_SERVICE_ACCOUNT, or opt in explicitly with "
                "--shared_service_agent."
            )
        create(service_account)


if __name__ == "__main__":
    main()
