# Nurse Handover Agent

## Overview

The Nurse Handover Agent is a generative AI-powered tool designed to streamline the critical process of shift handovers in a clinical setting. By automatically processing detailed, raw medical logs, it generates concise, structured, and informative handover summaries in the standardized ISBAR (Identification, Situation, Background, Assessment, Recommendation) format. This reduces the risk of miscommunication, saves valuable time for nursing staff, and ultimately enhances patient safety.

## Features

| Feature              | Description                                                                                                                                                                                                                                                                           |
| :------------------- | :------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------ |
| **Interaction Type** | Conversational                                                                                                                                                                                                                                                                        |
| **Complexity**       | Intermediate                                                                                                                                                                                                                                                                          |
| **Agent Type**       | Single Agent                                                                                                                                                                                                                                    |
| **Vertical**         | Healthcare                                                                                                                                                                                                                                                                            |
| **Key Features**     | **Tools**: `list_available_shifts`, `list_patients`, `generate_shift_endorsement`.<br>**Data Management**: Reads patient medical records from local text files.<br>**LLM Processing**: Utilizes multiple Gemini model calls to intelligently segment, analyze, and summarize raw medical data into the ISBAR format. |

### Example Interaction

A typical conversation with the agent looks like this:

**User:** `Hi!`

**Assistant:** `Hello! I'm your nurse shift handover assistant. My purpose is to help streamline your shift handover process by automatically generating comprehensive reports. I can generate a shift endorsement for patient MHID123456789 for the shift that started on 2024-06-07T07:30:00 and ended on 2024-06-07T19:30:00. Would you like me to go ahead and generate the report for you?`

**User:** `Yes, please!`

**Assistant:** `I have stored the following artifacts: (1) raw patient input file at MHID123456789-1717763400-1717806600-raw-inputs.txt (2) the endorsement report at MHID123456789-1717763400-1717806600-endorsement.md.`

## Architecture

The agent operates in a clear, multi-step process:

1.  **Initialization**: When the agent starts, it loads a predefined state including available patients and shifts from the `initialize_state` function in `nurse_handover/agent.py`.
2.  **User Interaction**: The agent converses with the user to confirm the patient and shift for which a handover report is needed.
3.  **Data Retrieval & Processing**: The `generate_shift_endorsement` tool reads the corresponding raw patient data from a local text file in the `nurse_handover/data/` directory.
4.  **Summarization with Gemini**: The `Summarizer` class in `nurse_handover/summary.py` orchestrates a series of calls to the Gemini model. It breaks down the summarization task into smaller, manageable chunks based on the ISBAR format, using specific prompts and configurations for each section (e.g., `id_and_background_template.txt`, `situation_template.txt`).
5.  **Report Generation**: The final, structured ISBAR report is assembled from the model's responses and saved as a Markdown file.

![Architecture Diagram](agent_pattern.webp)

## Setup and Running

### Prerequisites

