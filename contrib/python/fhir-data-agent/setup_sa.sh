#!/usr/bin/env bash
# Provision the dedicated service account for the FHIR Data Agent.
#
# The agent itself only calls one remote service, but that service runs its
# BigQuery queries as the *caller*, so this identity needs data access to the
# dataset as well as permission to invoke the data agent. Granting only
# geminidataanalytics.dataAgentUser produces an agent that connects happily and
# then fails on every question.
#
# A missing role here surfaces as a bare `HTTP 500: Internal error encountered`
# from the remote agent, with no hint as to which permission is absent. The
# actual denial is only visible in the audit log, so if this agent starts
# 500ing after an IAM change, look there first:
#
#   gcloud logging read \
#     'protoPayload.authenticationInfo.principalEmail="<sa>"' \
#     --project mktg-vdc-poc-r83n --freshness=30m \
#     --format='value(protoPayload.methodName,protoPayload.status.message)'
set -uo pipefail

PROJECT="mktg-vdc-poc-r83n"
PROJECT_NUM="689632009240"
SA_ID="fhir-data-agent-sa"
SA="${SA_ID}@${PROJECT}.iam.gserviceaccount.com"
STAGING_BUCKET="gs://${PROJECT}-agent-engine-v16"

echo "### create service account"
gcloud iam service-accounts create "$SA_ID" \
  --project "$PROJECT" \
  --display-name "FHIR Data Agent" \
  --description "Dedicated identity for the FHIR Data Agent reasoning engine" \
  2>&1 | grep -v "^$" || true

echo
echo "### project-level roles"
# cloudaicompanion.user is the non-obvious one: Conversational Analytics opens
# a Gemini for Google Cloud "topic" per conversation, so without
# cloudaicompanion.topics.create every question fails even though the agent
# card reads back fine.
#
# bigquery.dataViewer is project-scoped for simplicity. Scoping it to the
# synth_healthcare dataset alone is tighter, but requires a read-modify-write
# of the dataset ACL, which can clobber existing grants if it goes wrong.
for ROLE in \
  roles/aiplatform.user \
  roles/logging.logWriter \
  roles/cloudtrace.agent \
  roles/serviceusage.serviceUsageConsumer \
  roles/geminidataanalytics.dataAgentUser \
  roles/geminidataanalytics.viewer \
  roles/cloudaicompanion.user \
  roles/bigquery.jobUser \
  roles/bigquery.dataViewer
do
  echo "--- $ROLE"
  gcloud projects add-iam-policy-binding "$PROJECT" \
    --member "serviceAccount:${SA}" \
    --role "$ROLE" \
    --condition=None \
    --quiet >/dev/null 2>&1 && echo "    granted" || echo "    FAILED"
done

echo
echo "### staging bucket access (bucket-scoped, not project-wide)"
gcloud storage buckets add-iam-policy-binding "$STAGING_BUCKET" \
  --member "serviceAccount:${SA}" \
  --role roles/storage.objectUser \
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
