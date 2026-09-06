# Copyright 2026 Google LLC
#
# Licensed under the Apache License, Version 2.0 (the "License");
# you may not use this file except in compliance with the License.
# You may obtain a copy of the License at
#
#     http://www.apache.org/licenses/LICENSE-2.0

output "service_name" {
  description = "Cloud Run service name."
  value       = google_cloud_run_v2_service.a2a.name
}

output "service_url" {
  description = "Deterministic public URL of the A2A service."
  value       = local.service_url
}

output "service_uri" {
  description = "Cloud Run's own advertised URI (may equal service_url or the hash form)."
  value       = google_cloud_run_v2_service.a2a.uri
}

output "agent_card_url" {
  description = "Where A2A clients fetch the Agent Card."
  value       = local.agent_card_url
}

output "runtime_service_account" {
  description = "Runtime service account the A2A container runs as."
  value       = google_service_account.runtime.email
}

output "artifact_registry_repository" {
  description = "Full path of the Artifact Registry Docker repo for pushing images."
  value       = "${var.region}-docker.pkg.dev/${var.project_id}/${google_artifact_registry_repository.images.repository_id}"
}
