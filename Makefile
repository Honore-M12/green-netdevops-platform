.DEFAULT_GOAL := help
SHELL := /bin/bash
K3D_CLUSTER_NAME ?= green
KUBECONFIG ?= $(HOME)/.kube/green-netdevops.yaml
PROMETHEUS_URL ?= http://localhost:9090
NETWORK_API_URL ?= http://127.0.0.1:8080
ENGINE_RULES_FILE ?= engine/config/rules.yaml
DECISION_LOG ?= engine/logs/decisions.jsonl
DRY_RUN ?= true
RUN_ID ?=
ENGINE_PYTHON ?= engine/.venv/bin/python
RUFF ?= engine/.venv/bin/ruff
export K3D_CLUSTER_NAME KUBECONFIG PROMETHEUS_URL NETWORK_API_URL
export ENGINE_RULES_FILE DECISION_LOG DRY_RUN RUN_ID

.PHONY: help up down reset test engine scenario-a scenario-b scenario-c up-infra down-infra reset-infra test-infra test-node-cycle test-e1 deploy
help:
	@echo "Platform: make up | down | reset | test | engine | deploy | scenario-a/b/c"
	@echo "R1: make up-infra | down-infra | reset-infra | test-infra | test-node-cycle | test-e1"
up:
	bash infra/scripts/platform.sh up
down:
	bash infra/scripts/platform.sh down
reset:
	bash infra/scripts/reset.sh --full
up-infra:
	bash infra/scripts/up.sh
down-infra:
	bash infra/scripts/down.sh
reset-infra:
	bash infra/scripts/reset.sh --infra-only
test-infra:
	bash infra/scripts/test-infra.sh
test-node-cycle:
	bash infra/scripts/test-node-cycle.sh
test-e1:
	bash infra/scripts/test-e1.sh
deploy:
	bash infra/scripts/platform.sh deploy
test:
	python3 -m unittest discover -s infra/tests -v
	$(ENGINE_PYTHON) -m pytest engine/tests -q
	$(RUFF) check engine apps/api
	$(RUFF) format --check engine apps/api
engine:
	$(ENGINE_PYTHON) -m optimizer.main
scenario-a:
	bash scenarios/run-baseline.sh
scenario-b:
	bash scenarios/run-hpa.sh
scenario-c:
	bash scenarios/run-platform.sh
