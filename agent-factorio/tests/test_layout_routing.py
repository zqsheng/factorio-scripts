"""Regression tests for the belt-routing engine ported from layout-optimizer."""

from __future__ import annotations

import pytest

from runtime import (
    FlowJunction,
    FlowNetwork,
    FlowPath,
    FlowSegment,
    Grid,
    Inserter,
    LayoutOptimizer,
    LayoutPlanningError,
    PrototypeData,
    a_star,
    configure_belt_tiers,
    manhattan,
)

from test_quantify_plan import fixture_payload


@pytest.fixture(autouse=True)
def _belt_tiers() -> None:
    configure_belt_tiers(PrototypeData.from_payload(fixture_payload()).belt_tiers)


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


def test_flow_path_metrics_with_one_turn() -> None:
    path = FlowPath.from_path(
        (0, 0),
        (2, 2),
        [(0, 0), (1, 0), (2, 0), (2, 1), (2, 2)],
        tier="red",
    )

    assert path.length == 4
    assert path.turns == 1
    assert path.capacity == 30.0
    assert path.travel_time == pytest.approx(4 / 30)
    assert path.cost == pytest.approx(4.0 + 2.0)


def test_flow_path_capacity_is_min_across_segments() -> None:
    path = FlowPath(
        source=(0, 0),
        target=(0, 3),
        segments=(
            FlowSegment(path=((0, 0), (0, 1), (0, 2)), mode="belt", tier="red"),
            FlowSegment(path=((0, 2), (0, 3)), mode="underground", tier="yellow"),
        ),
    )

    assert path.capacity == 15.0
    assert path.travel_time == pytest.approx(2 / 30 + 1 / 15)
    assert path.cost == pytest.approx(3.0)


def test_underground_segments_enforce_max_distance() -> None:
    valid = FlowSegment(
        path=((0, 0), (0, 1), (0, 2), (0, 3), (0, 4)),
        mode="underground",
        tier="yellow",
    )

    assert valid.length == 4
    assert valid.segment_cost == pytest.approx(4.0)
    assert valid.travel_time == pytest.approx(4 / 15)

    with pytest.raises(ValueError, match="exceeds tier maximum"):
        FlowSegment(
            path=((0, 0), (0, 1), (0, 2), (0, 3), (0, 4), (0, 5)),
            mode="underground",
            tier="yellow",
        )


def test_segment_paths_must_be_tile_adjacent() -> None:
    with pytest.raises(ValueError, match="adjacent tiles"):
        FlowSegment(path=((0, 0), (2, 0)))


def test_inserter_alignment_is_validated() -> None:
    standard = Inserter(position=(2, 1), source=(1, 1), target=(3, 1))
    assert standard.name == ""

    long_handed = Inserter(
        name="long-handed-inserter", position=(2, 1), source=(0, 1), target=(4, 1)
    )
    assert long_handed.source == (0, 1)

    with pytest.raises(ValueError, match="midpoint"):
        Inserter(position=(2, 2), source=(1, 1), target=(3, 1))

    with pytest.raises(ValueError, match="span 2"):
        Inserter(position=(4, 1), source=(1, 1), target=(7, 1))


def test_flow_junction_ports_are_limited() -> None:
    junction = FlowJunction(
        name="splitter",
        position=(0, 0),
        dimensions=(1, 2),
        inputs=((0, -1), (1, -1)),
        outputs=((0, 2), (1, 2)),
    )
    assert junction.inputs[0] == (0, -1)

    with pytest.raises(ValueError, match="1 or 2 outputs"):
        FlowJunction(
            name="splitter",
            position=(0, 0),
            dimensions=(1, 2),
            inputs=((0, -1),),
            outputs=((0, 2), (1, 2), (2, 2)),
        )

    with pytest.raises(ValueError, match="dimensions must be positive"):
        FlowJunction(name="splitter", position=(0, 0), dimensions=(0, 2))

    with pytest.raises(ValueError, match="priority_output_index"):
        FlowJunction(
            name="splitter",
            position=(0, 0),
            dimensions=(1, 2),
            inputs=((0, -1),),
            outputs=((0, 2), (1, 2)),
            split_mode="priority",
        )
    with pytest.raises(ValueError, match="only valid with split_mode"):
        FlowJunction(
            name="splitter",
            position=(0, 0),
            dimensions=(1, 2),
            inputs=((0, -1),),
            outputs=((0, 2), (1, 2)),
            priority_output_index=0,
        )


