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

# Google Cloud Sensitive Data Protection (SDP / Cloud DLP) Inspect & De-identify
# templates managed as Infrastructure as Code for auditable PII governance.

resource "google_data_loss_prevention_inspect_template" "trippilot_pii_inspect" {
  provider     = google.billing_override
  parent       = "projects/${var.project_id}/locations/${var.region}"
  template_id  = "${var.project_name}-pii-inspect"
  display_name = "TripPilot PII Inspect Template"
  description  = "Detects standard PII and synthetic loyalty IDs across TripPilot logs, outputs, and memory."

  inspect_config {
    info_types {
      name = "EMAIL_ADDRESS"
    }
    info_types {
      name = "PHONE_NUMBER"
    }
    info_types {
      name = "CREDIT_CARD_NUMBER"
    }
    info_types {
      name = "PASSPORT"
    }
    info_types {
      name = "US_SOCIAL_SECURITY_NUMBER"
    }

    custom_info_types {
      info_type {
        name = "SYNTHETIC_LOYALTY_ID"
      }
      regex {
        pattern = "(?:FF|SKY|CL|LOY)-[0-9]{5,10}"
      }
    }

    min_likelihood = "POSSIBLE"
  }

  depends_on = [google_project_service.services]
}

resource "google_data_loss_prevention_deidentify_template" "trippilot_pii_deidentify" {
  provider     = google.billing_override
  parent       = "projects/${var.project_id}/locations/${var.region}"
  template_id  = "${var.project_name}-pii-deidentify"
  display_name = "TripPilot PII De-identify Template"
  description  = "Replaces detected PII infoTypes with [INFO_TYPE] placeholders prior to storage."

  deidentify_config {
    info_type_transformations {
      transformations {
        primitive_transformation {
          replace_with_info_type_config = true
        }
      }
    }
  }

  depends_on = [google_project_service.services]
}

output "sdp_inspect_template_name" {
  description = "Full resource name of the SDP Inspect Template"
  value       = google_data_loss_prevention_inspect_template.trippilot_pii_inspect.id
}

output "sdp_deidentify_template_name" {
  description = "Full resource name of the SDP De-identify Template"
  value       = google_data_loss_prevention_deidentify_template.trippilot_pii_deidentify.id
}
