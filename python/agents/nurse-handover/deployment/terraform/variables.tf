# Copyright 2026 Google LLC
#
# Licensed under the Apache License, Version 2.0 (the "License");
# you may not use this file except in compliance with the License.
# You may obtain a copy of the License at
#
#     http://www.apache.org/licenses/LICENSE-2.0

variable "project_id" {
  type        = string
  description = "Google Cloud project ID that hosts the nurse-handover A2A service."
}

variable "region" {
  type        = string
  description = <<-DESC
    Region for the Cloud Run service and Artifact Registry repo. Kept
    separate from the region of the langcare MCP service (it can be
    cross-region) and from the model-routing "global" GOOGLE_CLOUD_LOCATION.
  DESC
  default     = "us-central1"
}

variable "service_name" {
  type        = string
  description = <<-DESC
    Cloud Run service name. Constrained to the deterministic run.app URL
    format SERVICE-PROJECTNUMBER.REGION.run.app, so keep it short and
    dns-safe: lowercase, digits, hyphens, no leading digit.
  DESC
  default     = "nurse-handover-a2a"

  validation {
    condition     = can(regex("^[a-z][a-z0-9-]{0,48}[a-z0-9]$", var.service_name))
    error_message = "service_name must be dns-safe (lowercase, digits, hyphens; not starting with a digit) and <=50 chars."
  }
}

variable "image" {
  type        = string
  description = <<-DESC
    Fully-qualified container image to deploy, e.g.
      REGION-docker.pkg.dev/PROJECT/REPO/nurse-handover-a2a:TAG
    Terraform does NOT build the image; do that with `gcloud builds
    submit` beforehand (see deployment/terraform/README.md). Pinning by
    digest (:sha256@...) instead of by tag is recommended for prod.
  DESC
}

variable "artifact_registry_repository_id" {
  type        = string
  description = "Artifact Registry Docker repo ID to hold the built image."
  default     = "nurse-handover"
}

variable "runtime_service_account_id" {
  type        = string
  description = <<-DESC
    IAM SA local part (before the @) that Cloud Run runs the container as.
    Deliberately separate from the Agent Engine runtime SA
    (nurse-handover-agent) so the A2A deployment can be granted or revoked
    without affecting the Agent Engine one.
  DESC
  default     = "nurse-handover-a2a-run"
}

variable "langcare_mcp_service_name" {
  type        = string
  description = "Cloud Run service name of the langcare FHIR MCP server."
  default     = "langcare-mcp-fhir"
}

variable "langcare_mcp_service_region" {
  type        = string
  description = "Region the langcare FHIR MCP server runs in."
  default     = "us-west2"
}

variable "fhir_mcp_url" {
  type        = string
  description = <<-DESC
    Full HTTPS URL of the langcare FHIR MCP endpoint the agent will call.
    Should end in /mcp.
  DESC

  validation {
    condition     = can(regex("^https://[^/]+/mcp$", var.fhir_mcp_url))
    error_message = "fhir_mcp_url must be https:// and end in /mcp."
  }
}

variable "fhir_mcp_token_secret_id" {
  type        = string
  description = "Secret Manager secret ID holding the langcare shared token."
  default     = "langcare-mcp-auth-token"
}

variable "fhir_mcp_token_secret_version" {
  type        = string
  description = "Secret version to mount. Prefer a fixed version in prod."
  default     = "latest"
}

variable "agent_model_name" {
  type        = string
  description = "Gemini model the agent uses for the main reasoning loop."
  default     = "gemini-3.5-flash"
}

variable "section_model_name" {
  type        = string
  description = "Gemini model used for per-section summarisation."
  default     = "gemini-3.5-flash"
}

variable "summary_model_name" {
  type        = string
  description = "Gemini model used for final document assembly."
  default     = "gemini-3.5-flash"
}

variable "invoker_principals" {
  type        = list(string)
  description = <<-DESC
    IAM members granted roles/run.invoker on the A2A Cloud Run service.
    Deliberately does NOT include allUsers: the endpoint carries no app-
    level auth of its own, so anyone who can invoke can drive the agent
    (and therefore reach the FHIR store). Populate this with the concrete
    peer agents / operators that should be able to talk to the A2A
    endpoint, e.g.
      ["serviceAccount:coordinator@PROJECT.iam.gserviceaccount.com"]
  DESC
  default     = []
}

variable "min_instance_count" {
  type        = number
  description = "Cloud Run min instances. 0 = scale-to-zero; incurs a cold-start on first call."
  default     = 0
}

variable "max_instance_count" {
  type        = number
  description = "Cloud Run max instances. Cap this to bound Gemini spend under a burst."
  default     = 3
}

variable "cpu" {
  type        = string
  description = "CPU allocation per instance."
  default     = "1"
}

variable "memory" {
  type        = string
  description = "Memory per instance. Startup imports the whole ADK stack, so 512Mi is too tight."
  default     = "1Gi"
}

variable "request_timeout_seconds" {
  type        = number
  description = "Per-request timeout. A2A message/stream calls can be minutes."
  default     = 900
}
