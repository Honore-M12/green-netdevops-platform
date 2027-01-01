# Green NetDevOps Platform

## Overview

Green NetDevOps Platform is an academic project focused on
energy-aware infrastructure optimization, Kubernetes,
network programmability and DevOps automation.

The platform combines infrastructure monitoring, energy
estimation, automated resource optimization and programmable
network management.

## Architecture

- Infrastructure: Docker, k3d and Kubernetes.
- Monitoring: Prometheus, Grafana and Kepler.
- Network: Containerlab and FRRouting.
- Optimization engine: Python.
- Automation: Makefile and GitHub Actions.

## Repository structure

| Directory | Description |
|---|---|
| contracts/ | Technical contract and detailed task plan |
| infra/ | Kubernetes infrastructure and automation |
| apps/ | Application workloads |
| monitoring/ | Metrics, dashboards and energy monitoring |
| scenarios/ | Experimental scenarios and results |
| network/ | Network topology, API and automation |
| engine/ | Optimization rules and decision engine |
| docs/ | Architecture and project documentation |
| tests/ | Integration tests |
| .github/ | GitHub workflows and PR template |

## Team organization

| Role | Responsibility | Branch |
|---|---|---|
| R1 | Infrastructure and DevOps | feature/infra |
| R2 | Energy monitoring and scenarios | feature/monitoring |
| R3 | Network and programmability | feature/network |
| R4 | Optimization engine | feature/engine |

## Getting started

Clone the repository:

    git clone https://github.com/Honore-M12/green-netdevops-platform.git
    cd green-netdevops-platform

Switch to your assigned branch:

    git switch feature/<component>

Synchronize with the main branch:

    git fetch origin
    git merge origin/main

## Technical documentation

The contracts/ directory contains the reference documents:

- Technical contract v1.2
- Detailed task plan

All components must respect the shared technical specifications.

## Collaboration

Each member works on their assigned branch.
Changes are integrated into main through Pull Requests.

See docs/git-workflow.md for more information.

## Project status

Under development.

## R1 infrastructure

See [infra/README.md](infra/README.md) for local commands, integration
dependencies and remaining validation.
