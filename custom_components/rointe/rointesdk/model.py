"""Data Model enumerations and the products the integration knows."""

from __future__ import annotations

from dataclasses import dataclass
from enum import Enum


@dataclass(frozen=True)
class DeviceProfile:
    """What a kind of device reliably reports and supports.

    A device's type and product version select its profile. Readings a
    profile does not vouch for are not offered, because firmware that does
    not maintain a field still reports a placeholder for it. Every
    capability defaults to off, which is the profile of an unknown product.
    """

    product_name: str
    device_type: str
    version: str
    # status_warming tells when the element is on.
    reports_heating: bool = False
    # The status_warming value from which the element is on. Underfloor
    # thermostats report 1 while drawing their full rated power.
    heating_from: int = 2
    # In automatic mode, status names the level the device runs at, including
    # when a room programme in the Nexa app drives it instead of its schedule.
    # Otherwise the level comes from the device schedule.
    reports_level: bool = False
    # temp_surface is a real reading, not a fixed placeholder.
    surface_probe: bool = False
    # A floor probe that can regulate in manual mode and limits the floor
    # temperature (tpfl) in automatic mode.
    floor_probe: bool = False
    # User mode caps the setpoints between um_min_temp and um_max_temp.
    user_mode: bool = False


PRODUCTS: tuple[DeviceProfile, ...] = (
    DeviceProfile(
        "DeltaUltimate Radiator", "radiator", "v1",
        reports_heating=True, reports_level=True, surface_probe=True,
    ),
    DeviceProfile(
        "D-Series Radiator", "radiator", "v2",
        reports_heating=True, reports_level=True, user_mode=True,
    ),
    # v3 firmware modulates its output (PID). status_warming reads 2 except
    # during the max power timer, when it reads 1, so it never tells when the
    # element is on. Its status is a fixed placeholder.
    DeviceProfile(
        "Radiator v3", "radiator", "v3",
        surface_probe=True,
    ),
    DeviceProfile(
        "Belize/Olympia Radiator", "radiatorb", "v2",
        reports_heating=True, reports_level=True, user_mode=True,
    ),
    DeviceProfile(
        "Towel v1", "towel", "v1",
        reports_heating=True, reports_level=True, surface_probe=True,
    ),
    DeviceProfile(
        "Towel Rail", "towel", "v2",
        reports_heating=True, reports_level=True, user_mode=True,
    ),
    DeviceProfile(
        "Water Heater v1", "acs", "v1",
        reports_heating=True, reports_level=True, surface_probe=True,
    ),
    DeviceProfile(
        "Water Heater v2", "acs", "v2",
        reports_heating=True, reports_level=True, user_mode=True,
    ),
    DeviceProfile(
        "Thermostat", "therm", "v2",
        reports_heating=True, reports_level=True, heating_from=1,
        floor_probe=True, user_mode=True,
    ),
    DeviceProfile(
        "Oval Towel", "oval_towel", "v2",
        reports_heating=True, reports_level=True, user_mode=True,
    ),
)


def product_profile(device_type: str, version: str) -> DeviceProfile:
    """Return the profile for a device, or a cautious one for an unknown product."""
    for profile in PRODUCTS:
        if profile.device_type == device_type and profile.version == version:
            return profile
    return DeviceProfile(
        f"{device_type.capitalize()} {version.capitalize()}", device_type, version
    )


class Level(Enum):
    """The temperature level a device runs at."""

    COMFORT = "comfort"
    ECO = "eco"
    ICE = "ice"


class ScheduleMode(Enum):
    """Radiator schedule modes."""

    COMFORT = "C"
    ECO = "E"
    NONE = "O"
