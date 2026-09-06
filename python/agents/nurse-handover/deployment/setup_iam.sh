#!/usr/bin/env bash
#
# One-time IAM and staging setup for deploying nurse-handover to Agent Engine.
#
# Idempotent: safe to re-run. Creates the runtime service account, a dedicated
# staging bucket, and the narrowest grants that let the deployed agent reach the
# langcare FHIR MCP server.
#
# Usage: ./deployment/setup_iam.sh

set -euo pipefail

PROJECT_ID="${PROJECT_ID:-mktg-vdc-poc-r83n}"

# Agent Engine is not offered in every Vertex region -- us-west2, where the MCP
# server runs, rejects creation with FailedPrecondition. Note that listing
# agents there succeeds, so only an actual deploy reveals this. The agent calls
# the MCP server over HTTPS, so being in different regions is fine.
REGION="${REGION:-us-central1}"

# The agent's own runtime identity. Agent Engine otherwise falls back to the
# project's shared Reasoning Engine service agent, which every agent engine in
# the project runs as -- so granting that identity access to a PHI FHIR store
# would hand the same access to anything deployed here later.
SA_ID="${SA_ID:-nurse-handover-agent}"

BUCKET="${BUCKET:-${PROJECT_ID}-nurse-handover-staging}"

# The MCP server this agent reads patient data through.
MCP_SERVICE="${MCP_SERVICE:-langcare-mcp-fhir}"
MCP_REGION="${MCP_REGION:-us-west2}"
SECRET_ID="${SECRET_ID:-langcare-mcp-auth-token}"

SA="${SA_ID}@${PROJECT_ID}.iam.gserviceaccount.com"
PROJECT_NUMBER="$(gcloud projects describe "$PROJECT_ID" \
  --format='value(projectNumber)')"

# Agent Engine injects secret-valued env vars using this Google-managed
# identity, so it needs to read the secret even though the agent itself runs as
# the custom account above.
RE_AGENT="service-${PROJECT_NUMBER}@gcp-sa-aiplatform-re.iam.gserviceaccount.com"

# resourcemanager.projects.get is required of the runtime identity. roles/viewer
# grants it, but also grants project-wide read over a project holding PHI, so a
# single-permission role is used instead.
ROLE_ID="${ROLE_ID:-nurseHandoverAgentRuntime}"

log() { echo; echo "--- $* ---"; }

log "Runtime service account"
if gcloud iam service-accounts describe "$SA" --project="$PROJECT_ID" \
  >/dev/null 2>&1; then
  echo "exists: $SA"
else
  gcloud iam service-accounts create "$SA_ID" \
    --project="$PROJECT_ID" \
    --display-name="nurse-handover Agent Engine runtime" \
    --description="Runs the nurse-handover agent; reads FHIR via ${MCP_SERVICE}"
  echo "created: $SA"
fi

log "Minimal project-get role"
if gcloud iam roles describe "$ROLE_ID" --project="$PROJECT_ID" \
  >/dev/null 2>&1; then
  echo "exists: $ROLE_ID"
else
  gcloud iam roles create "$ROLE_ID" \
    --project="$PROJECT_ID" \
    --title="nurse-handover agent runtime" \
    --description="Project metadata read required by Agent Engine runtimes" \
    --permissions=resourcemanager.projects.get \
    --stage=GA
  echo "created: $ROLE_ID"
fi

log "Project-level grants"
for role in "roles/aiplatform.user" "projects/${PROJECT_ID}/roles/${ROLE_ID}"; do
  gcloud projects add-iam-policy-binding "$PROJECT_ID" \
    --member="serviceAccount:${SA}" \
    --role="$role" \
    --condition=None --quiet >/dev/null
  echo "granted: $role"
done

log "Staging bucket"
if gcloud storage buckets describe "gs://${BUCKET}" --project="$PROJECT_ID" \
  >/dev/null 2>&1; then
  echo "exists: gs://${BUCKET}"
else
  # Uniform access keeps object ACLs out of the picture, so the IAM grant below
  # is the only thing deciding who can read the packaged agent.
  gcloud storage buckets create "gs://${BUCKET}" \
    --project="$PROJECT_ID" \
    --location="$REGION" \
    --uniform-bucket-level-access
  echo "created: gs://${BUCKET}"
fi

# Scoped to this bucket rather than the project: the runtime only needs to read
# back its own packaged source.
gcloud storage buckets add-iam-policy-binding "gs://${BUCKET}" \
  --member="serviceAccount:${SA}" \
  --role="roles/storage.objectViewer" \
  --quiet >/dev/null
echo "granted: roles/storage.objectViewer on gs://${BUCKET}"

log "Secret access for the MCP server's own token"
for member in "$SA" "$RE_AGENT"; do
  gcloud secrets add-iam-policy-binding "$SECRET_ID" \
    --project="$PROJECT_ID" \
    --member="serviceAccount:${member}" \
    --role="roles/secretmanager.secretAccessor" \
    --condition=None --quiet >/dev/null
  echo "granted: secretAccessor to ${member}"
done

log "Invoke rights on the MCP server"
# The shared service agent is included because Agent Engine in this project
# rejects a custom runtime identity: creation fails with "permission to act as
# service_account" even with iam.serviceAccountUser granted to the deployer and
# to both Vertex service agents. Until that is resolved the agent runs as the
# shared agent, so that identity is what actually calls the MCP server.
# Consequence worth tracking: any other agent engine deployed in this project
# inherits this access.
for member in "$SA" "$RE_AGENT"; do
  gcloud run services add-iam-policy-binding "$MCP_SERVICE" \
    --project="$PROJECT_ID" \
    --region="$MCP_REGION" \
    --member="serviceAccount:${member}" \
    --role="roles/run.invoker" \
    --condition=None --quiet >/dev/null
  echo "granted: roles/run.invoker on ${MCP_SERVICE} to ${member}"
done

log "Rights to attach this identity to the agent"
# The deployer needs actAs to submit an engine that runs as this account, and
# the Vertex service agents need it to actually run the engine as that account.
# Granting only the deployer fails at create time with InvalidArgument.
DEPLOYER="$(gcloud config get-value account 2>/dev/null)"
AI_AGENT="service-${PROJECT_NUMBER}@gcp-sa-aiplatform.iam.gserviceaccount.com"

for member in "user:${DEPLOYER}" "serviceAccount:${RE_AGENT}" \
  "serviceAccount:${AI_AGENT}"; do
  gcloud iam service-accounts add-iam-policy-binding "$SA" \
    --project="$PROJECT_ID" \
    --member="$member" \
    --role="roles/iam.serviceAccountUser" \
    --condition=None --quiet >/dev/null
  echo "granted: serviceAccountUser to ${member}"
done

cat <<EOF

--- Ready ---
Runtime SA     : ${SA}
Staging bucket : gs://${BUCKET}
Region         : ${REGION}

Deploy with:
  GOOGLE_CLOUD_PROJECT=${PROJECT_ID} \\
  GOOGLE_CLOUD_LOCATION=${REGION} \\
  GOOGLE_CLOUD_STORAGE_BUCKET=${BUCKET} \\
  uv run python deployment/deploy.py --create
EOF
