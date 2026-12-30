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

export K3D_CLUSTER_NAME KUBECONFIG PROMETHEUS_URL NETWORK_API_URL
export ENGINE_RULES_FILE DECISION_LOG DRY_RUN RUN_ID

.PHONY: help up down reset test engine scenario-a scenario-b scenario-c deploy test-node-cycle test-e1
help:
	@echo "make up | down | reset | test | engine | deploy | scenario-a/b/c"
up:
	bash infra/scripts/up.sh
down:
	k3d cluster stop green
reset:
	bash infra/scripts/reset.sh
test:
	bash infra/scripts/test.sh
engine:
	PYTHONPATH=engine/src python3 -m optimizer.main
deploy:
	bash infra/scripts/deploy.sh
test-node-cycle:
	bash infra/scripts/test-node-cycle.sh
test-e1:
	bash infra/scripts/test-e1.sh
scenario-a:
	bash scenarios/run-baseline.sh
scenario-b:
	bash scenarios/run-hpa.sh
scenario-c:
	bash scenarios/run-platform.sh
