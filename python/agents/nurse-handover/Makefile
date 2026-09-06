TESTOPTS := ""
TESTPATH := "tests/"

.PHONY: install
install: ## Install virtual environment with uv
	@echo "🚀 Creating virtual environment using uv"
	@uv sync --all-groups --frozen

.PHONY: check
check: ## Check lock file consistency and run static code analysis
	@echo "🚀 Checking lock file consistency with 'pyproject.toml'"
	@uv lock --locked
	@echo "🚀 Linting code: Running ruff"
	@uvx ruff check --fix
	@echo "🚀 Static type checking: Running basedpyright"
	@uv run basedpyright nurse_handover
	@echo "🚀 Checking for obsolete dependencies: Running deptry"
	@uv run deptry .

.PHONY: test
test: ## Run all tests
	@echo "🚀 Testing code: Running pytest"
	uv run pytest $(TESTPATH) $(TESTOPTS) \
		--cov \
		--cov-config=pyproject.toml \
		--cov-report=xml \
		--cov-report=term \
		--cov-report=term-missing

.PHONY: web
web: ## Run the ADK web demo server
	@uv run adk web --reload .

.PHONY: api_server
api_server: ## Run the ADK FastAPI server
	@uv run adk api_server . --port $${ADK_API_PORT:-18083}

CLOUD_RUN_URL ?= https://nurse-handover-689632009240.us-central1.run.app
FHIR_MCP_URL ?= https://langcare-mcp-fhir-689632009240.us-west2.run.app/mcp
CLOUD_RUN_SA ?= nurse-handover-agent@mktg-vdc-poc-r83n.iam.gserviceaccount.com

.PHONY: eval
eval: ## Generate + grade against Cloud Run (set EVAL_URL to override)
	@test -n "$${GOOGLE_CLOUD_PROJECT}" || { \
		echo "Set GOOGLE_CLOUD_PROJECT before make eval."; \
		exit 1; \
	}
	@agents-cli eval run \
		--url $${EVAL_URL:-$(CLOUD_RUN_URL)} \
		--app-name nurse_handover \
		--project $${GOOGLE_CLOUD_PROJECT}

.PHONY: eval-healthbench
eval-healthbench: ## Grade the HealthBench maternal emergency slice
	@test -n "$${GOOGLE_CLOUD_PROJECT}" || { \
		echo "Set GOOGLE_CLOUD_PROJECT before make eval-healthbench."; \
		exit 1; \
	}
	@agents-cli eval run \
		--url $${EVAL_URL:-$(CLOUD_RUN_URL)} \
		--app-name nurse_handover \
		--project $${GOOGLE_CLOUD_PROJECT} \
		--dataset tests/eval/datasets/maternal-healthbench-dataset.json \
		--config tests/eval/eval_config_healthbench.yaml

.PHONY: eval-local
eval-local: ## Generate + grade against local api_server
	@curl -sf http://127.0.0.1:$${ADK_API_PORT:-18083}/list-apps >/dev/null || { \
		echo "Nothing is listening on :$${ADK_API_PORT:-18083}."; \
		echo "In another terminal: make api_server"; \
		echo "Then rerun: make eval-local"; \
		exit 1; \
	}
	@test -n "$${GOOGLE_CLOUD_PROJECT}" || { \
		echo "Set GOOGLE_CLOUD_PROJECT before make eval-local."; \
		exit 1; \
	}
	@agents-cli eval run \
		--url http://127.0.0.1:$${ADK_API_PORT:-18083} \
		--app-name nurse_handover \
		--project $${GOOGLE_CLOUD_PROJECT}

.PHONY: deploy-adk
deploy-adk: ## Deploy ADK api_server to Cloud Run with FHIR MCP
	@uv run adk deploy cloud_run \
		--project mktg-vdc-poc-r83n \
		--region us-central1 \
		--service_name nurse-handover \
		--app_name nurse_handover \
		--with_ui \
		--session_service_uri memory:// \
		nurse_handover \
		-- \
		--no-allow-unauthenticated \
		--service-account=$(CLOUD_RUN_SA) \
		--memory=2Gi \
		--cpu=2 \
		--timeout=300 \
		--set-env-vars=GOOGLE_CLOUD_PROJECT=mktg-vdc-poc-r83n,GOOGLE_GENAI_USE_VERTEXAI=True,GOOGLE_CLOUD_LOCATION=global,FHIR_MCP_URL=$(FHIR_MCP_URL) \
		--set-secrets=FHIR_MCP_TOKEN=langcare-mcp-auth-token:latest
	@gcloud run services add-iam-policy-binding nurse-handover \
		--project=mktg-vdc-poc-r83n \
		--region=us-central1 \
		--member=user:$(shell gcloud config get-value account) \
		--role=roles/run.invoker \
		--quiet

.PHONY: cli
cli: ## Run the ADK CLI interface
	@uv run adk run nurse_handover

.PHONY: a2a
a2a: ## Serve the agent over A2A (Starlette + uvicorn); see nurse_handover/a2a_app.py
	@uv run uvicorn nurse_handover.a2a_app:a2a_app \
		--host $${A2A_BIND_HOST:-127.0.0.1} \
		--port $${A2A_BIND_PORT:-8000} \
		--reload

.PHONY: help
help:
	@uv run python -c "import re; \
	[[print(f'\033[36m{m[0]:<20}\033[0m {m[1]}') for m in re.findall(r'^([a-zA-Z_-]+):.*?## (.*)$$', open(makefile).read(), re.M)] for makefile in ('$(MAKEFILE_LIST)').strip().split()]"

.DEFAULT_GOAL := help