def test_flow_network_splits_capacity_through_junctions() -> None:
    feeder = FlowPath.from_path(
        (0, -5), (0, -1), [(0, -5), (0, -4), (0, -3), (0, -2), (0, -1)], tier="yellow"
    )
    junction = FlowJunction(
        name="splitter",
        position=(0, 0),
        dimensions=(1, 2),
        inputs=((0, -1),),
        outputs=((0, 2), (1, 2)),
    )
    network = FlowNetwork(paths=(feeder,), junctions=(junction,))

    # balanced: each output port gets half of the feeder's 15 items/s
    assert network.junction_output_capacity(junction, 0) == pytest.approx(7.5)
    assert network.junction_output_capacity(junction, 1) == pytest.approx(7.5)

    priority_junction = FlowJunction(
        name="priority-splitter",
        position=(0, 0),
        dimensions=(1, 2),
        inputs=((0, -1),),
        outputs=((0, 2), (1, 2)),
        split_mode="priority",
        priority_output_index=0,
    )
    priority_network = FlowNetwork(paths=(feeder,), junctions=(priority_junction,))

    # priority output takes everything first; the remainder is undetermined
    assert priority_network.junction_output_capacity(
        priority_junction, 0
    ) == pytest.approx(15.0)
    assert priority_network.junction_output_capacity(priority_junction, 1) is None

    unloaded = FlowNetwork(paths=(), junctions=(junction,))
    assert unloaded.junction_output_capacity(junction, 0) is None


def test_pipe_paths_reject_mixed_medium_and_have_no_constant_capacity() -> None:
    with pytest.raises(ValueError, match="cannot mix"):
        FlowPath(
            source=(0, 0),
            target=(0, 3),
            segments=(
                FlowSegment(path=((0, 0), (0, 1), (0, 2)), mode="belt", tier="yellow"),
                FlowSegment(path=((0, 2), (0, 3)), mode="pipe", tier="pipe"),
            ),
        )

    pipe_path = FlowPath(
        source=(0, 0),
        target=(0, 2),
        segments=(
            FlowSegment(path=((0, 0), (0, 1), (0, 2)), mode="pipe", tier="pipe"),
        ),
    )

    assert pipe_path.capacity is None
    assert pipe_path.length == 2
    assert pipe_path.medium_family == "fluid"


def test_closed_flow_loops_are_valid_paths() -> None:
    loop = FlowPath(
        source=(0, 0),
        target=(0, 0),
        segments=(
            FlowSegment(
                path=((0, 0), (1, 0), (1, 1), (0, 1), (0, 0)),
                mode="belt",
                tier="yellow",
            ),
        ),
    )

    assert loop.is_loop is True
    assert loop.length == 4
    assert loop.turns == 4  # the wrap-around corner counts too
    assert loop.travel_time == pytest.approx(4 / 15)
    assert loop.capacity == 15.0

    with pytest.raises(ValueError, match="at least 4 tiles"):
        FlowPath(
            source=(0, 0),
            target=(0, 0),
            segments=(
                FlowSegment(path=((0, 0), (1, 0), (0, 0)), mode="belt", tier="yellow"),
            ),
        )


def test_optimizer_reserves_routed_tiles() -> None:
    optimizer = LayoutOptimizer(width=12, height=6)
    optimizer.add_link((1, 2), (10, 2), "left-to-right", "red")
    optimizer.add_link((10, 4), (1, 4), "right-to-left", "blue")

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


def test_add_building_reserves_footprint_and_rejects_overlap() -> None:
    optimizer = LayoutOptimizer(width=10, height=10)
    optimizer.add_building(position=(2, 2), width=2, height=2, name="lab")

    assert {(2, 2), (2, 3), (3, 2), (3, 3)} <= optimizer.grid.obstacles
    assert optimizer.buildings[0].name == "lab"

    with pytest.raises(LayoutPlanningError, match="overlaps reserved tiles"):
        optimizer.add_building(position=(3, 3), width=2, height=2)


def test_find_free_position_moves_off_occupied_spot() -> None:
    optimizer = LayoutOptimizer(width=10, height=10)
    optimizer.add_building(position=(0, 0), width=2, height=2)

    position = optimizer.find_free_position((0, 0), 2, 2)

    assert position is not None
    assert position != (0, 0)
    candidate_tiles = {
        (position[0] + dx, position[1] + dy) for dx in range(2) for dy in range(2)
    }
    assert optimizer._is_footprint_free(candidate_tiles)


def test_render_marks_paths_and_buildings() -> None:
    optimizer = LayoutOptimizer(width=8, height=4)
    optimizer.add_link((0, 0), (7, 0), "main", "yellow")
    optimizer.add_building(position=(3, 2), width=2, height=2, name="lab")
    network = optimizer.optimize()

    rendered = optimizer.render(network)

    assert "S" in rendered
    assert "T" in rendered
    assert "*" in rendered
    assert "B" in rendered
    assert manhattan((0, 0), (7, 0)) == 7
