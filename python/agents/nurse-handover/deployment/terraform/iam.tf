# Copyright 2026 Google LLC
#
# Licensed under the Apache License, Version 2.0 (the "License");
# you may not use this file except in compliance with the License.
# You may obtain a copy of the License at
#
#     http://www.apache.org/licenses/LICENSE-2.0

# --- Runtime service account -------------------------------------------------
# Dedicated identity for the A2A Cloud Run service. Distinct from the Agent
# Engine runtime SA (nurse-handover-agent) so revoking A2A access does not
# affect the Agent Engine deployment.
resource "google_service_account" "runtime" {
  project      = var.project_id
  account_id   = var.runtime_service_account_id
  display_name = "nurse-handover A2A Cloud Run runtime"
  description  = "Runs the nurse-handover A2A container; reads FHIR via ${var.langcare_mcp_service_name}."

  depends_on = [google_project_service.required]
}

# --- Project-level grants ----------------------------------------------------
# roles/aiplatform.user  : call Gemini via the Vertex AI API.
# roles/logging.logWriter: send stdout/err to Cloud Logging.
# Deliberately NOT granting roles/viewer or roles/aiplatform.admin: the agent
# should not be able to enumerate other projects' resources.
locals {
  project_roles = toset([
    "roles/aiplatform.user",
    "roles/logging.logWriter",
  ])
}

resource "google_project_iam_member" "runtime_project_roles" {
  for_each = local.project_roles
  project  = var.project_id
  role     = each.value
  member   = "serviceAccount:${google_service_account.runtime.email}"
}

# --- Access to the langcare FHIR MCP server ---------------------------------
# The A2A agent reaches FHIR through the langcare Cloud Run service, which is
# deployed with --no-allow-unauthenticated. The runtime SA needs
# roles/run.invoker on that service to mint an ID token Cloud Run will accept.
resource "google_cloud_run_service_iam_member" "runtime_can_invoke_mcp" {
  project  = var.project_id
  location = var.langcare_mcp_service_region
  service  = var.langcare_mcp_service_name
  role     = "roles/run.invoker"
  member   = "serviceAccount:${google_service_account.runtime.email}"
}

# --- Access to the langcare shared token ------------------------------------
# The MCP server also checks an Authorization: Bearer <token>. That token
# lives in Secret Manager and is mounted into the container as
# FHIR_MCP_TOKEN. The runtime SA needs to read it.
resource "google_secret_manager_secret_iam_member" "runtime_can_read_fhir_token" {
  project   = var.project_id
  secret_id = var.fhir_mcp_token_secret_id
  role      = "roles/secretmanager.secretAccessor"
  member    = "serviceAccount:${google_service_account.runtime.email}"
}

# --- Invokers on THIS Cloud Run service -------------------------------------
# roles/run.invoker on the A2A endpoint is what actually gates callers.
# Deliberate: this module refuses to grant allUsers -- the A2A endpoint drives
# the same FHIR-writing agent the Agent Engine deployment does, so anonymous
# invocation would hand the write surface to the internet. Populate
# var.invoker_principals with concrete peer agents / operators.
resource "google_cloud_run_v2_service_iam_member" "invokers" {
  for_each = toset(var.invoker_principals)
  project  = var.project_id
  location = var.region
  name     = google_cloud_run_v2_service.a2a.name
  role     = "roles/run.invoker"
  member   = each.value
}
