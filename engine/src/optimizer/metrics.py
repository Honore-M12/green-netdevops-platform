"""Prometheus HTTP client and metric validation."""

import math
import time

import requests

from optimizer.models import (
    ExternalServiceError,
    InvalidMetricError,
    MetricSample,
    MetricSeries,
)

METRIC_LABELS = {
    "green_node_active": ("node",),
    "green_node_cpu_utilization": ("node",),
    "green_node_cpu_utilization_fast": ("node",),
    "green_node_power_watts": ("node",),
    "green_pod_cpu_usage_cores": ("namespace", "pod", "node"),
    "green_pod_cpu_request_cores": ("namespace", "pod", "node"),
    "green_pod_power_watts": ("namespace", "pod"),
    "green_network_power_watts": (),
    "green_total_power_watts": (),
    "green_host_rapl_watts": (),
    "network_interface_status": ("link_id", "router", "interface", "node"),
    "network_interface_bytes_per_second": ("link_id", "router", "interface", "node"),
}

BINARY_METRICS = {
    "green_node_active",
    "network_interface_status",
}


class PrometheusClient:
    def __init__(self, base_url: str, timeout: float = 5):
        self.base_url = base_url.rstrip("/")
        self.timeout = timeout
        self.session = requests.Session()

    def _request(self, endpoint, params, result_type):
        try:
            response = self.session.get(
                f"{self.base_url}/api/v1/{endpoint}",
                params=params,
                timeout=self.timeout,
            )
            response.raise_for_status()
            payload = response.json()

            if payload["status"] != "success":
                raise ExternalServiceError("Prometheus query failed")

            data = payload["data"]

            if data["resultType"] != result_type:
                raise InvalidMetricError("Unexpected Prometheus result type")

            if not isinstance(data["result"], list):
                raise InvalidMetricError("Invalid result collection")

            return data["result"]

        except (
            requests.RequestException,
            ValueError,
            KeyError,
            TypeError,
        ) as exc:
            raise ExternalServiceError(f"Prometheus request failed: {exc}") from exc

    @staticmethod
    def _sample(raw, metric, timestamp_values=False):
        try:
            if len(raw) != 2:
                raise ValueError("Invalid sample length")

            timestamp, value = map(float, raw)

        except (TypeError, ValueError) as exc:
            raise InvalidMetricError(f"Malformed sample for {metric}") from exc

        if not math.isfinite(timestamp) or not math.isfinite(value):
            raise InvalidMetricError(f"Non-finite sample for {metric}")

        if value < 0:
            raise InvalidMetricError(f"Negative value for {metric}")

        if not timestamp_values and metric in BINARY_METRICS and value not in (0, 1):
            raise InvalidMetricError(f"Invalid binary value for {metric}")

        if (
            not timestamp_values
            and metric in {"green_node_cpu_utilization", "green_node_cpu_utilization_fast"}
            and value > 1
        ):
            raise InvalidMetricError("CPU utilization exceeds 1")

        return MetricSample(timestamp, value)

    def _parse(self, rows, metric, required, matrix=False, timestamp_values=False):
        if metric not in METRIC_LABELS:
            raise InvalidMetricError(f"Unknown contractual metric: {metric}")

        if required and not rows:
            raise InvalidMetricError(f"Missing metric: {metric}")

        series = []
        identities = set()

        for row in rows:
            try:
                labels = {key: row["metric"][key] for key in METRIC_LABELS[metric]}

                if any(not isinstance(value, str) or not value for value in labels.values()):
                    raise InvalidMetricError(f"Invalid labels for {metric}")

                identity = tuple(sorted(labels.items()))

                if identity in identities:
                    raise InvalidMetricError(f"Duplicate series for {metric}: {labels}")

                identities.add(identity)

                raw_samples = row["values"] if matrix else [row["value"]]

                samples = tuple(self._sample(raw, metric, timestamp_values) for raw in raw_samples)

                if not samples:
                    raise InvalidMetricError(f"Empty series for {metric}")

                if any(
                    current.timestamp <= previous.timestamp
                    for previous, current in zip(samples, samples[1:], strict=False)
                ):
                    raise InvalidMetricError(f"Unordered samples for {metric}")

                series.append(MetricSeries(labels, samples))

            except (KeyError, TypeError) as exc:
                raise InvalidMetricError(f"Invalid series for {metric}") from exc

        return series

    def instant(
        self,
        metric: str,
        *,
        required: bool = True,
        now: float | None = None,
        max_age: float = 60,
    ) -> list[MetricSeries]:
        now = time.time() if now is None else now

        rows = self._request(
            "query",
            {"query": metric, "time": now},
            "vector",
        )

        series = self._parse(rows, metric, required)

        for item in series:
            age = now - item.samples[0].timestamp

            if age < 0 or age > max_age:
                raise InvalidMetricError(f"Invalid sample age for {metric}: {age}s")

        return series

    def history(
        self,
        metric: str,
        start: float,
        end: float,
        step: int = 15,
        *,
        required: bool = True,
    ) -> list[MetricSeries]:
        if start >= end or step <= 0:
            raise ValueError("Invalid historical query window")

        rows = self._request(
            "query_range",
            {
                "query": metric,
                "start": start,
                "end": end,
                "step": step,
            },
            "matrix",
        )

        return self._parse(rows, metric, required, matrix=True)

    def source_timestamps(
        self,
        metric: str,
        *,
        now: float,
        max_age: float = 60,
        required: bool = True,
    ) -> dict[tuple, float]:
        """Read and validate original Prometheus sample timestamps."""

        if metric not in METRIC_LABELS:
            raise InvalidMetricError(f"Unknown contractual metric: {metric}")

        rows = self._request(
            "query",
            {
                "query": f"timestamp({metric})",
                "time": now,
            },
            "vector",
        )

        if required and not rows:
            raise InvalidMetricError(f"Missing source timestamps: {metric}")

        result = {}

        for row in rows:
            try:
                labels = row["metric"]

                identity = tuple(sorted((key, labels[key]) for key in METRIC_LABELS[metric]))

                source_time = float(row["value"][1])

                if (
                    not math.isfinite(source_time)
                    or source_time > now
                    or now - source_time > max_age
                ):
                    raise InvalidMetricError(f"Stale source sample: {metric}")

                if identity in result:
                    raise InvalidMetricError(f"Duplicate source timestamp: {metric}")

                result[identity] = source_time

            except (KeyError, TypeError, ValueError, IndexError) as exc:
                raise InvalidMetricError(f"Invalid source timestamp: {metric}") from exc

        return result

    def history_source_timestamps(
        self,
        metric: str,
        start: float,
        end: float,
        step: int = 15,
        *,
        required: bool = True,
    ) -> list[MetricSeries]:
        """Retrieve source timestamps across a historical window."""

        rows = self._request(
            "query_range",
            {
                "query": f"timestamp({metric})",
                "start": start,
                "end": end,
                "step": step,
            },
            "matrix",
        )

        return self._parse(
            rows,
            metric,
            required,
            matrix=True,
            timestamp_values=True,
        )
