# Copyright 2026 Google LLC
#
# Licensed under the Apache License, Version 2.0 (the "License");
# you may not use this file except in compliance with the License.
# You may obtain a copy of the License at
#
#     http://www.apache.org/licenses/LICENSE-2.0

terraform {
  required_version = ">= 1.5"

  required_providers {
    google = {
      source  = "hashicorp/google"
      version = "~> 6.0"
    }
  }
}

provider "google" {
  project = var.project_id
  region  = var.region
}

# Deterministic project number is used to build the Cloud Run URL that gets
# baked into the Agent Card. Reading it from the API rather than the caller's
# input avoids operator error where they type the wrong number.
data "google_project" "project" {
  project_id = var.project_id
}
