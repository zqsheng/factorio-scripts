"""Tests for the feasible-mode layout planner."""

from __future__ import annotations

import pytest

from runtime import (
    Building,
    LayoutPlanner,
    LayoutRules,
    LayoutSolution,
    LayoutVerifier,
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


def test_planner_generates_placement_and_routes(data: PrototypeData, gear_plan) -> None:
    proposal = LayoutPlanner(data, LayoutRules(mirror=True)).generate(gear_plan)

    assert len(proposal.candidates) == 2
    normal, mirrored = proposal.candidates

    assert normal.name == "normal"
    assert mirrored.name == "mirrored"
    # iron-plate 32 furnaces + 10 assemblers; footprints default to 1x1
    assert len(normal.buildings) == 32 + 10
    assert len(normal.routed_flows) == 3
    assert normal.unrouted == ()
    assert normal.assumptions
    assert any("1x1" in text for text in normal.assumptions)


def test_planner_reports_capacity_violations_on_slow_belt(
    data: PrototypeData, gear_plan
) -> None:
    proposal = LayoutPlanner(
        data,
        LayoutRules(preferences=PlayerPreferences(belt_tier="yellow")),
    ).generate(gear_plan)

    normal = proposal.candidates[0]
    # gears consume 2 plates each, so both the ore edge and the plate->gear
    # edge carry 20 items/s — more than one yellow belt (15)
    assert len(normal.capacity_violations) == 2
    assert all("20.0/s" in message for message in normal.capacity_violations)
    assert any("iron-ore" in message for message in normal.capacity_violations)

    fast = LayoutPlanner(
        data,
        LayoutRules(preferences=PlayerPreferences(belt_tier="red")),
    ).generate(gear_plan)
    assert fast.candidates[0].capacity_violations == ()


def test_planner_mirror_reflects_coordinates(data: PrototypeData, gear_plan) -> None:
    proposal = LayoutPlanner(data, LayoutRules(mirror=True)).generate(gear_plan)
    normal, mirrored = proposal.candidates

    assert normal.width == mirrored.width
    first_normal = normal.buildings[0]
    first_mirrored = mirrored.buildings[0]
    assert first_normal.position[0] + first_mirrored.position[0] == normal.width - 1


def test_planner_vertical_orientation_transposes(
    data: PrototypeData, gear_plan
) -> None:
    horizontal = LayoutPlanner(data, LayoutRules(orientation="horizontal")).generate(
        gear_plan
    )
    vertical = LayoutPlanner(data, LayoutRules(orientation="vertical")).generate(
        gear_plan
    )

    assert vertical.candidates[0].width == horizontal.candidates[0].height
    assert vertical.candidates[0].height == horizontal.candidates[0].width


def test_planner_solution_is_renderable_and_measurable(
    data: PrototypeData, gear_plan
) -> None:
    solution = (
        LayoutPlanner(
            data,
            LayoutRules(preferences=PlayerPreferences(belt_tier="red")),
        )
        .generate(gear_plan)
        .candidates[0]
    )

    rendered = solution.render()
    assert "B" in rendered and "S" in rendered

    network = solution.network
    assert network.total_length > 0
    assert network.bottleneck_capacity == 30.0
    # min-cost objective Σ r(e) · len(e): rate-weighted across all edges
    expected_cost = sum(
        flow.rate_per_second * (len(flow.path) - 1)
        for flow in solution.routed_flows
    )
    assert solution.transport_cost == pytest.approx(expected_cost)
    assert solution.transport_cost > 0


def test_planner_mirror_preserves_transport_cost(
    data: PrototypeData, gear_plan
) -> None:
    proposal = LayoutPlanner(data, LayoutRules(mirror=True)).generate(gear_plan)
    normal, mirrored = proposal.candidates

    # mirroring keeps every edge's routed length identical
    assert mirrored.transport_cost == pytest.approx(normal.transport_cost)


def test_verifier_passes_a_green_layout(data: PrototypeData, gear_plan) -> None:
    solution = (
        LayoutPlanner(
            data,
            LayoutRules(preferences=PlayerPreferences(belt_tier="red")),
        )
        .generate(gear_plan)
        .candidates[0]
    )

    assert solution.verification is not None
    assert solution.verification.valid is True
    assert solution.verification.level == "analytic"
    assert solution.verification.checks["no_building_overlap"] is True
    assert solution.verification.checks["edge_capacity"] is True
    assert solution.verification.checks["outputs_reachable"] is True


def test_verifier_flags_overlaps_and_missing_routes(
    data: PrototypeData, gear_plan
) -> None:
    broken = LayoutSolution(
        name="broken",
        width=4,
        height=4,
        buildings=(
            Building(name="a", position=(0, 0), dimensions=(2, 2)),
            Building(name="b", position=(1, 1), dimensions=(2, 2)),
        ),
    )

    result = LayoutVerifier(data).verify(broken, gear_plan)

    assert result.valid is False
    assert result.checks["no_building_overlap"] is False
    assert result.checks["flows_fully_routed"] is False
    assert result.messages


def test_planner_rejects_invalid_plans(data: PrototypeData) -> None:
    plan = ProductionCalculator(data).solve(ProductionRequest(outputs={"loop-a": 1.0}))

    with pytest.raises(ValueError, match="invalid production plan"):
        LayoutPlanner(data).generate(plan)


def test_planner_enforces_machine_preference(data: PrototypeData) -> None:
    # the compliant plan carries the preference from quantification time, so
    # machine counts were recomputed for the preferred crafting speed
    compliant_plan = ProductionCalculator(data).solve(
        ProductionRequest(
            outputs={"iron-plate": 5.0},
            available_inputs={"iron-ore": 100.0},
            preferences=PlayerPreferences(machine="electric-furnace"),
        )
    )
    solution = (
        LayoutPlanner(
            data,
            LayoutRules(preferences=PlayerPreferences(machine="electric-furnace")),
        )
        .generate(compliant_plan)
        .candidates[0]
    )
    assert solution.buildings[0].name == "electric-furnace"

    mismatched_plan = ProductionCalculator(data).solve(
        ProductionRequest(
            outputs={"iron-gear-wheel": 10.0},
            available_inputs={"iron-ore": 100.0},
        )
    )
    with pytest.raises(ValueError, match="prefers machine"):
        LayoutPlanner(
            data,
            LayoutRules(preferences=PlayerPreferences(machine="assembling-machine-1")),
        ).generate(mismatched_plan)

    with pytest.raises(ValueError, match="not in the exported game data"):
        LayoutPlanner(
            data,
            LayoutRules(preferences=PlayerPreferences(machine="assembling-machine-9")),
        ).generate(mismatched_plan)


def test_planner_records_inserter_preference(data: PrototypeData, gear_plan) -> None:
    proposal = LayoutPlanner(
        data,
        LayoutRules(preferences=PlayerPreferences(inserter="fast-inserter")),
    ).generate(gear_plan)

    assert any("fast-inserter" in text for text in proposal.candidates[0].assumptions)


def test_cp_sat_rejects_group_larger_than_canvas() -> None:
    from runtime.layout.cpsat import solve_group_anchors

    with pytest.raises(ValueError, match="does not fit"):
        solve_group_anchors(
            [("oversized", 10, 2)], [], input_edges=[], output_edges=[],
            width=10, height=10,
        )


def test_project_game_data_loads() -> None:
    from runtime.single_player_bridge import default_game_data_path

    exported = PrototypeData.load(default_game_data_path())
    assert "assembling-machine-1" in exported.machines
    assert "iron-plate" in exported.recipes
