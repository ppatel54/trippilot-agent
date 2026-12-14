# TripPilot — Synthetic Multi-City Travel Planner & Disruption Rebooking Concierge

> **Synthetic Safety Notice:** TripPilot is a 100% synthetic/toy multi-agent
> application built with **Google ADK (Python)** and **Google Agents CLI
> (`google/agents-cli`)**. All carriers (*SkyPulse Air*, *CloudLine Express*,
> *PacificJet Synthetic*), hotels (*MesaStay*, *HarborView Suites*, *PineCrest
> Lodge*), policies, and confirmation codes are completely fictional. Zero
> internal URLs, real customer data, or hardcoded credentials exist in this repo.

---

## Architecture Overview

TripPilot implements a multi-agent **Coordinator + Sequential/Loop** workflow
with strategic Gemini **Flash/Pro** model routing, strict **Pydantic v2** JSON
schemas, **Human-in-the-Loop (HITL)** booking confirmation gates, **OpenTelemetry**
distributed tracing, structured **JSON intent-vs-outcome logging**, active **PII
redaction**, persistent + asynchronous memory, **Terraform IaC**, **GitHub
Actions CI**, and operator-controlled **Gemini Enterprise Agent Platform (Agent
Runtime)** deployments.

![TripPilot Multi-Agent Travel Concierge Architecture](docs/architecture.jpg)

<details>
<summary>Text execution flow (agent &amp; plugin call hierarchy)</summary>

```text
User Request
   │
   ▼
[GlobalInstructionPlugin + TripPilotGuardrailPlugin + ObservabilityPlugin]
   │  (Constitution, Prompt-Injection/Model Armor guardrails, PII Redactor,
   │   OpenTelemetry root span, Structured JSON Intent Log)
   ▼
trippilot_agent (Coordinator · Gemini Flash)
   ├──► trip_planning_pipeline (SequentialAgent)
   │       1. preference_extractor_agent (Gemini Flash)
   │            • PreloadMemoryTool + lookup_travel_policy + save_traveler_preference
   │       2. itinerary_refinement_loop (LoopAgent, max_iterations=2)
   │            a. itinerary_strategist_agent (Gemini Pro)
   │                 • search_available_flights + check_hotel_inventory + lookup_travel_policy
   │            b. budget_feasibility_critic_agent (Gemini Flash · Pydantic output_schema)
   │            c. itinerary_escalation_checker (BaseAgent · exits on pass/block)
   │       3. itinerary_presenter_agent (Gemini Flash)
   │            • Formats critic-verified itinerary & HITL confirmation summary
   └──► reservation_executor_agent (Gemini Flash · HITL Gated)
           • commit_travel_reservation (require_confirmation + approval token)
           • rebook_disrupted_leg (require_confirmation + approval token)
   │
   ▼
[after_agent_callback]
   • Structured JSON Outcome Log + Close OTel Span
   • Non-blocking Async Memory Consolidation (PII-scrubbed -> Memory Bank / SQLite)
```

</details>

---

## AgentOps Capabilities & Architecture Map

