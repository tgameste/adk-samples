# Copyright 2026 Google LLC
#
# Licensed under the Apache License, Version 2.0 (the "License");
# you may not use this file except in compliance with the License.
# You may obtain a copy of the License at
#
#     http://www.apache.org/licenses/LICENSE-2.0

# APIs the A2A Cloud Run deployment relies on. `disable_on_destroy = false` is
# deliberate: terraform destroy on this module should tear down our resources,
# not disable APIs the rest of the project may still be using (Agent Engine
# deploys the same project, for instance).
locals {
  required_apis = toset([
    "run.googleapis.com",              # Cloud Run itself
    "artifactregistry.googleapis.com", # image registry
    "cloudbuild.googleapis.com",       # gcloud builds submit
    "iam.googleapis.com",              # SA + role bindings
    "secretmanager.googleapis.com",    # FHIR_MCP_TOKEN
    "aiplatform.googleapis.com",       # Gemini
    "logging.googleapis.com",          # stdout/err collection
    # cloudresourcemanager is used implicitly by google_project_iam_member and
    # data.google_project.
    "cloudresourcemanager.googleapis.com",
  ])
}

resource "google_project_service" "required" {
  for_each = local.required_apis
  project  = var.project_id
  service  = each.value

  disable_on_destroy         = false
  disable_dependent_services = false
}
