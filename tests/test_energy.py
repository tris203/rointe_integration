"""Splitting installation energy between devices."""

from custom_components.rointe.rointesdk.energy import allocate_energy

STATS = {
    "energy": 50.0,
    "cost": 10.0,
    "zones": [{"id": "a", "cost": 4.0}, {"id": "b", "cost": 6.0}],
    "types": [{"id": 1, "cost": 7.0}, {"id": 2, "cost": 3.0}],
}


def test_zone_and_type_totals_resolve_shared_zones() -> None:
    # Zone b holds a radiator (1) and a towel rail (2). Zone a's radiator takes
    # all of zone a, leaving 3 of type 1 for zone b's radiator.
    shares = allocate_energy(
        STATS, {"a": ["rad-a"], "b": ["rad-b", "towel-b"]}, {"rad-a": 1, "rad-b": 1, "towel-b": 2}
    )
    assert shares == {"rad-a": 20.0, "rad-b": 15.0, "towel-b": 15.0}


def test_unknown_types_split_a_shared_zone_evenly() -> None:
    shares = allocate_energy(STATS, {"a": ["rad-a"], "b": ["one", "two"]}, {})
    assert shares == {"rad-a": 20.0, "one": 15.0, "two": 15.0}


def test_zone_without_cost_used_nothing() -> None:
    shares = allocate_energy(STATS, {"a": ["rad-a"], "b": ["x"], "c": ["idle"]}, {})
    assert shares["idle"] == 0.0


def test_no_cost_means_no_shares() -> None:
    assert allocate_energy({"energy": 5, "cost": 0}, {"a": ["x"]}, {}) == {}
