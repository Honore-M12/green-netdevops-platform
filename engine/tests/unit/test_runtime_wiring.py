"""Verify the executable's dependency wiring without external services."""

from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from optimizer.actions.consolidation import ConsolidationExecutor
from optimizer.actions.restoration import RestorationExecutor
from optimizer.actions.rightsizing import RightsizingExecutor
from optimizer.config import PROJECT_ROOT, load_rules
from optimizer.main import build_runtime
from optimizer.models import ExternalServiceError
from optimizer.transactions import TransactionStore


@pytest.fixture
def assembly(monkeypatch, tmp_path):
    config = load_rules(PROJECT_ROOT / "engine/config/rules.yaml")
    settings = SimpleNamespace(
        prometheus_url="http://localhost:9090",
        network_api_url="http://127.0.0.1:8080",
        kubeconfig=tmp_path / "kubeconfig",
        decision_log=tmp_path / "decisions.jsonl",
        run_id="wiring-test",
    )
    kube = Mock()
    kube_factory = Mock(return_value=kube)
    apps = Mock()
    autoscaling = Mock()
    monkeypatch.setattr("optimizer.main.KubernetesClient", kube_factory)
    monkeypatch.setattr("optimizer.main.client.AppsV1Api", Mock(return_value=apps))
    monkeypatch.setattr("optimizer.main.client.AutoscalingV2Api", Mock(return_value=autoscaling))
    return config, settings, kube, kube_factory, apps, autoscaling


def test_dry_run_wiring_does_not_load_nodes(assembly, monkeypatch):
    config, settings, kube, _, apps, autoscaling = assembly
    loader = Mock(side_effect=ModuleNotFoundError("nodes.py not delivered"))
    monkeypatch.setattr("optimizer.main.import_module", loader)

    runtime = build_runtime(config, settings, Mock())

    loader.assert_not_called()
    assert runtime.config.dry_run
    assert runtime.consolidation_executor is None
    assert runtime.restoration_executor is None
    assert runtime.recovery_executor is None

    rightsize = runtime.rightsizing_executor
    assert isinstance(rightsize, RightsizingExecutor)
    assert rightsize.collector is runtime.collector
    assert rightsize.journal is runtime.journal
    assert rightsize.transactions is runtime.transactions
    assert rightsize.workloads.core is kube.api
    assert rightsize.workloads.apps is apps
    assert rightsize.workloads.autoscaling is autoscaling
    assert rightsize.execute(Mock()).result == "skipped"
    apps.patch_namespaced_deployment.assert_not_called()


def test_live_mode_requires_r1_driver(assembly, monkeypatch):
    config, settings, _, kube_factory, _, _ = assembly
    config = config.model_copy(update={"dry_run": False})
    monkeypatch.setattr(
        "optimizer.main.import_module",
        Mock(side_effect=ModuleNotFoundError("optimizer.actions.nodes")),
    )

    with pytest.raises(ExternalServiceError, match="requires R1"):
        build_runtime(config, settings, Mock())

    kube_factory.assert_not_called()


def test_live_mode_rejects_invalid_driver(assembly, monkeypatch):
    config, settings, _, kube_factory, _, _ = assembly
    config = config.model_copy(update={"dry_run": False})
    driver = SimpleNamespace(stop_node=Mock(), start_node=None)
    monkeypatch.setattr("optimizer.main.import_module", Mock(return_value=driver))

    with pytest.raises(ExternalServiceError, match="callable"):
        build_runtime(config, settings, Mock())

    kube_factory.assert_not_called()


def test_live_wiring_shares_adapters_and_transaction_store(assembly, monkeypatch):
    config, settings, kube, _, _, _ = assembly
    config = config.model_copy(update={"dry_run": False})
    driver = SimpleNamespace(stop_node=Mock(), start_node=Mock())
    loader = Mock(return_value=driver)
    monkeypatch.setattr("optimizer.main.import_module", loader)
    transactions = TransactionStore(settings.decision_log.parent)

    runtime = build_runtime(config, settings, Mock(), transactions=transactions)

    loader.assert_called_once_with("optimizer.actions.nodes")
    assert isinstance(runtime.consolidation_executor, ConsolidationExecutor)
    assert isinstance(runtime.restoration_executor, RestorationExecutor)
    assert isinstance(runtime.recovery_executor, RestorationExecutor)
    assert isinstance(runtime.rightsizing_executor, RightsizingExecutor)

    operations = runtime.consolidation_executor.operations
    assert operations.collector is runtime.collector
    assert operations.kubernetes.api is kube.api
    assert operations.network is runtime.collector.network
    assert operations.docker is runtime.collector.docker
    assert operations.journal is runtime.journal
    assert operations.transactions is transactions
    assert operations._stop_node is driver.stop_node
    assert operations._start_node is driver.start_node
    assert runtime.restoration_executor.operations is operations
    assert runtime.recovery_executor.operations is operations
    assert runtime.restoration_executor.revalidate == operations.revalidate_restoration
    assert (
        runtime.restoration_executor.redistribute.workloads
        is runtime.rightsizing_executor.workloads
    )
    assert runtime.recovery_executor.redistribute is None
    assert runtime.recovery_executor.revalidate == operations.revalidate_recovery

    for executor in (
        runtime.consolidation_executor,
        runtime.restoration_executor,
        runtime.recovery_executor,
        runtime.rightsizing_executor,
    ):
        assert executor.transactions is transactions

    driver.stop_node.assert_not_called()
    driver.start_node.assert_not_called()
    kube.api.patch_node.assert_not_called()
