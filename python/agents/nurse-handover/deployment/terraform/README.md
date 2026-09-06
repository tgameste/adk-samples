# nurse-handover A2A Cloud Run deployment (Terraform)

This module deploys the nurse-handover agent as an [A2A](https://google.github.io/adk-docs/a2a/) server on Cloud Run. It is **orthogonal** to the Agent Engine deployment under [`../deploy.py`](../deploy.py) — the two share nothing at runtime, and either can be updated or removed without affecting the other.

## What it creates

| Resource | Purpose |
| --- | --- |
| `google_service_account.runtime` | `nurse-handover-a2a-run@…` — the container's own identity, distinct from the Agent Engine SA. |
| `google_cloud_run_v2_service.a2a` | The A2A endpoint. Listens on `$PORT`, TLS terminates at the load balancer. |
| `google_artifact_registry_repository.images` | Docker repo the image is pushed to before deploy. Retention: 10 most-recent tagged, plus untagged >30d deleted. |
| `google_cloud_run_service_iam_member.runtime_can_invoke_mcp` | `roles/run.invoker` on the langcare FHIR MCP service. |
| `google_secret_manager_secret_iam_member.runtime_can_read_fhir_token` | Read access to `langcare-mcp-auth-token`, injected into the container as `FHIR_MCP_TOKEN`. |
| `google_project_iam_member.runtime_project_roles` | `roles/aiplatform.user` and `roles/logging.logWriter`. |
| `google_cloud_run_v2_service_iam_member.invokers` | Per-principal `roles/run.invoker` grants on the A2A service itself. Empty by default. |
| `google_project_service.required` | Enables Cloud Run, Artifact Registry, Cloud Build, IAM, Secret Manager, Vertex AI, Logging, and Cloud Resource Manager APIs. |

Prerequisites this module deliberately does **not** own:
- The Secret Manager secret `langcare-mcp-auth-token` (the langcare team creates it).
- Any bindings from the FHIR store itself that authorise the write verbs.

## Deploy

The Artifact Registry repo that `gcloud builds submit --tag` pushes into is itself created by this module, so a first-time deploy is a four-step bootstrap. On subsequent rollouts you only run steps 3 and 4.

```bash
cd python/agents/nurse-handover

PROJECT_ID=<your project>
REGION=us-central1
IMAGE_TAG="$(date +%Y%m%d-%H%M%S)"
IMAGE_URL="${REGION}-docker.pkg.dev/${PROJECT_ID}/nurse-handover/nurse-handover-a2a:${IMAGE_TAG}"

# 1. Fill in vars/env.tfvars from the example (image = "${IMAGE_URL}" is fine
#    even though the image does not exist yet -- terraform does not verify it
#    until it plans the Cloud Run service, which happens only in step 4).
cp deployment/terraform/vars/env.tfvars.example \
   deployment/terraform/vars/env.tfvars
$EDITOR deployment/terraform/vars/env.tfvars

# 2. Bootstrap: create JUST the APIs and the Artifact Registry repo so that
#    `gcloud builds submit` in the next step has a repo to push into.
cd deployment/terraform
terraform init
terraform apply -var-file=vars/env.tfvars \
  -target=google_project_service.required \
  -target=google_artifact_registry_repository.images

# 3. Build & push the container image.
cd ../..
gcloud builds submit \
  --project="${PROJECT_ID}" \
  --region="${REGION}" \
  --tag="${IMAGE_URL}" \
  .

# 4. Full apply: creates the runtime SA, IAM grants, and the Cloud Run
#    service pointing at the image you just pushed.
cd deployment/terraform
terraform apply -var-file=vars/env.tfvars
```

For every rollout after the first, only steps 3 (rebuild with a new `IMAGE_TAG`) and 4 (`terraform apply` after updating `image = ...` in `vars/env.tfvars`) are needed.

`terraform apply` outputs the deterministic service URL and the Agent Card URL. Fetch the card to confirm the deploy landed:

```bash
CARD_URL="$(terraform output -raw agent_card_url)"
ID_TOKEN="$(gcloud auth print-identity-token)"

curl -H "Authorization: Bearer ${ID_TOKEN}" "${CARD_URL}" | jq .
```

## Updating the image

Terraform reads `var.image` on each apply; there is no watch loop, no continuous deployment. To roll out a new image:

```bash
IMAGE_URL="${REGION}-docker.pkg.dev/${PROJECT_ID}/nurse-handover/nurse-handover-a2a:$(date +%Y%m%d-%H%M%S)"
gcloud builds submit --project="${PROJECT_ID}" --region="${REGION}" --tag="${IMAGE_URL}" .

# Update image = "${IMAGE_URL}" in vars/env.tfvars, then:
terraform apply -var-file=vars/env.tfvars
```

Pin `image` by digest (`@sha256:...`) for production. Tag-based pins re-resolve on every deploy and are not audit-friendly.

## Access control

`invoker_principals` is intentionally empty by default. Add the concrete SAs/users that should be able to invoke the A2A endpoint:

```hcl
invoker_principals = [
  "serviceAccount:coordinator-agent@myproj.iam.gserviceaccount.com",
  "user:alice@example.com",
]
```

`allUsers` is not allowed by this module: the A2A endpoint drives the same FHIR-writing agent the Agent Engine deployment does, so an unauthenticated endpoint would hand write access to the whole internet.

## Tearing down

```bash
terraform destroy -var-file=vars/env.tfvars
```

Deletes the Cloud Run service, the runtime SA, the Artifact Registry repo, and the invoker/secret/MCP grants. **Does not** disable APIs (they may be shared with the Agent Engine deployment) and **does not** delete images already pushed to the repo (`terraform destroy` deletes the repo, taking the images with it).
