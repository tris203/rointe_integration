"""Split Nexa installation energy statistics between devices."""

from __future__ import annotations

from typing import Any, Dict, List, Optional


def allocate_energy(
    stats: Dict[str, Any],
    zone_devices: Dict[str, List[str]],
    device_types: Dict[str, Optional[int]],
) -> Dict[str, float]:
    """Return each device's share of the installation energy in kWh.

    Nexa reports cost per zone and per product type, not per device. A device
    that is the only one left unresolved in its zone, or the only one left of
    its product type, takes the remaining cost of that zone or type. Cost that
    cannot be resolved this way is split evenly within its zone. Energy
    follows cost at the installation's average price.
    """

    total_energy = stats.get("energy") or 0
    total_cost = stats.get("cost") or 0
    if total_cost <= 0:
        return {}

    zone_left = {
        zone["id"]: zone.get("cost") or 0
        for zone in stats.get("zones") or []
        if zone.get("id")
    }
    type_left = {
        item["id"]: item.get("cost") or 0
        for item in stats.get("types") or []
        if item.get("id") is not None
    }
    zone_of = {
        device: zone for zone, devices in zone_devices.items() for device in devices
    }

    # A device in a zone without cost has used nothing.
    cost: Dict[str, float] = {
        device: 0.0 for device, zone in zone_of.items() if zone not in zone_left
    }
    # Type totals only help when the type of every remaining device is known.
    use_types = all(
        device_types.get(device) is not None for device in zone_of if device not in cost
    )

    def assign(device: str, value: float) -> None:
        value = max(value, 0.0)
        cost[device] = value
        zone_left[zone_of[device]] -= value
        if use_types:
            device_type = device_types[device]
            type_left[device_type] = type_left.get(device_type, 0) - value

    progress = True
    while progress:
        progress = False
        for zone, devices in zone_devices.items():
            pending = [device for device in devices if device not in cost]
            if len(pending) == 1:
                assign(pending[0], zone_left[zone])
                progress = True
        if use_types:
            for device_type in list(type_left):
                pending = [
                    device
                    for device in zone_of
                    if device not in cost and device_types.get(device) == device_type
                ]
                if len(pending) == 1:
                    assign(pending[0], type_left[device_type])
                    progress = True

    for zone, devices in zone_devices.items():
        pending = [device for device in devices if device not in cost]
        for device in pending:
            cost[device] = max(zone_left[zone], 0.0) / len(pending)

    return {device: value * total_energy / total_cost for device, value in cost.items()}
