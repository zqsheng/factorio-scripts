"""Regression tests for the belt-routing engine ported from layout-optimizer."""

from __future__ import annotations

import pytest

from runtime import (
    BeltKind,
    BeltPath,
    BeltSegment,
    Grid,
    Lab,
    LabCluster,
    LabKind,
    LayoutOptimizer,
    LayoutPlanningError,
    UndergroundBeltKind,
    UndergroundBeltPath,
    a_star,
    manhattan,
)


def test_a_star_finds_straight_path() -> None:
    grid = Grid(width=10, height=3)

    path = a_star(grid, (0, 1), (9, 1))

    assert path is not None
    assert path[0] == (0, 1)
    assert path[-1] == (9, 1)
    assert len(path) == 10
    assert all(y == 1 for _, y in path)


def test_a_star_routes_around_obstacle() -> None:
    grid = Grid(width=5, height=3, obstacles=[(2, 1)])

    path = a_star(grid, (0, 1), (4, 1))

    assert path is not None
    assert (2, 1) not in path
    # detour of two steps around the single blocked tile
    assert len(path) == 7


def test_a_star_returns_none_when_blocked() -> None:
    grid = Grid(
        width=5,
        height=5,
        obstacles=[(3, 3), (4, 3), (3, 4), (5, 4), (3, 5), (4, 5), (5, 5)],
    )

    assert a_star(grid, (0, 0), (4, 4)) is None


def test_belt_path_metrics_with_one_turn() -> None:
    path = BeltPath.from_path(
        (0, 0),
        (2, 2),
        [(0, 0), (1, 0), (2, 0), (2, 1), (2, 2)],
        belt_kind=BeltKind.RED,
    )

    assert path.length == 4
    assert path.turns == 1
    assert path.capacity == 30.0
    assert path.travel_time == pytest.approx(4 / 30)
    assert path.cost == pytest.approx(4.0 + 2.0)


def test_belt_path_capacity_is_min_across_segments() -> None:
    path = BeltPath(
        source=(0, 0),
        target=(0, 3),
        segments=(
            BeltSegment(path=((0, 0), (0, 1), (0, 2)), mode="belt", belt_kind=BeltKind.RED),
            BeltSegment(
                path=((0, 2), (0, 3)),
                mode="underground",
                underground_kind=UndergroundBeltKind.YELLOW,
            ),
        ),
    )

    assert path.capacity == 15.0
    assert path.travel_time == pytest.approx(2 / 30 + 1 / 15)
    assert path.cost == pytest.approx(2.0 + 10.0)


def test_underground_distance_validation() -> None:
    valid = UndergroundBeltPath(
        source=(0, 0),
        target=(0, 4),
        path=((0, 0), (0, 1), (0, 2), (0, 3), (0, 4)),
    )
    invalid = UndergroundBeltPath(
        source=(0, 0),
        target=(0, 5),
        path=((0, 0), (0, 1), (0, 2), (0, 3), (0, 4), (0, 5)),
    )

    assert valid.length == 4
    assert valid.is_valid_distance() is True
    assert valid.total_cost == 40
    assert invalid.length == 5
    assert invalid.is_valid_distance() is False


def test_optimizer_reserves_routed_tiles() -> None:
    optimizer = LayoutOptimizer(width=12, height=6)
    optimizer.add_link((1, 2), (10, 2), "left-to-right", BeltKind.RED)
    optimizer.add_link((10, 4), (1, 4), "right-to-left", BeltKind.BLUE)

    network = optimizer.optimize()

    first_tiles = set(network.paths[0].full_path)
    second_tiles = set(network.paths[1].full_path)
    assert first_tiles.isdisjoint(second_tiles)
    assert network.total_length == sum(path.length for path in network.paths)
    assert network.bottleneck_capacity == 30.0


def test_optimizer_raises_when_no_route_exists() -> None:
    optimizer = LayoutOptimizer(
        width=6,
        height=6,
        obstacles=[(2, 3), (3, 3), (2, 4), (4, 4), (2, 5), (3, 5), (4, 5), (5, 5)],
    )
    optimizer.add_link((0, 0), (4, 4), "trapped")

    with pytest.raises(LayoutPlanningError, match="No path found"):
        optimizer.optimize()


def test_add_lab_reserves_footprint_and_rejects_overlap() -> None:
    optimizer = LayoutOptimizer(width=10, height=10)
    optimizer.add_lab((2, 2), LabKind.STANDARD)

    assert {(2, 2), (2, 3), (3, 2), (3, 3)} <= optimizer.grid.obstacles

    with pytest.raises(LayoutPlanningError, match="overlaps reserved tiles"):
        optimizer.add_lab((3, 3), LabKind.STANDARD)


def test_find_free_position_for_lab_moves_off_occupied_spot() -> None:
    optimizer = LayoutOptimizer(width=10, height=10)
    optimizer.add_lab((0, 0), LabKind.STANDARD)

    position = optimizer.find_free_position_for_lab((0, 0), LabKind.STANDARD)

    assert position is not None
    assert position != (0, 0)
    candidate = Lab(position=position, lab_kind=LabKind.STANDARD)
    assert optimizer._is_footprint_free(candidate.footprint())


def test_lab_cluster_aggregates_kinds() -> None:
    cluster = LabCluster(
        labs=(
            Lab(position=(0, 0), lab_kind=LabKind.STANDARD),
            Lab(position=(10, 0), lab_kind=LabKind.BIOLAB),
        )
    )

    assert cluster.lab_count == 2
    assert cluster.biolab_count() == 1
    assert cluster.total_cost == 110
    assert cluster.total_energy_consumption_kw == pytest.approx(360.0)
    assert cluster.average_effective_speed == pytest.approx((1.0 + 4.0) / 2)
    assert cluster.total_module_slots == 6


def test_render_marks_paths_and_labs() -> None:
    optimizer = LayoutOptimizer(width=8, height=4)
    optimizer.add_link((0, 0), (7, 0), "main", BeltKind.YELLOW)
    optimizer.add_lab((3, 2), LabKind.STANDARD)
    network = optimizer.optimize()

    rendered = optimizer.render(network)

    assert "S" in rendered
    assert "T" in rendered
    assert "*" in rendered
    assert "L" in rendered
    assert manhattan((0, 0), (7, 0)) == 7
