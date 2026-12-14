# TripPilot Operator Makefile
# GitHub Actions runs CI only (lint + unit tests). All GCP provisioning,
# deployment, redeployment, and teardown are explicitly controlled by the operator.

SHELL := /usr/bin/env bash
PROJECT_ID ?= $(shell gcloud config get-value core/project 2>/dev/null)
REGION ?= us-central1

.PHONY: help install test lint eval run playground check-gcp infra-plan infra-apply deploy redeploy status destroy

help:
	@echo "TripPilot Local & Operator-Controlled GCP Lifecycle"
	@echo ""
	@echo "Local Development:"
	@echo "  make install                       Install dependencies via uv"
	@echo "  make lint                          Run ruff lint checks"
	@echo "  make test                          Run offline unit & contract tests"
	@echo "  make eval PROJECT_ID=<id>          Run 6-case golden evaluation suite"
	@echo "  make playground                    Launch local ADK web playground"
	@echo ""
	@echo "At-Will GCP Lifecycle (verifies gcloud project + asks confirmation):"
	@echo "  make check-gcp PROJECT_ID=<id>     Verify active gcloud account & project"
	@echo "  make infra-plan PROJECT_ID=<id>    Preview Terraform plan (read-only)"
	@echo "  make infra-apply PROJECT_ID=<id>   Provision single-project Terraform IaC"
	@echo "  make deploy PROJECT_ID=<id>        Deploy TripPilot to Vertex AI Agent Runtime"
	@echo "  make redeploy PROJECT_ID=<id>      Run tests/lint + redeploy updated agent"
	@echo "  make status PROJECT_ID=<id>        List live Agent Runtime deployments"
	@echo "  make destroy PROJECT_ID=<id>       Tear down all Terraform-managed GCP resources"

install:
	uv sync --extra lint

lint:
	uv run ruff check app tests

test:
	uv run pytest tests/unit -v

eval:
	agents-cli eval run \
		--dataset tests/eval/datasets/trippilot-golden.json \
		--config tests/eval/eval_config.yaml \
		--project "$(PROJECT_ID)" \
		--region "$(REGION)" \
		--concurrency 2

playground:
	agents-cli playground

check-gcp:
	PROJECT_ID="$(PROJECT_ID)" REGION="$(REGION)" ./scripts/deploy_ops.sh check-gcp

infra-plan:
	PROJECT_ID="$(PROJECT_ID)" REGION="$(REGION)" ./scripts/deploy_ops.sh infra-plan

infra-apply:
	PROJECT_ID="$(PROJECT_ID)" REGION="$(REGION)" ./scripts/deploy_ops.sh infra-apply

deploy:
	PROJECT_ID="$(PROJECT_ID)" REGION="$(REGION)" ./scripts/deploy_ops.sh deploy

redeploy:
	PROJECT_ID="$(PROJECT_ID)" REGION="$(REGION)" ./scripts/deploy_ops.sh redeploy

status:
	PROJECT_ID="$(PROJECT_ID)" REGION="$(REGION)" ./scripts/deploy_ops.sh status

destroy:
	PROJECT_ID="$(PROJECT_ID)" REGION="$(REGION)" ./scripts/deploy_ops.sh destroy