| Area | Capability | Implementation |
| --- | --- | --- |
| **1. Tool & Interface Design** | Comprehensive Tool Docstrings | `app/tools/travel_tools.py` |
| | Descriptive Naming | `search_available_flights`, `check_hotel_inventory`, `lookup_travel_policy`, `save_traveler_preference`, `commit_travel_reservation`, `rebook_disrupted_leg` |
| | Explicit JSON Schemas | `app/schemas.py` (Pydantic v2 `extra="forbid"`, JSON Schema export, critic `output_schema`) |
| | Guided Error Handling | `app/tools/errors.py` (`ToolErrorResponse` with recovery steps & `valid_alternatives`) |
| **2. Context & Memory** | Robust System Instructions | `app/instructions.py` + `GlobalInstructionPlugin` in `app/agent.py` |
| | History Compaction | `app/memory/compaction.py` (`EventsCompactionConfig`, `ContextCacheConfig`, token-budget sliding window) |
| | Persistent Session State | `app/memory/session_store.py` (`SqliteSessionService` / `DatabaseSessionService` / Agent Platform Sessions) & `app/memory/knowledge_store.py` (SQLite vector store / Agent Platform Search) |
| | Async Memory Operations | `app/memory/async_memory.py` (`asyncio.create_task` background consolidation -> Memory Bank / SQLite) |
| **3. Orchestration & Logic** | Multi-Agent Patterns | `app/agents/sub_agents.py` & `app/agent.py` (`Coordinator`, `SequentialAgent`, `LoopAgent`, `BaseAgent`) |
| | Strategic Model Routing | `app/routing.py` (`gemini-3-flash-preview` for extraction/critic/presentation/execution/compaction; `gemini-3.1-pro-preview` for multi-city & disruption planning) |
| | Guardrails & Policy Plugins | `app/plugins/guardrails.py` (`TripPilotGuardrailPlugin` + optional GCP Model Armor + output PII scrubber) |
| | Human-in-the-Loop Hooks | `app/hitl.py` (`ApprovalGate` + `FunctionTool(..., require_confirmation=requires_human_booking_approval)`) |
| **4. Observability & Tracing** | Structured JSON Logging | `app/observability/logging.py` (`structlog` JSON renderer with Cloud Logging `severity` & trace IDs) |
| | Intent vs. Outcome Capture | `app/plugins/observability_plugin.py` (`log_intent` pre-action + `log_outcome` post-action) |
| | Distributed Tracing | `app/observability/tracing.py` (OpenTelemetry `TracerProvider` + `CloudTraceSpanExporter`) |
| | PII Redaction | `app/observability/pii.py` (`PIIRedactor` with Google Cloud Sensitive Data Protection `dlp_v2` templates + deterministic regex fallback) & `deployment/terraform/single-project/sdp.tf` |
| **5. Infrastructure & CI** | Automated Evaluation Suites | `tests/eval/datasets/trippilot-golden.json`, `tests/eval/eval_config.yaml`, `tests/unit/` |
| | Infrastructure as Code & Ops | `deployment/terraform/single-project/` (Agent Runtime, SDP templates, Secret Manager, Cloud DLP & Agent Identity IAM, BigQuery/GCS telemetry), `agents-cli-manifest.yaml`, `Makefile`, `scripts/deploy_ops.sh`, `.github/workflows/ci.yaml` |
| | Secure Secret Management | `app/secrets.py` (GCP Secret Manager client + local env fallback) & `deployment/terraform/single-project/secrets.tf` (`AGENT_IDENTITY` + service-agent IAM bindings) |

---

## Local-First Quickstart

### Prerequisites
- Python 3.11–3.13
- [`uv`](https://docs.astral.sh/uv/getting-started/installation/)
- [`google-agents-cli`](https://github.com/google/agents-cli) (`uv tool install google-agents-cli`)

### 1. Install Dependencies & Configure Environment
```bash
uv sync --extra lint
cp .env.example .env
# Edit `.env` with your GCP project (ADC) or local GEMINI_API_KEY (`.env` is gitignored)
```

### 2. Run Unit & Contract Tests (Offline, Zero Cloud Billing)
```bash
uv run pytest tests/unit
```

### 3. Run Code Quality Checks
```bash
uv run ruff check app tests
```

### 4. Interactive Local Testing & Golden Evaluation Suite
```bash
# Quick local smoke test
agents-cli run "My SkyPulse flight SP-402 from SFO to AUS on 2026-05-10 was canceled. Find a nonstop replacement under $400."

# Interactive ADK web playground
agents-cli playground

# Golden evaluation suite (calls Gemini / LLM-as-judge)
agents-cli eval run --dataset tests/eval/datasets/trippilot-golden.json --config tests/eval/eval_config.yaml
```

---

## Operator-Controlled GCP Lifecycle (Deploy, Redeploy, Destroy at Will)

GitHub Actions ([.github/workflows/ci.yaml](.github/workflows/ci.yaml)) runs **CI only**
(ruff lint + offline unit/contract tests — zero automated cloud deployments). All
GCP provisioning, deployment, redeployment, and teardown are explicitly controlled
by the operator via [Makefile](Makefile) and [scripts/deploy_ops.sh](scripts/deploy_ops.sh),
which **verify your active `gcloud` project and require explicit confirmation**
before every mutating action:

```bash
# 1. Verify active gcloud account & project
make check-gcp PROJECT_ID=YOUR_GCP_PROJECT_ID

# 2. Preview single-project Terraform plan (read-only, no cloud changes)
make infra-plan PROJECT_ID=YOUR_GCP_PROJECT_ID

# 3. Provision single-project Terraform IaC (Agent Runtime, SDP Inspect/De-identify templates, Secret Manager, Agent Identity IAM, Telemetry)
make infra-apply PROJECT_ID=YOUR_GCP_PROJECT_ID

# 4. Deploy TripPilot to Agent Runtime on Gemini Enterprise Agent Platform (wires SDP templates, Secret Manager, Cloud Trace)
make deploy PROJECT_ID=YOUR_GCP_PROJECT_ID

# 5. Redeploy after code changes (runs lint + unit tests, confirms project, updates live agent)
make redeploy PROJECT_ID=YOUR_GCP_PROJECT_ID

# 6. Check active deployments
make status PROJECT_ID=YOUR_GCP_PROJECT_ID

# 7. Cleanly tear down all Terraform-managed GCP resources (prompts for 'DESTROY')
make destroy PROJECT_ID=YOUR_GCP_PROJECT_ID
```

