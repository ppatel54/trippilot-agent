#!/usr/bin/env bash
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

# Operator-controlled deployment, redeployment, and teardown script for TripPilot.
# Every mutating GCP action verifies the active gcloud project and requires
# explicit human confirmation before executing.

set -euo pipefail

REPO_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
TF_DIR="$REPO_ROOT/deployment/terraform/single-project"
REGION="${REGION:-us-central1}"
PROJECT_ID="${PROJECT_ID:-}"

usage() {
  cat <<'EOF'
TripPilot Operator Lifecycle CLI (at-will deploy / redeploy / destroy)

Usage:
  PROJECT_ID=<gcp-project-id> [REGION=us-central1] ./scripts/deploy_ops.sh <command>

Commands:
  check-gcp     Display active gcloud account, project, region, and verify match
  infra-plan    Preview single-project Terraform plan (read-only, no changes)
  infra-apply   Verify project, confirm, and apply single-project Terraform IaC
  deploy        Verify project, confirm, and deploy TripPilot to Agent Runtime
  redeploy      Run lint + unit tests, verify project, confirm, and redeploy
  status        List active Vertex AI Agent Runtime deployments in the project
  destroy       Verify project, confirm, and tear down all Terraform-managed resources
EOF
}

require_cmd() {
  if ! command -v "$1" >/dev/null 2>&1; then
    echo "ERROR: Required CLI '$1' not found on PATH." >&2
    exit 1
  fi
}

verify_gcp_project() {
  require_cmd gcloud
  local active_account active_project
  active_account="$(gcloud config get-value core/account 2>/dev/null || true)"
  active_project="$(gcloud config get-value core/project 2>/dev/null || true)"

  if [[ -z "$PROJECT_ID" ]]; then
    PROJECT_ID="$active_project"
  fi
  if [[ -z "$PROJECT_ID" || "$PROJECT_ID" == "(unset)" ]]; then
    echo "ERROR: No GCP project set. Pass PROJECT_ID=<id> or run 'gcloud config set project <id>'." >&2
    exit 1
  fi

  echo "------------------------------------------------------------"
  echo "  Active gcloud account : ${active_account:-<unset>}"
  echo "  Active gcloud project : ${active_project:-<unset>}"
  echo "  Target PROJECT_ID     : $PROJECT_ID"
  echo "  Target REGION         : $REGION"
  echo "------------------------------------------------------------"

  if [[ "$active_project" != "$PROJECT_ID" ]]; then
    echo "ERROR: Active gcloud project ('$active_project') does not match PROJECT_ID ('$PROJECT_ID')." >&2
    echo "Run: gcloud config set project $PROJECT_ID" >&2
    exit 1
  fi
}

confirm_action() {
  local action_desc="$1"
  local expected_word="${2:-yes}"
  echo ""
  echo "WARNING: About to ${action_desc} in GCP project '${PROJECT_ID}' (${REGION})."
  read -r -p "Type '${expected_word}' to proceed: " reply
  if [[ "$reply" != "$expected_word" ]]; then
    echo "Aborted by operator."
    exit 0
  fi
}

cmd="${1:-}"
case "$cmd" in
  check-gcp)
    verify_gcp_project
    echo "OK: Active gcloud project verified."
    ;;

  infra-plan)
    verify_gcp_project
    require_cmd agents-cli
    cd "$REPO_ROOT"
    agents-cli infra single-project --project "$PROJECT_ID"
    ;;

  infra-apply)
    verify_gcp_project
    require_cmd agents-cli
    cd "$REPO_ROOT"
    echo "Step 1/2: Generating Terraform plan preview..."
    agents-cli infra single-project --project "$PROJECT_ID"
    confirm_action "APPLY Terraform infrastructure (Agent Runtime, Secret Manager, DLP IAM, GCS/BQ Telemetry)" "yes"
    echo "Step 2/2: Applying Terraform infrastructure..."
    agents-cli infra single-project --project "$PROJECT_ID" --apply
    ;;

  deploy)
    verify_gcp_project
    require_cmd agents-cli
    cd "$REPO_ROOT"
    confirm_action "DEPLOY TripPilot to Vertex AI Agent Runtime" "yes"
    agents-cli deploy \
      --project "$PROJECT_ID" \
      --region "$REGION" \
      --no-confirm-project \
      --update-env-vars="LOGS_BUCKET_NAME=${PROJECT_ID}-trippilot-agent-logs,ENABLE_GCP_SECRET_MANAGER=true,ENABLE_GCP_DLP=true,ENABLE_CLOUD_TRACE=true,SDP_INSPECT_TEMPLATE=projects/${PROJECT_ID}/locations/${REGION}/inspectTemplates/trippilot-agent-pii-inspect,SDP_DEIDENTIFY_TEMPLATE=projects/${PROJECT_ID}/locations/${REGION}/deidentifyTemplates/trippilot-agent-pii-deidentify,TRIPPILOT_FAST_MODEL=gemini-3-flash-preview,TRIPPILOT_REASONING_MODEL=gemini-3.1-pro-preview"
    ;;

  redeploy)
    verify_gcp_project
    require_cmd agents-cli
    require_cmd uv
    cd "$REPO_ROOT"
    echo "Running pre-deploy lint and unit tests..."
    uv run ruff check app tests
    uv run pytest tests/unit -v
    confirm_action "REDEPLOY TripPilot to Vertex AI Agent Runtime" "yes"
    agents-cli deploy \
      --project "$PROJECT_ID" \
      --region "$REGION" \
      --no-confirm-project \
      --update-env-vars="LOGS_BUCKET_NAME=${PROJECT_ID}-trippilot-agent-logs,ENABLE_GCP_SECRET_MANAGER=true,ENABLE_GCP_DLP=true,ENABLE_CLOUD_TRACE=true,SDP_INSPECT_TEMPLATE=projects/${PROJECT_ID}/locations/${REGION}/inspectTemplates/trippilot-agent-pii-inspect,SDP_DEIDENTIFY_TEMPLATE=projects/${PROJECT_ID}/locations/${REGION}/deidentifyTemplates/trippilot-agent-pii-deidentify,TRIPPILOT_FAST_MODEL=gemini-3-flash-preview,TRIPPILOT_REASONING_MODEL=gemini-3.1-pro-preview"
    ;;

  status)
    verify_gcp_project
    require_cmd agents-cli
    cd "$REPO_ROOT"
    agents-cli deploy --list --project "$PROJECT_ID" --region "$REGION"
    ;;

  destroy)
    verify_gcp_project
    require_cmd terraform
    cd "$TF_DIR"
    echo "Previewing Terraform destroy plan..."
    terraform init -upgrade=false
    terraform plan -destroy -var="project_id=$PROJECT_ID" -var="region=$REGION"
    confirm_action "PERMANENTLY DESTROY all Terraform-managed TripPilot resources" "DESTROY"
    terraform destroy -auto-approve -var="project_id=$PROJECT_ID" -var="region=$REGION"
    echo "Cleanup complete: all Terraform-managed TripPilot resources destroyed in '$PROJECT_ID'."
    ;;

  *)
    usage
    exit 1
    ;;
esac
