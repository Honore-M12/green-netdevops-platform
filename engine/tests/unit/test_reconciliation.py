"""Startup recovery planning tests."""

from dataclasses import replace

import pytest

from optimizer.actions.network import LINK_TOPOLOGY
from optimizer.config import PROJECT_ROOT, load_rules
from optimizer.models import NetworkLink, NodeState
from optimizer.reconciliation import plan_reconciliation

AGENT1 = "k3d-green-agent-1"
AGENT2 = "k3d-green-agent-2"


@pytest.fixture
def config():
    return load_rules(PROJECT_ROOT / "engine/config/rules.yaml")


@pytest.fixture
def platform():
    nodes = tuple(
        NodeState(
            name=node,
            ready=True,
            schedulable=True,
            protected=link_id in {"LINK-S0", "LINK-A0"},
            container_exists=True,
            container_running=True,
        )
        for link_id, (node, _, _) in LINK_TOPOLOGY.items()
    )

    links = tuple(
        NetworkLink(link_id, node, router, interface, "up")
        for link_id, (node, router, interface) in LINK_TOPOLOGY.items()
    )

    return nodes, links


def test_healthy_platform(config, platform):
    nodes, links = platform

    plan = plan_reconciliation(nodes, links, config)

    assert not plan.blocked
    assert plan.restore_nodes == ()


def test_stopped_nodes_recovery_order(config, platform):
    nodes, links = platform

    nodes = tuple(
        replace(
            node,
            ready=False,
            schedulable=False,
            container_running=False,
        )
        if node.name in {AGENT1, AGENT2}
        else node
        for node in nodes
    )

    links = tuple(
        replace(link, status="down") if link.node in {AGENT1, AGENT2} else link for link in links
    )

    plan = plan_reconciliation(nodes, links, config)

    assert not plan.blocked
    assert plan.restore_nodes == (AGENT1, AGENT2)


def test_partial_consolidation(config, platform):
    nodes, links = platform

    nodes = tuple(
        replace(node, schedulable=False) if node.name == AGENT2 else node for node in nodes
    )

    links = tuple(replace(link, status="down") if link.node == AGENT2 else link for link in links)

    plan = plan_reconciliation(nodes, links, config)

    assert plan.restore_nodes == (AGENT2,)


def test_missing_container_blocks(config, platform):
    nodes, links = platform

    nodes = tuple(
        replace(node, container_exists=False) if node.name == AGENT2 else node for node in nodes
    )

    assert plan_reconciliation(nodes, links, config).blocked


def test_protected_node_failure(config, platform):
    nodes, links = platform

    nodes = tuple(replace(node, ready=False) if node.protected else node for node in nodes)

    assert plan_reconciliation(nodes, links, config).blocked


def test_missing_link_blocks(config, platform):
    nodes, links = platform

    assert plan_reconciliation(nodes, links[:-1], config).blocked


def test_not_ready_running_node(config, platform):
    nodes, links = platform

    nodes = tuple(replace(node, ready=False) if node.name == AGENT2 else node for node in nodes)

    plan = plan_reconciliation(nodes, links, config)

    assert not plan.blocked
    assert plan.restore_nodes == (AGENT2,)
