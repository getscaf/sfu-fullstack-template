KUBECTL_EXEC_BACKEND = kubectl exec -it $$(kubectl get pods -l app=backend -o jsonpath="{.items[0].metadata.name}") -- bash
PYTHON_IMAGE = $(shell awk '/^FROM python:/ {print $$2; exit}' backend/Dockerfile)
NODE_IMAGE = $(shell awk '/^FROM node:/ {print $$2; exit}' frontend/Dockerfile)
{% if copier__create_nextjs_frontend %}
KUBECTL_EXEC_FRONTEND = kubectl exec -it $$(kubectl get pods -l app=frontend -o jsonpath="{.items[0].metadata.name}") -- bash
{% endif %}

# colors
BLUE:=$(shell echo "\033[0;36m")
GREEN:=$(shell echo "\033[0;32m")
YELLOW:=$(shell echo "\033[0;33m")
RED:=$(shell echo "\033[0;31m")
END:=$(shell echo "\033[0m")

## Release/Deployment Targets

ci: test secure build  ## Execute the same checks used in CI/CD

.git/hooks/pre-commit: ## Install pre-commit hooks
	pip install pre-commit; \
	cd backend/; \
	pre-commit install

check-lint-and-formatting: .git/hooks/pre-commit ## Execute check of lint and formatting using existing pre-commit hooks
	cd backend; \
	pre-commit run -a

{% if copier__create_nextjs_frontend %}
check-lint-and-test-frontend:  ## Frontend Lint & Typecheck & Test
	cd frontend && \
	npm ci && \
	npm run lint-src && \
	npm run typecheck && \
	npm run test
{% endif %}

backend-test: ## Execute backend tests
ifeq ($(CI),true)
	set -e; \
	pip install --no-deps -r backend/requirements/build.txt; \
	cd backend; \
	uv venv ./venv; \
	. ./venv/bin/activate; \
	uv pip install --no-deps -r requirements/build.txt; \
	uv pip install --no-deps --no-build-isolation \
		-r requirements/production.txt \
		-r requirements/tests.txt; \
	cd {{ copier__project_slug }}; \
	export DJANGO_SECRET_KEY="test"; \
	pytest --cov=./ --cov-report html --ds=config.settings.test
else
	$(KUBECTL_EXEC_BACKEND) -c "cd {{ copier__project_slug }} && pytest --cov=./ --cov-report html --ds=config.settings.test"
endif

{% if copier__create_nextjs_frontend %}
frontend-test: ## Execute frontend tests
ifeq ($(CI),true)
	cd frontend/; \
	npm ci; \
	npm run test
else
	$(KUBECTL_EXEC_FRONTEND) -c "npm run test"
endif

test: backend-test frontend-test  ## Run all tests
{% else %}
test: backend-test  ## Run all tests
{% endif %}

e2e-test: ## Run the browser E2E suite; reuses this project's running Tilt or starts a disposable kind cluster
	bash e2e/scripts/e2e-run.sh

## Development Targets

setup:
	cp -n .envrc.example .envrc; \
	@echo " $(YELLOW)⛭$(END) Checking if the setup is correct and all prerequisites are installed..."; \
	@MISSING=""; \
	for exec in $(PREREQUISITE_COMMANDS); do \
		if ! which $$exec > /dev/null 2>&1; then \
			MISSING="$$MISSING $$exec"; \
		fi; \
	done; \
	if [ -n "$$MISSING" ]; then \
		echo " $(RED)❌$(END)Missing executables:$$MISSING. These must be installed by you to continue"; \
		false; \
	else \
		echo " $(GREEN)✔️$(END) All prerequisites are installed."; \
	fi
	@CURRENT_CONTEXT="$$(kubectl config current-context 2>&1)"; \
	if [ "$$CURRENT_CONTEXT" = "kind-{{ copier__project_dash }}" ]; then \
		echo " $(GREEN)✔️$(END) The kubectl context is correctly set to kind-{{ copier__project_dash }}. Run 'tilt up' to start your cluster!"; \
	else \
		echo " $(YELLOW)⛭$(END) Current kubectl context is not 'kind-{{ copier__project_dash }}'. Switching context now..."; \
		if [ -z "$$(kubectl config get-contexts -o name | grep -w 'kind-{{ copier__project_dash }}$$')" ]; then \
			echo " $(YELLOW)⛭$(END) No context found for kind-{{ copier__project_dash }}. Creating one. Please wait, this may take a couple of minutes on a slower machine..."; \
			kind create cluster --name {{ copier__project_dash }} 1>/dev/null 2>/tmp/scaf_error.log; \
			echo " $(GREEN)✔️$(END) kind-{{ copier__project_dash }} cluster and context created."; \
			echo " $(BLUE)🗣️ Remember, you can safely run \"make setup\" any time to switch between Scaf projects.$(END)"; \
		fi; \
		kubectl config use-context kind-{{ copier__project_dash }} 1>/dev/null 2>/tmp/scaf_error.log; \
		echo " $(GREEN)✔️$(END) Context switched to kind-{{ copier__project_dash }}. Run 'tilt up' to start your cluster! "; \
	fi

outdated: ## Show all the outdated packages with their latest versions in the container
	$(KUBECTL_EXEC_BACKEND) -c "pip list --outdated"

pipdeptree: ## Show the dependencies of installed packages as a tree structure
	$(KUBECTL_EXEC_BACKEND) -c "uv pip tree --no-cache"

