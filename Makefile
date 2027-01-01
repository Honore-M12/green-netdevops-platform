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

export K3D_CLUSTER_NAME KUBECONFIG
export PROMETHEUS_URL NETWORK_API_URL
export ENGINE_RULES_FILE DECISION_LOG
export DRY_RUN RUN_ID

.PHONY: help up down reset test engine scenario-a scenario-b scenario-c \
        up-infra down-infra reset-infra test-infra test-node-cycle check-components

help:
	@echo "Green NetDevOps Platform"
	@echo ""
	@echo "Available commands:"
	@echo "  make up          Start the platform"
	@echo "  make down        Stop the platform"
	@echo "  make reset       Restore initial state"
	@echo "  make test        Run tests"
	@echo "  make engine      Start optimization engine"
	@echo "  make scenario-a  Run baseline scenario"
	@echo "  make scenario-b  Run HPA scenario"
	@echo "  make scenario-c  Run Green NetDevOps scenario"
	@echo "  make up-infra / down-infra    Start/stop R1 cluster and apps"
	@echo "  make test-infra              Verify real cluster and applications"
	@echo "  make test-node-cycle         Standalone R1 E5 lifecycle experiment"
	@echo "  make reset-infra             Reset R1 before network integration"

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

check-components:
	@test -f network/up.sh -a -f network/down.sh -a -f monitoring/up.sh -a -f monitoring/down.sh || { echo "R2/R3 lifecycle hooks not available yet; use make up-infra."; exit 1; }

up: check-components
	$(MAKE) up-infra
	bash network/up.sh
	bash monitoring/up.sh

down: check-components
	bash monitoring/down.sh
	bash network/down.sh
	$(MAKE) down-infra

reset:
	bash infra/scripts/reset.sh --full

test:
	engine/.venv/bin/python -m pytest engine/tests -q
	engine/.venv/bin/ruff check engine apps/api
	engine/.venv/bin/ruff format --check engine apps/api
	python3 -m unittest discover -s infra/tests -v

engine:
	engine/.venv/bin/green-optimizer

scenario-a:
	bash scenarios/run-baseline.sh

scenario-b:
	bash scenarios/run-hpa.sh

scenario-c:
	bash scenarios/run-platform.sh
