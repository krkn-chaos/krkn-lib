"""Shared conversion from NVIDIA query results to snapshot contents."""

from __future__ import annotations

from collections.abc import Collection, Mapping

from .models import (
    Measurement,
    MigPartition,
    PhysicalGpu,
    _select_snapshot_measurements,
)
from .parsers import NvidiaQuery, field_definition

_ABSENT_FROM_QUERY = "absent from fresh NVIDIA query"


def device_scopes(
    gpus: list[PhysicalGpu], mig_partitions: list[MigPartition]
) -> dict[str, str]:
    return {
        device.uuid: scope
        for devices, scope in (
            (gpus, "physical_gpu"),
            (mig_partitions, "mig_partition"),
        )
        for device in devices
        if device.uuid
    }


def query_result_to_snapshot_parts(
    query: NvidiaQuery | None,
    *,
    source: str,
    fields: set[str],
    device_uuids: Collection[str] | None = None,
    known_device_scopes: Mapping[str, str] | None = None,
    query_error: str | None = None,
) -> tuple[list[Measurement], list[str]]:
    """Build measurements and errors for a single access path.

    Existing and synthesized measurements use ``source`` verbatim. Known
    scopes preserve the inventory's physical/MIG identity for devices absent
    from this fresh query.
    """
    measurements = query.measurements if query is not None else []
    for measurement in measurements:
        measurement.source = source

    if device_uuids is None:
        return measurements, [query_error] if query_error is not None else []

    scopes = (
        device_scopes(query.gpus, query.mig_partitions)
        if query is not None
        else {}
    )
    available_device_uuids = set(scopes)
    if known_device_scopes is not None:
        for uuid, scope in known_device_scopes.items():
            scopes.setdefault(uuid, scope)
    measurements, missing = _select_snapshot_measurements(
        measurements,
        device_uuids=device_uuids,
        available_device_uuids=available_device_uuids,
        fields=fields,
        field_metadata={name: field_definition(name) for name in fields},
        device_scopes=scopes,
        source=source,
        unavailable_reason=(
            query_error
            if query_error is not None
            else f"device {_ABSENT_FROM_QUERY}"
        ),
    )
    errors = (
        [query_error]
        if query_error is not None
        else [f"device {uuid} {_ABSENT_FROM_QUERY}" for uuid in missing]
    )
    return measurements, errors
