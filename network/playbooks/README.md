# R3-T03 - Network Automation with Ansible

## Overview

This module automates network interface management
within the Green NetDevOps Platform.

Ansible communicates locally with Docker containers
running FRRouting routers.

## Requirements

- Ubuntu Linux
- Docker Engine
- Containerlab
- Ansible Core 2.16.3 (tested version)
- Running network laboratory
- Local sudo permissions

## Project structure

- vars/links.yml: Network link mappings.
- tasks/manage_link.yml: Shared automation logic.
- verify.yml: Verify actual interface status.
- disable.yml: Disable authorized network links.
- enable.yml: Enable network links.

## Network links

| Link | Router | Interface | Protected |
|------|--------|-----------|-----------|
| LINK-S0 | r1 | eth1 | Yes |
| LINK-A0 | r1 | eth2 | Yes |
| LINK-A1 | r2 | eth1 | No |
| LINK-A2 | r3 | eth1 | No |

LINK-A2 is reserved for the upcoming third router.

## Usage

From the repository root:

    cd network/playbooks

### Verify a link

    ansible-playbook -i localhost, verify.yml -e "link_id=LINK-A1"

### Disable a link

    ansible-playbook -i localhost, disable.yml -e "link_id=LINK-A1"

### Enable a link

    ansible-playbook -i localhost, enable.yml -e "link_id=LINK-A1"

## Safety mechanisms

- Link identifier validation.
- Protected link checks.
- Administrative state verification.
- Idempotent operations.
- Operational state verification after execution.
- Rejection of unknown identifiers.

## Idempotence validation

| Operation | Previous state | Final state | Changed |
|-----------|----------------|-------------|---------|
| Disable 1 | UP | DOWN | 1 |
| Disable 2 | DOWN | DOWN | 0 |
| Verify | DOWN | DOWN | 0 |
| Enable 1 | DOWN | UP | 1 |
| Enable 2 | UP | UP | 0 |
| Verify | UP | UP | 0 |

All six operations completed successfully on LINK-A1.

Connectivity after restoration:
- Packets transmitted: 3
- Packets received: 3
- Packet loss: 0%
- Average RTT: 0.098 ms

## Remaining validation

- Protected link rejection tests.
- Invalid and missing identifier tests.
- Integration with the REST API.
- Integration with real k3d nodes.
- Validation of LINK-A2 after r3 deployment.
