# Copyright 2026 Google LLC
#
# Licensed under the Apache License, Version 2.0 (the "License");
# you may not use this file except in compliance with the License.
# You may obtain a copy of the License at
#
#     http://www.apache.org/licenses/LICENSE-2.0

# Deterministic public hostname for the service. Cloud Run publishes two
# hostnames per service (the project-number form and an older hash form);
# the project-number form is stable across recreates, so we bake it into the
# Agent Card.
locals {
  service_hostname = "${var.service_name}-${data.google_project.project.number}.${var.region}.run.app"
  service_url      = "https://${local.service_hostname}"
  agent_card_url   = "${local.service_url}/.well-known/agent-card.json"
}

resource "google_cloud_run_v2_service" "a2a" {
  project             = var.project_id
  location            = var.region
  name                = var.service_name
  ingress             = "INGRESS_TRAFFIC_ALL"
  deletion_protection = false

  template {
    service_account = google_service_account.runtime.email
    timeout         = "${var.request_timeout_seconds}s"

    scaling {
      min_instance_count = var.min_instance_count
      max_instance_count = var.max_instance_count
    }

    containers {
      image = var.image

      resources {
        limits = {
          cpu    = var.cpu
          memory = var.memory
        }
        # Startup imports the ADK stack and (once) hits the langcare MCP for
        # list_tools; keeping CPU allocated while idle would double cost.
        cpu_idle          = true
        startup_cpu_boost = true
      }

      ports {
        # Cloud Run injects $PORT; matching container_port keeps the
        # Dockerfile CMD's default consistent with the platform's default.
        container_port = 8080
      }

      startup_probe {
        # Agent-card build on cold start reaches langcare MCP once, which
        # can take several seconds. Give it room.
        initial_delay_seconds = 5
        timeout_seconds       = 5
        period_seconds        = 5
        failure_threshold     = 24
        tcp_socket {
          port = 8080
        }
      }

      # --- Environment ---------------------------------------------------
      # Vertex AI routing. GOOGLE_CLOUD_LOCATION is deliberately "global"
      # for model calls; the service's *region* is separate and only
      # affects the Cloud Run URL.
      env {
        name  = "GOOGLE_CLOUD_PROJECT"
        value = var.project_id
      }
      env {
        name  = "GOOGLE_CLOUD_LOCATION"
        value = "global"
      }
      env {
        name  = "GOOGLE_GENAI_USE_VERTEXAI"
        value = "true"
      }
      env {
        name  = "AGENT_MODEL_NAME"
        value = var.agent_model_name
      }
      env {
        name  = "SECTION_MODEL_NAME"
        value = var.section_model_name
      }
      env {
        name  = "SUMMARY_MODEL_NAME"
        value = var.summary_model_name
      }

      # FHIR MCP. FHIR_MCP_AUDIENCE and FHIR_MCP_IMPERSONATE_SA are
      # deliberately unset: the Cloud Run identity can mint its own
      # ID token for the *.run.app audience without impersonation.
      env {
        name  = "FHIR_MCP_URL"
        value = var.fhir_mcp_url
      }
      env {
        name = "FHIR_MCP_TOKEN"
        value_source {
          secret_key_ref {
            secret  = var.fhir_mcp_token_secret_id
            version = var.fhir_mcp_token_secret_version
          }
        }
      }

      # A2A Agent Card URL. Advertising the real load-balancer hostname
      # (not "localhost") is what lets A2A clients that fetch the card
      # actually reach message/send and message/stream.
      env {
        name  = "A2A_HOST"
        value = local.service_hostname
      }
      env {
        name  = "A2A_PORT"
        value = "443"
      }
      env {
        name  = "A2A_PROTOCOL"
        value = "https"
      }
    }
  }

  # Traffic goes 100% to the latest revision by default; declared explicitly
  # to make canary or rollback edits obvious in the diff.
  traffic {
    type    = "TRAFFIC_TARGET_ALLOCATION_TYPE_LATEST"
    percent = 100
  }

  # Access to the langcare service and the secret must be in place before
  # this service tries to start -- otherwise the first revision boots,
  # fails to reach FHIR, and Cloud Run marks the deploy as failed.
  depends_on = [
    google_project_service.required,
    google_project_iam_member.runtime_project_roles,
    google_cloud_run_service_iam_member.runtime_can_invoke_mcp,
    google_secret_manager_secret_iam_member.runtime_can_read_fhir_token,
  ]
}
