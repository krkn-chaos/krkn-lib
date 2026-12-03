"""Match Kubernetes GPU resource names without loading a Kubernetes client."""


def is_gpu_resource(name: str, resource_name: str | None = None) -> bool:
    """Match NVIDIA GPU resources and an optional exact custom name."""
    return name != "nvidia.com/hostdev" and (
        name == "nvidia.com/gpu"
        or name.startswith(("nvidia.com/gpu.", "nvidia.com/mig-"))
        or name == resource_name
    )
