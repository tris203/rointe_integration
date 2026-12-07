"""Data objects"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime
from typing import Any


class EnergyConsumptionData:
    """Data object for energy statistics."""

    start: datetime
    end: datetime
    kwh: float
    effective_power: float

    created: datetime

    def __init__(
        self,
        start: datetime,
        end: datetime,
        kwh: float,
        effective_power: float,
        created: datetime,
    ):
        """Initialize the value."""
        self.start = start
        self.end = end
        self.kwh = kwh
        self.effective_power = effective_power
        self.created = created


@dataclass
class StoredFields:
    """The fields a write stored, and when the cloud confirmed each one.

    Times are time.monotonic() readings, so they compare with when pushes
    arrived.
    """

    values: dict[str, Any] = field(default_factory=dict)
    confirmed_at: dict[str, float] = field(default_factory=dict)

    def add(self, name: str, value: Any, confirmed_at: float) -> None:
        """Record a field the cloud confirmed."""
        self.values[name] = value
        self.confirmed_at[name] = confirmed_at

    def extend(self, other: StoredFields) -> None:
        """Record the fields of a later write."""
        self.values.update(other.values)
        self.confirmed_at.update(other.confirmed_at)