*   Python 3.11+
*   [uv](https://docs.astral.sh/uv/getting-started/installation/) package manager
*   A Google Cloud project with the Vertex AI API enabled, or a Gemini API key.

### Installation

1.  **Clone the repository.**
2.  **Install dependencies:**
    ```bash
    make install
    ```
3.  **Configure Environment Variables:**
    Create a `.env` file in the `python/agents/nurse-handover` directory (you can copy `.env.example` as a starting point) and populate it with your Google Cloud credentials.

    *   **For Vertex AI (Recommended):**
        ```env
        GOOGLE_CLOUD_PROJECT=your-gcp-project-id
        GOOGLE_CLOUD_LOCATION=your-gcp-region
        GOOGLE_GENAI_USE_VERTEXAI=true
        ```
    *   **For Gemini API Key:**
        ```env
        GOOGLE_API_KEY=your-api-key
        GOOGLE_GENAI_USE_VERTEXAI=false
        ```

### Running the Agent

You can interact with the agent using the ADK CLI or a web interface.

*   **Run with the ADK CLI:**
    ```bash
    make cli
    ```
*   **Run with the ADK Web UI:**
    ```bash
    make web
    ```
    This will start a local web server, and you can interact with the agent in your browser.
*   **Run as an A2A server** (so other agents can discover and call this one over the [Agent2Agent](https://google.github.io/adk-docs/a2a/) protocol):
    ```bash
    make a2a
    ```
    `nurse_handover/a2a_app.py` wraps `root_agent` with ADK's `to_a2a()` utility. The Starlette ASGI app is served by uvicorn on `http://127.0.0.1:8000` by default, and publishes the auto-generated Agent Card at [`/.well-known/agent-card.json`](http://127.0.0.1:8000/.well-known/agent-card.json). No agent behaviour changes — same LLM, same tools, same pre-write "restate and confirm" contract — only the transport does.

    `A2A_HOST`, `A2A_PORT`, and `A2A_PROTOCOL` control the URL baked into the card (see [`.env.example`](./.env.example)). Override `A2A_BIND_HOST` / `A2A_BIND_PORT` on the `make a2a` command line to change where uvicorn actually listens.

## Customization

This agent is designed to be a starting point. You can extend its functionality to fit your specific needs.

### Adding New Patient Data

Currently, the agent loads patient data from flat files. To add a new patient:

1.  **Create a Text File**: Add a new `.txt` file in the `python/agents/nurse-handover/nurse_handover/data/` directory. The filename must be the patient's ID (e.g., `MHID987654321.txt`).
2.  **Update Agent State**: Open `python/agents/nurse-handover/nurse_handover/agent.py` and add the new patient ID to the `patients` list within the `initialize_state` function.

    ```python
    def initialize_state(callback_context: CallbackContext) -> None:
        # ... (existing code)
        callback_context.state["patients"] = ["MHID123456789", "MHID987654321"] # Add new patient ID here
        # ... (existing code)
    ```

### Connecting to Real-time Data Sources

To make this agent production-ready, you can modify it to pull data from cloud-based sources like Google Cloud Storage (GCS) and BigQuery.

#### **1. Fetching Patient Files from Google Cloud Storage (GCS)**

Instead of reading files from a local directory, you can adapt the agent to fetch them from a GCS bucket.

**Modification Point**: `nurse_handover/tools.py` within the `generate_shift_endorsement` function.

**Steps**:

1.  Import the GCS client: `from google.cloud import storage`
2.  Initialize the client: `storage_client = storage.Client()`
3.  Replace the local file read logic with GCS blob download logic.

    ```python
    # In generate_shift_endorsement function in tools.py

    # Replace this:
    # patient_file = PATIENT_FILE_DIR / f"{patient}.txt"
    # document_text = patient_file.read_text()

    # With this:
    bucket_name = "your-gcs-bucket-name"
    blob_name = f"patient-data/{patient}.txt"
    bucket = storage_client.bucket(bucket_name)
    blob = bucket.blob(blob_name)
    document_text = blob.download_as_text()

    # The rest of the function can then use the `document_text` variable
    ```

#### **2. Fetching Patient & Shift Data from BigQuery**

For a truly dynamic system, patient lists, shifts, and medical records can be queried directly from BigQuery.

**Modification Points**:

*   `nurse_handover/agent.py`: Remove hardcoded state in `initialize_state`.
*   `nurse_handover/tools.py`: Update `list_patients`, `list_available_shifts`, and `generate_shift_endorsement` to query BigQuery.

**Steps**:

1.  **Update `list_patients` and `list_available_shifts`**:
    *   In `tools.py`, use the `google-cloud-bigquery` client to run queries against your database to fetch active patients and available shifts for a given nurse.
    *   This removes the need for hardcoded data in `agent.py`.

    ```python
    # Example for list_patients in tools.py
    from google.cloud import bigquery
    client = bigquery.Client()

    def list_patients(tool_context: ToolContext) -> dict[str, Any]:
        # Query BigQuery for a list of all active patients.
        query = f"""
            SELECT patient_id
            FROM `your-project.your_dataset.patients`
            WHERE is_active = TRUE
        """
        query_job = client.query(query)
        patients = [row.patient_id for row in query_job]
        return {"success": "Patients found.", "patients": patients}
    ```

2.  **Update `generate_shift_endorsement`**:
    *   Instead of reading a single text file, this function would query BigQuery for all relevant medical log entries for the given `patient` and `shift` time range.
    *   The collected rows can be concatenated into a single string, which then serves as the input document for the `Summarizer`.

## Evaluation

Unit tests lock the chart walk without FHIR. `agents-cli` grades the same
walk on a live agent. See [`tests/STRATEGY.md`](./tests/STRATEGY.md) for
the layer split and the six-case dataset.

```bash
make test
```

That suite checks instruction contracts, maternal disclosure parsing, and
that `tests/eval/datasets/basic-dataset.json` stays aligned with
`cites_handover_control_plane`. It does **not** score live CarePlan
correctness. The optional HealthBench emergency slice is
`make eval-healthbench` (see Layer 3 in the strategy).

To grade the agent with the Knowledge Catalog-style harness
(`tool_use_quality`, `hallucination`, `cites_handover_control_plane`),
run against the Cloud Run ADK service (FHIR MCP is configured there):

```bash
export GOOGLE_CLOUD_PROJECT=mktg-vdc-poc-r83n
make eval
```

Service:
`https://nurse-handover-689632009240.us-central1.run.app`. Runtime
identity: `nurse-handover-agent@mktg-vdc-poc-r83n.iam.gserviceaccount.com`.
FHIR: `https://langcare-mcp-fhir-689632009240.us-west2.run.app/mcp`.
Redeploy with `make deploy-adk`. Local-only loop: `make api_server` then
`make eval-local`. Artifacts land in `artifacts/` (gitignored).

## Deployment

For production use, you can deploy this agent using the [Agent Starter Pack](https://goo.gle/agent-starter-pack), which provides automated CI/CD deployment scripts for services like Google Cloud Run.

```bash
# Install the starter pack and create a new project from this sample
uvx agent-starter-pack create my-nurse-handover -a adk@nurse-handover
```

### A2A on Cloud Run

Exposes the same `root_agent` over the [Agent2Agent (A2A)](https://google.github.io/adk-docs/a2a/) protocol as a Cloud Run service, so other agents can discover it and drive it as a peer. Everything lives under [`deployment/terraform/`](./deployment/terraform/) and the sibling [`Dockerfile`](./Dockerfile).

The Artifact Registry repo the image pushes into is created by the same terraform module, so a first-time deploy is a four-step bootstrap; subsequent rollouts are two steps (rebuild + re-apply). Full details in the [terraform README](./deployment/terraform/README.md); short version:

```bash
PROJECT_ID=<your project>
REGION=us-central1
IMAGE_URL="${REGION}-docker.pkg.dev/${PROJECT_ID}/nurse-handover/nurse-handover-a2a:$(date +%Y%m%d-%H%M%S)"

# 1. Fill in vars/env.tfvars (image = "${IMAGE_URL}" is fine even before the push)
cp deployment/terraform/vars/env.tfvars.example \
   deployment/terraform/vars/env.tfvars
$EDITOR deployment/terraform/vars/env.tfvars

# 2. Bootstrap: create JUST the APIs and Artifact Registry repo so the next step
#    has a repo to push into.
(cd deployment/terraform && terraform init && terraform apply \
   -var-file=vars/env.tfvars \
   -target=google_project_service.required \
   -target=google_artifact_registry_repository.images)

# 3. Build & push the container image (needs the AR repo from step 2).
gcloud builds submit --project="${PROJECT_ID}" --region="${REGION}" \
  --tag="${IMAGE_URL}" .

# 4. Full apply: runtime SA, IAM, and the Cloud Run service pointing at the image.
(cd deployment/terraform && terraform apply -var-file=vars/env.tfvars)
```

Confirm the deploy landed:

```bash
curl -H "Authorization: Bearer $(gcloud auth print-identity-token)" \
  "$(cd deployment/terraform && terraform output -raw agent_card_url)" | jq .
```

Points worth being deliberate about before pointing this at real charts:

- **No anonymous access.** `invoker_principals` is empty by default and the module refuses `allUsers`. The A2A endpoint drives the same FHIR-writing agent, so unauthenticated invocation would hand the write surface to the internet.
- **Cold start does one `list_tools` roundtrip.** The auto-generated Agent Card includes the FHIR tools, so the first startup after a revision reaches out to the langcare MCP once. The Cloud Run startup probe is dimensioned for it (~2 min max).
- **Attribution.** Writes are attributed to the runtime SA (`nurse-handover-a2a-run@…`), not the calling agent.
- **A2A is experimental in ADK.** `to_a2a()` emits `[EXPERIMENTAL]` warnings and the wrapper API can move between ADK releases.
