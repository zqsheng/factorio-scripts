"""Tests for the CP-SAT placement backend."""

from __future__ import annotations

import sys

import pytest

from runtime.layout.cpsat import solve_group_anchors
from runtime import (
    LayoutPlanner,
    LayoutRules,
    PlayerPreferences,
    PrototypeData,
    ProductionCalculator,
    ProductionRequest,
)

from test_quantify_plan import fixture_payload


@pytest.fixture
def data() -> PrototypeData:
    return PrototypeData.from_payload(fixture_payload())


@pytest.fixture
def gear_plan(data: PrototypeData):
    request = ProductionRequest(
        outputs={"iron-gear-wheel": 10.0},
        available_inputs={"iron-ore": 100.0},
    )
    return ProductionCalculator(data).solve(request)


def test_cpsat_backend_reports_routing_honestly(
    data: PrototypeData, gear_plan
) -> None:
    """Known limitation: CP-SAT placement + sequential A* routing can strand
    a port (routes seal each other's corridors). The pipeline must place the
    groups, route what it can, and report the rest honestly — never fabricate
    a fully-routed layout."""
    proposal = LayoutPlanner(
        data,
        LayoutRules(
            backend="cp-sat",
            canvas_width=48,
            canvas_height=32,
            preferences=PlayerPreferences(belt_tier="red"),
        ),
    ).generate(gear_plan)
    solution = proposal.candidates[0]

    assert len(solution.buildings) == 32 + 10
    assert len(solution.routed_flows) >= 1
    assert solution.transport_cost > 0
    assert solution.verification is not None
    if solution.unrouted:
        assert solution.verification.valid is False


def test_cpsat_places_high_flow_groups_adjacently(data: PrototypeData) -> None:
    anchors = solve_group_anchors(
        groups=[("plate", 8, 4), ("gear", 8, 2)],
        flows=[("plate", "gear", 20.0)],
        input_edges=[],
        output_edges=[],
        width=24,
        height=16,
    )

    (px, py), (gx, gy) = anchors["plate"], anchors["gear"]
    plate_center = (px + 4, py + 2)
    gear_center = (gx + 4, gy + 1)
    distance = abs(plate_center[0] - gear_center[0]) + abs(
        plate_center[1] - gear_center[1]
    )
    # a 20 items/s edge dominates the small area weight: centers touch
    assert distance <= 4


def test_cpsat_is_deterministic(data: PrototypeData) -> None:
    first = solve_group_anchors(
        groups=[("a", 8, 4), ("b", 8, 2)],
        flows=[("a", "b", 20.0)],
        input_edges=[],
        output_edges=[],
        width=24,
        height=16,
    )
    second = solve_group_anchors(
        groups=[("a", 8, 4), ("b", 8, 2)],
        flows=[("a", "b", 20.0)],
        input_edges=[],
        output_edges=[],
        width=24,
        height=16,
    )

    assert first == second


def test_cpsat_boxes_never_overlap(data: PrototypeData) -> None:
    anchors = solve_group_anchors(
        groups=[("a", 8, 4), ("b", 8, 2), ("c", 4, 3)],
        flows=[("a", "b", 10.0), ("b", "c", 5.0)],
        input_edges=[("a", 20.0)],
        output_edges=[("c", 5.0)],
        width=30,
        height=24,
    )

    tiles: set[tuple[int, int]] = set()
    for group_id, (x, y) in anchors.items():
        box = dict(
            (gid, size)
            for gid, size in [("a", (8, 4)), ("b", (8, 2)), ("c", (4, 3))]
        )[group_id]
        width, height = box
        for dx in range(width):
            for dy in range(height):
                tile = (x + dx, y + dy)
                assert tile not in tiles
                tiles.add(tile)


def test_cpsat_missing_dependency_is_honest(
    data: PrototypeData, gear_plan, monkeypatch
) -> None:
    # ortools may already be imported by earlier tests: hide every module name
    # the lazy import touches so the from-import really fails.
    for name in ("ortools", "ortools.sat", "ortools.sat.python"):
        monkeypatch.setitem(sys.modules, name, None)

    with pytest.raises(ValueError, match="ortools"):
        LayoutPlanner(data, LayoutRules(backend="cp-sat")).generate(gear_plan)
