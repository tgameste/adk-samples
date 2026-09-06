#!/usr/bin/env bash
# Provision the dedicated service account for the CarePlan Agent in us-central1.
# Replaces the default Agent Engine service agent that the us-west1 deployment ran as.
set -uo pipefail

PROJECT="mktg-vdc-poc-r83n"
PROJECT_NUM="689632009240"
REGION="us-central1"
SA_ID="careplan-agent-sa"
SA="${SA_ID}@${PROJECT}.iam.gserviceaccount.com"
FHIR_TOKEN_SECRET="langcare-mcp-auth-token"

echo "### create service account"
gcloud iam service-accounts create "$SA_ID" \
  --project "$PROJECT" \
  --display-name "CarePlan Agent (us-central1)" \
  --description "Dedicated identity for the CarePlan Agent reasoning engine" 2>&1 \
  | grep -v "^$" || true

echo
echo "### project-level roles"
for ROLE in \
  roles/aiplatform.user \
  roles/logging.logWriter \
  roles/cloudtrace.agent \
  roles/serviceusage.serviceUsageConsumer \
  roles/storage.objectUser
do
  echo "--- $ROLE"
  gcloud projects add-iam-policy-binding "$PROJECT" \
    --member "serviceAccount:${SA}" \
    --role "$ROLE" \
    --condition=None \
    --quiet >/dev/null 2>&1 && echo "    granted" || echo "    FAILED"
done

echo
echo "### run.invoker on dir-mcp (AGNTCY Directory MCP), resource-scoped"
gcloud run services add-iam-policy-binding dir-mcp \
  --project "$PROJECT" \
  --region "$REGION" \
  --member "serviceAccount:${SA}" \
  --role roles/run.invoker \
  --quiet >/dev/null 2>&1 && echo "    granted" || echo "    FAILED (check dir-mcp region)"

echo
echo "### run.invoker on langcare-mcp-fhir (FHIR grounding), resource-scoped"
# The langcare FHIR MCP lives in us-west2, not $REGION. Without this the
# grounding agent starts cleanly and then gets 403 at call time.
gcloud run services add-iam-policy-binding langcare-mcp-fhir \
  --project "$PROJECT" \
  --region us-west2 \
  --member "serviceAccount:${SA}" \
  --role roles/run.invoker \
  --quiet >/dev/null 2>&1 && echo "    granted" || echo "    FAILED"

echo
echo "### read the langcare MCP bearer token from Secret Manager"
# deploy.py binds FHIR_MCP_TOKEN to this secret rather than passing the value,
# so the token never appears in the engine config or in source control.
gcloud secrets add-iam-policy-binding "$FHIR_TOKEN_SECRET" \
  --project "$PROJECT" \
  --member "serviceAccount:${SA}" \
  --role roles/secretmanager.secretAccessor \
  --quiet >/dev/null 2>&1 && echo "    granted" || echo "    FAILED"

echo
echo "### let the Agent Engine service agent impersonate this SA"
gcloud iam service-accounts add-iam-policy-binding "$SA" \
  --project "$PROJECT" \
  --member "serviceAccount:service-${PROJECT_NUM}@gcp-sa-aiplatform-re.iam.gserviceaccount.com" \
  --role roles/iam.serviceAccountTokenCreator \
  --quiet >/dev/null 2>&1 && echo "    granted" || echo "    FAILED"

echo
echo "### done: ${SA}"
