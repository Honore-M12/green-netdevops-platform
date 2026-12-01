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

.PHONY: help up down reset test engine scenario-a scenario-b scenario-c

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

up down reset test engine scenario-a scenario-b scenario-c:
	@echo "Target '$@' is not implemented yet."
	@exit 1
