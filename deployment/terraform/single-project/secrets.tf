# Copyright 2026 TripPilot Contributors
#
# Licensed under the Apache License, Version 2.0 (the "License");
# you may not use this file except in compliance with the License.
# You may obtain a copy of the License at
#
#     https://www.apache.org/licenses/LICENSE-2.0
#
# Unless required by applicable law or agreed to in writing, software
# distributed under the License is distributed on an "AS IS" BASIS,
# WITHOUT WARRANTIES OR CONDITIONS OF ANY KIND, either express or implied.
# See the License for the specific language governing permissions and
# limitations under the License.

# Secret Manager container for TripPilot runtime secrets.
# Secret versions are populated out-of-band via `gcloud secrets versions add`
# so zero credentials ever appear in source control or Terraform state.
resource "google_secret_manager_secret" "trippilot_partner_api_key" {
  project   = var.project_id
  secret_id = "${var.project_name}-partner-api-key"

  replication {
    auto {}
  }

  depends_on = [google_project_service.services]
}

resource "google_secret_manager_secret_iam_member" "vertex_sa_secret_accessor" {
  project   = var.project_id
  secret_id = google_secret_manager_secret.trippilot_partner_api_key.secret_id
  role      = "roles/secretmanager.secretAccessor"
  member    = google_project_service_identity.vertex_sa.member
}

resource "google_secret_manager_secret_iam_member" "agent_identity_secret_accessor" {
  project   = var.project_id
  secret_id = google_secret_manager_secret.trippilot_partner_api_key.secret_id
  role      = "roles/secretmanager.secretAccessor"
  member    = "principal://${google_vertex_ai_reasoning_engine.app.spec[0].effective_identity}"
}

resource "google_project_iam_member" "vertex_sa_dlp_user" {
  project    = var.project_id
  role       = "roles/dlp.user"
  member     = google_project_service_identity.vertex_sa.member
  depends_on = [google_project_service.services]
}

resource "google_project_iam_member" "agent_identity_dlp_user" {
  project    = var.project_id
  role       = "roles/dlp.user"
  member     = "principal://${google_vertex_ai_reasoning_engine.app.spec[0].effective_identity}"
  depends_on = [google_project_service.services]
}