compile: ## explicitly refresh all Python dependency locks
	@docker run --rm -v $(shell pwd)/backend/requirements:/local $(PYTHON_IMAGE) /bin/bash -ec \
		"apt-get update; apt-get install -y libpq-dev; \
		 pip install --no-deps -r /local/build.txt; \
		 uv pip compile --upgrade --output-file /local/build.txt /local/build.in; \
		 uv pip compile --upgrade --generate-hashes --output-file /local/base.txt /local/base.in; \
		 uv pip compile --upgrade --constraint /local/base.txt --generate-hashes --output-file /local/production.txt /local/production.in; \
		 uv pip compile --upgrade --constraint /local/base.txt --generate-hashes --output-file /local/tests.txt /local/tests.in; \
		 uv pip compile --upgrade --constraint /local/base.txt --output-file /local/local.txt /local/local.in"

compile-frontend: frontend/package.json ## compile latest frontend dependencies to be built into the docker image
	@docker run --rm --user node -w "/app" -v $(shell pwd)/frontend:/app $(NODE_IMAGE) /bin/bash -c "npm update --package-lock-only --ignore-scripts"

init-frontend-dependencies: ## install the committed frontend dependency lock
	@docker run --rm --user $(shell id -u):$(shell id -g) -w "/app" -v $(shell pwd)/frontend:/app -e npm_config_cache=/tmp/.npm $(NODE_IMAGE) /bin/bash -c \
		"npm ci"

shell-backend:  ## Shell into the running Django container
	$(KUBECTL_EXEC_BACKEND)

{% if copier__create_nextjs_frontend %}
shell-frontend:
	$(KUBECTL_EXEC_FRONTEND)
{% endif %}

secure:  ## Analyze dependencies for security issues
	$(KUBECTL_EXEC_BACKEND) -c "safety check"

DEBUG ?= false
secrets:
	@$(call check_var,ENVIRONMENT)
	@echo "Creating sealed secrets for $$(kubectl config current-context) cluster"
	kubectl config get-contexts --no-headers | \
		grep -E "(admin@)?{{ copier__project_dash }}-$(ENVIRONMENT)" | \
		head -1 | \
		awk '{print $$2}' | \
		xargs -r kubectl config use-context
	AWS_S3_ACCESS_KEY_ID=$$(tofu -chdir=./terraform/$(ENVIRONMENT) output -raw cnpg_user_access_key) \
	AWS_S3_SECRET_ACCESS_KEY=$$(tofu -chdir=./terraform/$(ENVIRONMENT) output -raw cnpg_user_secret_key) \
{% if copier__mail_service == "Amazon SES" %}	AWS_SES_ACCESS_KEY_ID=$$(tofu -chdir=./terraform/$(ENVIRONMENT) output -raw amazon_ses_user_key) \
	AWS_SES_SECRET_ACCESS_KEY=$$(tofu -chdir=./terraform/$(ENVIRONMENT) output -raw amazon_ses_user_secret_key) \{% endif %}
	DJANGO_SECRET_KEY=$$(LC_CTYPE=C tr -dc A-Za-z0-9 </dev/urandom | head -c 32; echo) \
	ENVIRONMENT=$(ENVIRONMENT) \
	envsubst < k8s/templates/secrets.yaml.template | op inject | if [ "$(DEBUG)" = "true" ]; then cat; else kubeseal -n {{ copier__project_slug }}-$(ENVIRONMENT) --format yaml > k8s/$(ENVIRONMENT)/secrets.yaml; fi

sandbox-secrets: ## Create sealed secrets for sandbox
	$(MAKE) secrets ENVIRONMENT=sandbox

debug-sandbox-secrets: ## Debug sandbox secrets
	$(MAKE) secrets ENVIRONMENT=sandbox DEBUG=true

staging-secrets: ## Create sealed secrets for sandbox
	$(MAKE) secrets ENVIRONMENT=sandbox

debug-staging-secrets: ## Debug sandbox secrets
	$(MAKE) secrets ENVIRONMENT=sandbox DEBUG=true

prod-secrets: ## Create sealed secrets for prod
	$(MAKE) secrets ENVIRONMENT=prod

debug-prod-secrets: ## Create sealed secrets for prod
	$(MAKE) secrets ENVIRONMENT=prod DEBUG=true

ensure-uv:
	@which uv >/dev/null 2>&1 || { echo "Installing uv..."; curl -LsSf https://astral.sh/uv/install.sh | sh; }

docs: ensure-uv ## Build the Docs
	uvx  --with mkdocs-material --with mkdocs-mermaid2-plugin mkdocs build

serve-docs: ensure-uv ## Serve the Docs
	uvx  --with mkdocs-material --with mkdocs-mermaid2-plugin mkdocs serve -a localhost:8001

## Help

help: ## Show the list of all the commands and their help text
	@awk 'BEGIN 	{ FS = ":.*##"; target="";printf "\nUsage:\n  make \033[36m<target>\033[33m\n\nTargets:\033[0m\n" } \
		/^[a-zA-Z_-]+:.*?##/ { if(target=="")print ""; target=$$1; printf " \033[36m%-10s\033[0m %s\n\n", $$1, $$2 } \
		/^([a-zA-Z_-]+):/ {if(target=="")print "";match($$0, "(.*):"); target=substr($$0,RSTART,RLENGTH) } \
		/^\t## (.*)/ { match($$0, "[^\t#:\\\\]+"); txt=substr($$0,RSTART,RLENGTH);printf " \033[36m%-10s\033[0m", target; printf " %s\n", txt ; target=""} \
		/^## .*/ {match($$0, "## (.+)$$"); txt=substr($$0,4,RLENGTH);printf "\n\033[33m%s\033[0m\n", txt ; target=""} \
	' $(MAKEFILE_LIST)

.PHONY: help e2e-test check-lint-and-formatting ci ensure-uv secure build build-dev outdated pipdeptree compile destroy-data load-dump clean clean-dev squeaky_clean update check-sandbox-release check-staging-release check-prod-release

.DEFAULT_GOAL := help
