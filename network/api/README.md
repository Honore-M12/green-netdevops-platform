# Green NetDevOps - Network REST API

## Overview

REST API for monitoring and controlling laboratory network
interfaces using FastAPI, Ansible, Docker and Containerlab.

## Architecture

- FastAPI: REST interface.
- Ansible: network automation.
- Docker: container management.
- FRRouting: virtual routers.
- Containerlab: network topology.

## Installation

    cd network/api
    python3 -m venv .venv
    source .venv/bin/activate
    python -m pip install -r requirements.txt

## Start the API

    python -m uvicorn main:app --host 127.0.0.1 --port 8080

## API Documentation

- Swagger: http://127.0.0.1:8080/docs
- ReDoc: http://127.0.0.1:8080/redoc
- OpenAPI: http://127.0.0.1:8080/openapi.json

## REST Endpoints

| Method | Endpoint | Description |
|--------|----------|-------------|
| GET | /health | API availability |
| GET | /links | List deployed links |
| GET | /links/{link_id} | Interface status |
| POST | /links/{link_id}/disable | Disable link |
| POST | /links/{link_id}/enable | Enable link |
| POST | /links/reset | Restore all deployed links |

## Network Mapping

| Link | Router | Interface | Protected |
|------|--------|-----------|-----------|
| LINK-S0 | r1 | eth1 | Yes |
| LINK-A0 | r1 | eth2 | Yes |
| LINK-A1 | r2 | eth1 | No |
| LINK-A2 | r3 | eth1 | No |

LINK-A2 is deployed on router r3.

## HTTP Response Codes

- 200: Successful operation.
- 403: Protected link.
- 404: Unknown identifier.
- 500: Automation failure.

## Automated Tests

    python -m pytest tests/ -v

## Initial topology validation results

| Test | Result |
|------|--------|
| Automated tests | 12 passed |
| GET /links | 1.983 seconds |
| First RESET | 2.696 seconds |
| Second RESET | 2.626 seconds |
| Connectivity restoration | 0% packet loss |

## Security

- Localhost binding.
- Protected network interfaces.
- Link identifier validation.
- Ansible execution timeout.
- Interface state verification.
- Idempotent operations.

## Current Limitations

The current topology contains three FRR routers and four
Alpine containers representing Kubernetes nodes.

The RESET endpoint currently restores four deployed links.

Automated API tests use mocked Ansible responses.
Real interface operations were validated separately.

## Author

Amine Laghaout - R3 Network and Programmability
