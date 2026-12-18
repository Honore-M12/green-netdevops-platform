"""Load and validate the optimizer configuration."""

import os
from pathlib import Path
from typing import Literal

import yaml
from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    HttpUrl,
    ValidationError,
    field_validator,
    model_validator,
)

ALLOWED_STOPPABLE_NODES = (
    "k3d-green-agent-2",
    "k3d-green-agent-1",
)

PROJECT_ROOT = Path(__file__).resolve().parents[3]


class ConfigurationError(Exception):
    """Raised when the optimizer configuration is invalid."""


class StrictModel(BaseModel):
    """Reject unknown fields and implicit type conversions."""

    model_config = ConfigDict(extra="forbid", strict=True)


class GuardsConfig(StrictModel):
    min_active_nodes: int = Field(ge=2, le=4)
    protected_node_label: Literal["green/protected=true"]
    protected_namespaces: list[str]
    protected_pod_label: Literal["green/critical=true"]
    stoppable_nodes: list[str]
    action_cooldown_s: int = Field(ge=120)
    drain_timeout_s: int = Field(gt=0)
    stale_metric_s: int = Field(gt=0, le=60)

    @field_validator("protected_namespaces")
    @classmethod
    def validate_namespaces(cls, value: list[str]) -> list[str]:
        required = {"kube-system", "monitoring"}

        if not required.issubset(value):
            raise ValueError("kube-system and monitoring must remain protected")

        return value

    @field_validator("stoppable_nodes")
    @classmethod
    def validate_stoppable_nodes(cls, value: list[str]) -> list[str]:
        if len(value) != len(set(value)):
            raise ValueError("Duplicate stoppable nodes")

        if not set(value).issubset(ALLOWED_STOPPABLE_NODES):
            raise ValueError("Unauthorized stoppable node")

        expected_order = [node for node in ALLOWED_STOPPABLE_NODES if node in value]

        if value != expected_order:
            raise ValueError("Invalid consolidation order")

        return value


class ConsolidationConfig(StrictModel):
    projected_utilization_below: float = Field(gt=0, lt=1)
    for_s: Literal[120]


class RestorationConfig(StrictModel):
    utilization_above: float = Field(gt=0, le=1)
    for_s: Literal[60]


class RightsizingConfig(StrictModel):
    usage_to_request_ratio_below: float = Field(gt=0, lt=1)
    for_s: Literal[300]
    new_request: Literal["p95 sur 10 min x 1.5, minimum 50m"]
    cooldown_s: int = Field(ge=600)


class RulesConfig(StrictModel):
    consolidate_node: ConsolidationConfig
    restore_node: RestorationConfig
    rightsize_pod: RightsizingConfig

    @model_validator(mode="after")
    def validate_hysteresis(self) -> "RulesConfig":
        lower = self.consolidate_node.projected_utilization_below
        upper = self.restore_node.utilization_above

        if lower >= upper:
            raise ValueError("Consolidation threshold must be below restoration threshold")

        if (lower, upper, self.rightsize_pod.usage_to_request_ratio_below) != (0.60, 0.75, 0.30):
            raise ValueError("Optimization thresholds must match the approved rules")

        return self


class EngineConfig(StrictModel):
    loop_interval_s: Literal[30]
    dry_run: bool
    node_cpu_capacity: Literal[1]
    guards: GuardsConfig
    rules: RulesConfig


class RuntimeConfig(BaseModel):
    """Runtime settings supplied through environment variables."""

    model_config = ConfigDict(extra="forbid")

    prometheus_url: HttpUrl
    network_api_url: HttpUrl
    kubeconfig: Path
    rules_file: Path
    decision_log: Path
    cluster_name: Literal["green"]
    run_id: str
    dry_run: bool


def resolve_path(value: str) -> Path:
    """Resolve paths relative to the project root."""

    if not value.strip():
        raise ConfigurationError("Configuration path cannot be empty")

    path = Path(os.path.expandvars(value)).expanduser()

    if not path.is_absolute():
        path = PROJECT_ROOT / path

    return path.resolve()


def parse_bool(value: str) -> bool:
    """Parse a boolean without silently accepting invalid values."""

    normalized = value.strip().lower()

    if normalized == "true":
        return True

    if normalized == "false":
        return False

    raise ConfigurationError("DRY_RUN must be either true or false")


class UniqueKeyLoader(yaml.SafeLoader):
    """Reject duplicate YAML mapping keys."""

    def construct_mapping(self, node, deep=False):
        self.flatten_mapping(node)
        keys = set()

        for key_node, _ in node.value:
            key = self.construct_object(key_node, deep=deep)

            try:
                if key in keys:
                    raise yaml.YAMLError(f"Duplicate YAML key: {key}")
                keys.add(key)
            except TypeError as exc:
                raise yaml.YAMLError("Invalid YAML mapping key") from exc

        return super().construct_mapping(node, deep=deep)


def load_rules(path: Path) -> EngineConfig:
    """Read and validate the YAML rules file."""

    try:
        with path.open(encoding="utf-8") as stream:
            data = yaml.load(stream, Loader=UniqueKeyLoader)

        return EngineConfig.model_validate(data)

    except (OSError, yaml.YAMLError, ValidationError) as exc:
        raise ConfigurationError(f"Invalid rules file {path}: {exc}") from exc


def load_config() -> tuple[EngineConfig, RuntimeConfig]:
    """Load rules and apply runtime environment settings."""

    rules_file = resolve_path(os.getenv("ENGINE_RULES_FILE", "engine/config/rules.yaml"))

    engine = load_rules(rules_file)

    dry_run_env = os.getenv("DRY_RUN")

    # Live actions require explicit activation through the environment.
    dry_run = True if dry_run_env is None else parse_bool(dry_run_env)

    try:
        runtime = RuntimeConfig(
            prometheus_url=os.getenv("PROMETHEUS_URL", "http://localhost:9090"),
            network_api_url=os.getenv("NETWORK_API_URL", "http://127.0.0.1:8080"),
            kubeconfig=resolve_path(
                os.getenv(
                    "KUBECONFIG",
                    "~/.kube/green-netdevops.yaml",
                )
            ),
            rules_file=rules_file,
            decision_log=resolve_path(
                os.getenv(
                    "DECISION_LOG",
                    "engine/logs/decisions.jsonl",
                )
            ),
            cluster_name=os.getenv("K3D_CLUSTER_NAME", "green"),
            run_id=os.getenv("RUN_ID", ""),
            dry_run=dry_run,
        )

    except ValidationError as exc:
        raise ConfigurationError(f"Invalid runtime configuration: {exc}") from exc

    engine = engine.model_copy(update={"dry_run": dry_run})

    return engine, runtime
