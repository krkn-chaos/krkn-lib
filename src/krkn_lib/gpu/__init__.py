"""Read-only NVIDIA GPU discovery and on-demand measurements."""

from importlib import import_module as _import_module

from .models import (
    Availability,
    GpuInventory,
    GpuNode,
    GpuSnapshot,
    Measurement,
    WorkloadMapping,
)
from .resources import is_gpu_resource
from .telemetry import (
    GpuObservation,
    GpuRestoration,
    GpuScenarioTelemetry,
    GpuWorkerTelemetry,
)

__all__ = [
    "AccessPod",
    "Availability",
    "GpuInventory",
    "GpuNode",
    "GpuObservation",
    "GpuPodCandidate",
    "GpuRestoration",
    "GpuScenarioTelemetry",
    "GpuSnapshot",
    "GpuWorkerTelemetry",
    "Measurement",
    "LocalNvmlSource",
    "NvidiaGpuInspector",
    "WorkloadMapping",
    "MEMORY_FIELDS",
    "is_gpu_resource",
    "list_gpu_nodes",
    "list_gpu_pod_candidates",
    "snapshot_local_gpus",
]

# Keep model imports independent of the GPU collection backends.
_ACCESS_EXPORTS = {
    "AccessPod": ".reader",
    "GpuPodCandidate": ".metadata",
    "LocalNvmlSource": ".nvml",
    "MEMORY_FIELDS": ".local",
    "NvidiaGpuInspector": ".inspector",
    "list_gpu_nodes": ".metadata",
    "list_gpu_pod_candidates": ".metadata",
    "snapshot_local_gpus": ".local",
}


def __getattr__(name: str):
    module = _ACCESS_EXPORTS.get(name)
    if module is None:
        raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
    value = getattr(_import_module(module, __name__), name)
    globals()[name] = value
    return value


def __dir__() -> list[str]:
    return sorted(globals().keys() | _ACCESS_EXPORTS.keys())
