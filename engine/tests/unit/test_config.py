"""Tests for configuration loading and safety constraints."""

import pytest
import yaml

from optimizer.config import (
    PROJECT_ROOT,
    ConfigurationError,
    load_config,
    load_rules,
)

RULES_FILE = PROJECT_ROOT / "engine/config/rules.yaml"

ENV_KEYS = (
    "ENGINE_RULES_FILE",
    "DRY_RUN",
    "PROMETHEUS_URL",
    "NETWORK_API_URL",
    "KUBECONFIG",
    "DECISION_LOG",
    "K3D_CLUSTER_NAME",
    "RUN_ID",
)


@pytest.fixture(autouse=True)
def clean_environment(monkeypatch):
    """Keep tests independent of the developer environment."""

    for key in ENV_KEYS:
        monkeypatch.delenv(key, raising=False)


@pytest.fixture
def rules_data():
    """Use the actual project configuration as a baseline."""

    return yaml.safe_load(RULES_FILE.read_text())


def test_default_configuration():
    engine, runtime = load_config()

    assert engine.dry_run is True
    assert runtime.dry_run is True
    assert engine.guards.min_active_nodes == 2
    assert runtime.cluster_name == "green"
    assert runtime.rules_file == RULES_FILE


def test_live_mode_requires_explicit_activation(monkeypatch, tmp_path, rules_data):
    rules_data["dry_run"] = False

    path = tmp_path / "rules.yaml"
    path.write_text(yaml.safe_dump(rules_data))

    monkeypatch.setenv("ENGINE_RULES_FILE", str(path))

    engine, runtime = load_config()
    assert engine.dry_run is True
    assert runtime.dry_run is True

    monkeypatch.setenv("DRY_RUN", "false")

    engine, runtime = load_config()
    assert engine.dry_run is False
    assert runtime.dry_run is False


def test_invalid_dry_run(monkeypatch):
    monkeypatch.setenv("DRY_RUN", "invalid")

    with pytest.raises(ConfigurationError, match="DRY_RUN"):
        load_config()


@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("min_active_nodes", 1),
        ("stoppable_nodes", ["k3d-green-server-0"]),
        ("stoppable_nodes", ["k3d-green-agent-0"]),
        (
            "stoppable_nodes",
            ["k3d-green-agent-1", "k3d-green-agent-2"],
        ),
        ("protected_namespaces", ["kube-system"]),
        ("action_cooldown_s", -1),
    ],
)
def test_invalid_guards_are_rejected(tmp_path, rules_data, field, value):
    rules_data["guards"][field] = value

    path = tmp_path / "rules.yaml"
    path.write_text(yaml.safe_dump(rules_data))

    with pytest.raises(ConfigurationError):
        load_rules(path)


def test_invalid_hysteresis(tmp_path, rules_data):
    rules_data["rules"]["consolidate_node"]["projected_utilization_below"] = 0.80

    path = tmp_path / "rules.yaml"
    path.write_text(yaml.safe_dump(rules_data))

    with pytest.raises(ConfigurationError, match="threshold"):
        load_rules(path)


def test_duplicate_yaml_keys(tmp_path):
    path = tmp_path / "rules.yaml"

    path.write_text(RULES_FILE.read_text() + "\ndry_run: false\n")

    with pytest.raises(ConfigurationError, match="Duplicate YAML key"):
        load_rules(path)


def test_missing_rules_file(tmp_path):
    with pytest.raises(ConfigurationError):
        load_rules(tmp_path / "missing.yaml")


def test_invalid_runtime_url(monkeypatch):
    monkeypatch.setenv("PROMETHEUS_URL", "not-a-url")

    with pytest.raises(ConfigurationError):
        load_config()


@pytest.mark.parametrize(
    ("section", "field", "value"),
    [
        ("guards", "action_cooldown_s", 119),
        ("guards", "stale_metric_s", 61),
        ("consolidate_node", "for_s", 1),
        ("consolidate_node", "projected_utilization_below", 0.70),
        ("restore_node", "for_s", 15),
        ("rightsize_pod", "cooldown_s", 599),
    ],
)
def test_contract_rules_cannot_be_weakened(tmp_path, rules_data, section, field, value):
    target = rules_data["guards"] if section == "guards" else rules_data["rules"][section]
    target[field] = value
    path = tmp_path / "rules.yaml"
    path.write_text(yaml.safe_dump(rules_data))
    with pytest.raises(ConfigurationError):
        load_rules(path)
