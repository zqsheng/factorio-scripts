"""Fixture tests for the Helmod-style production calculator."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from runtime import (
    PlayerPreferences,
    ProductionCalculator,
    ProductionRequest,
    PrototypeData,
)


def fixture_payload() -> dict:
    return {
        "protocol_version": "1",
        "exported_at_tick": 0,
        "machines": {
            "stone-furnace": {
                "categories": ["smelting"],
                "crafting_speed": 1.0,
                "energy_kw": 90.0,
                "module_slots": 0,
            },
            "electric-furnace": {
                "categories": ["smelting"],
                "crafting_speed": 2.0,
                "energy_kw": 180.0,
                "module_slots": 2,
            },
            "assembling-machine-1": {
                "categories": ["crafting"],
                "crafting_speed": 0.5,
                "energy_kw": 75.0,
                "module_slots": 0,
            },
            "assembling-machine-2": {
                "categories": ["crafting"],
                "crafting_speed": 0.75,
                "energy_kw": 150.0,
                "module_slots": 3,
            },
        },
        "recipes": {
            "iron-plate": {
                "category": "smelting",
                "time_seconds": 3.2,
                "ingredients": {"iron-ore": 1.0},
                "products": {"iron-plate": 1.0},
            },
            "iron-gear-wheel": {
                "category": "crafting",
                "time_seconds": 0.5,
                "ingredients": {"iron-plate": 2.0},
                "products": {"iron-gear-wheel": 1.0},
            },
            "plastic-bar-gas": {
                "category": "crafting",
                "time_seconds": 1.0,
                "ingredients": {"coal": 1.0, "petroleum-gas": 3.0},
                "products": {"plastic-bar": 2.0},
            },
            "plastic-bar-coal": {
                "category": "crafting",
                "time_seconds": 2.0,
                "ingredients": {"coal": 2.0},
                "products": {"plastic-bar": 1.0},
            },
            "refining": {
                "category": "crafting",
                "time_seconds": 5.0,
                "ingredients": {"crude-oil": 100.0},
                "products": {"petroleum-gas": 45.0, "heavy-oil": 25.0},
            },
            "loop-a": {
                "category": "crafting",
                "time_seconds": 1.0,
                "ingredients": {"loop-b": 1.0},
                "products": {"loop-a": 1.0},
            },
            "loop-b": {
                "category": "crafting",
                "time_seconds": 1.0,
                "ingredients": {"loop-a": 1.0},
                "products": {"loop-b": 1.0},
            },
            "consumer-c": {
                "category": "crafting",
                "time_seconds": 1.0,
                "ingredients": {"loop-a": 1.0},
                "products": {"c": 1.0},
            },
        },
        "buildings": {
            "lab": {"width": 3, "height": 3, "module_slots": 2},
            "biolab": {"width": 5, "height": 5, "module_slots": 4},
        },
        "belt_tiers": {
            "yellow": {"speed": 1.875, "underground_max_distance": 4},
            "red": {"speed": 3.75, "underground_max_distance": 4},
            "blue": {"speed": 5.625, "underground_max_distance": 4},
        },
    }


@pytest.fixture
def data() -> PrototypeData:
    return PrototypeData.from_payload(fixture_payload())


def flows_by_endpoint(plan):
    return {
        (flow.from_group, flow.to_group): flow.rate_per_second
        for flow in plan.flows
    }


def test_single_recipe_plan_is_exact(data: PrototypeData) -> None:
    request = ProductionRequest(
        outputs={"iron-plate": 30.0},
        available_inputs={"iron-ore": 60.0},
    )

    plan = ProductionCalculator(data).solve(request)

    assert plan.valid is True
    assert len(plan.lines) == 1
    line = plan.lines[0]
    # deterministic default: name-sorted first machine in the recipe category
    assert line.machine == "electric-furnace"
    assert line.exact_machine_count == pytest.approx(48.0)
    assert line.machine_count == 48
    assert line.inputs == {"iron-ore": pytest.approx(30.0)}
    assert plan.raw_inputs == {"iron-ore": pytest.approx(30.0)}
    assert plan.net_outputs == {"iron-plate": pytest.approx(30.0)}
    assert plan.total_energy_kw == pytest.approx(48 * 180)
    assert plan.outputs_status == {"iron-plate": "guaranteed"}
    assert flows_by_endpoint(plan) == {
        ("input:iron-ore", "line:iron-plate"): pytest.approx(30.0),
        ("line:iron-plate", "output:iron-plate"): pytest.approx(30.0),
    }
    assert any("external input supply" in text for text in plan.assumptions)


def test_chain_propagates_demand_through_ingredients(data: PrototypeData) -> None:
    request = ProductionRequest(
        outputs={"iron-gear-wheel": 10.0},
        available_inputs={"iron-ore": 100.0},
    )

    plan = ProductionCalculator(data).solve(request)

    assert plan.valid is True
    by_item = {line.item: line for line in plan.lines}
    assert set(by_item) == {"iron-gear-wheel", "iron-plate"}
    assert by_item["iron-gear-wheel"].exact_machine_count == pytest.approx(10.0)
    assert by_item["iron-plate"].exact_machine_count == pytest.approx(32.0)
    assert plan.raw_inputs == {"iron-ore": pytest.approx(20.0)}
    assert plan.total_energy_kw == pytest.approx(10 * 75 + 32 * 180)
    assert flows_by_endpoint(plan)[
        ("line:iron-plate", "line:iron-gear-wheel")
    ] == pytest.approx(20.0)


def test_external_supply_replaces_upstream_lines(data: PrototypeData) -> None:
    request = ProductionRequest(
        outputs={"iron-gear-wheel": 10.0},
        available_inputs={"iron-plate": 25.0},
    )

    plan = ProductionCalculator(data).solve(request)

    assert plan.valid is True
    assert [line.item for line in plan.lines] == ["iron-gear-wheel"]
    assert plan.raw_inputs == {"iron-plate": pytest.approx(20.0)}


def test_supply_shortfall_is_reported_not_hidden(data: PrototypeData) -> None:
    request = ProductionRequest(
        outputs={"iron-gear-wheel": 10.0},
        available_inputs={"iron-plate": 15.0},
    )

    plan = ProductionCalculator(data).solve(request)

    assert plan.valid is False
    shortfall = [item for item in plan.unresolved if item.reason == "supply_shortfall"]
    assert len(shortfall) == 1
    assert shortfall[0].item == "iron-plate"
    assert "20" in shortfall[0].detail and "15" in shortfall[0].detail


def test_ambiguous_recipes_default_and_explicit(data: PrototypeData) -> None:
    default_plan = ProductionCalculator(data).solve(
        ProductionRequest(
            outputs={"plastic-bar": 4.0},
            available_inputs={"coal": 100.0, "petroleum-gas": 100.0},
        )
    )
    default_line = default_plan.lines[0]
    assert default_line.recipe == "plastic-bar-coal"
    assert default_line.resolution is not None
    assert default_line.resolution.reason == "default"
    assert default_line.resolution.alternatives == ("plastic-bar-gas",)
    assert default_line.exact_machine_count == pytest.approx(16.0)

    explicit_plan = ProductionCalculator(data).solve(
        ProductionRequest(
            outputs={"plastic-bar": 4.0},
            available_inputs={"coal": 100.0, "petroleum-gas": 100.0},
            recipe_choices={"plastic-bar": "plastic-bar-gas"},
        )
    )
    explicit_line = explicit_plan.lines[0]
    assert explicit_line.recipe == "plastic-bar-gas"
    assert explicit_line.resolution.reason == "explicit"
    assert explicit_line.resolution.alternatives == ("plastic-bar-coal",)
    assert explicit_line.exact_machine_count == pytest.approx(4.0)
    assert explicit_line.inputs == {
        "coal": pytest.approx(2.0),
        "petroleum-gas": pytest.approx(6.0),
    }


def test_byproducts_surface_as_surplus(data: PrototypeData) -> None:
    plan = ProductionCalculator(data).solve(
        ProductionRequest(
            outputs={"petroleum-gas": 45.0},
            available_inputs={"crude-oil": 200.0},
        )
    )

    line = plan.lines[0]
    assert line.recipe == "refining"
    assert line.outputs["heavy-oil"] == pytest.approx(25.0)
    assert plan.net_outputs == {
        "petroleum-gas": pytest.approx(45.0),
        "heavy-oil": pytest.approx(25.0),
    }
    assert plan.raw_inputs == {"crude-oil": pytest.approx(100.0)}


def test_cycles_block_dependents_without_invention(data: PrototypeData) -> None:
    plan = ProductionCalculator(data).solve(
        ProductionRequest(outputs={"c": 1.0})
    )

    assert plan.valid is False
    assert plan.lines == ()
    reasons = {item.item: item.reason for item in plan.unresolved}
    assert reasons == {
        "loop-a": "cycle",
        "loop-b": "blocked",
        "c": "blocked",
    }
    assert plan.outputs_status == {"c": "unresolved"}


def test_missing_recipe_is_reported(data: PrototypeData) -> None:
    plan = ProductionCalculator(data).solve(
        ProductionRequest(outputs={"wood": 5.0})
    )

    assert plan.valid is False
    assert plan.unresolved[0].reason == "no_recipe"
    assert plan.unresolved[0].item == "wood"


def test_explicit_machine_choice_and_rejection(data: PrototypeData) -> None:
    plan = ProductionCalculator(data).solve(
        ProductionRequest(
            outputs={"iron-plate": 30.0},
            available_inputs={"iron-ore": 100.0},
            machine_choices={"iron-plate": "electric-furnace"},
            # an explicit per-recipe choice wins over the global preference
            preferences=PlayerPreferences(machine="stone-furnace"),
        )
    )
    assert plan.lines[0].machine == "electric-furnace"
    assert plan.lines[0].exact_machine_count == pytest.approx(48.0)
    assert plan.total_energy_kw == pytest.approx(48 * 180)

    with pytest.raises(ValueError, match="not eligible"):
        ProductionCalculator(data).solve(
            ProductionRequest(
                outputs={"iron-plate": 30.0},
                available_inputs={"iron-ore": 100.0},
                machine_choices={"iron-plate": "assembling-machine-1"},
            )
        )

    with pytest.raises(ValueError, match="does not produce"):
        ProductionCalculator(data).solve(
            ProductionRequest(
                outputs={"iron-plate": 30.0},
                available_inputs={"iron-ore": 100.0},
                recipe_choices={"iron-plate": "iron-gear-wheel"},
            )
        )


def test_player_machine_preference_applies_globally(
    data: PrototypeData,
) -> None:
    plan = ProductionCalculator(data).solve(
        ProductionRequest(
            outputs={"plastic-bar": 4.0},
            available_inputs={"coal": 100.0, "petroleum-gas": 100.0},
            preferences=PlayerPreferences(machine="assembling-machine-2"),
        )
    )

    assert plan.lines[0].machine == "assembling-machine-2"
    # crafts = 4, exact = crafts * time / speed = 4 * 2.0 / 0.75
    assert plan.lines[0].exact_machine_count == pytest.approx(4 * 2.0 / 0.75)


def test_player_machine_preference_ineligible_is_rejected(
    data: PrototypeData,
) -> None:
    with pytest.raises(ValueError, match="cannot craft category"):
        ProductionCalculator(data).solve(
            ProductionRequest(
                outputs={"iron-plate": 5.0},
                available_inputs={"iron-ore": 100.0},
                preferences=PlayerPreferences(machine="assembling-machine-2"),
            )
        )


def test_transport_sizing_quantifies_belt_lanes_and_alternatives(
    data: PrototypeData,
) -> None:
    calculator = ProductionCalculator(data)
    plan = calculator.solve(
        ProductionRequest(
            outputs={"iron-gear-wheel": 10.0},
            available_inputs={"iron-ore": 100.0},
        )
    )
    # sizing is on demand: the plan itself does not carry it
    assert "transport" not in plan.model_dump()

    sizing = {
        (entry.from_group, entry.to_group): entry
        for entry in calculator.size_transport(plan)
    }
    ore = sizing[("input:iron-ore", "line:iron-plate")]
    assert ore.rate_per_second == pytest.approx(20.0)
    assert ore.belt_tier == "yellow"
    assert ore.belt_lanes == 2  # 20 items/s > one yellow belt (15)
    assert ore.belt_utilization == pytest.approx(20 / 15)
    assert ore.belt_alternatives == {"blue": 1, "red": 1, "yellow": 2}
    assert ore.inserter_count is None  # no inserter declared in preferences

    output = sizing[("line:iron-gear-wheel", "output:iron-gear-wheel")]
    assert output.belt_lanes == 1  # 10 items/s fits one yellow belt


def test_transport_sizing_sizes_inserters_per_machine(data: PrototypeData) -> None:
    calculator = ProductionCalculator(data)
    preferences = PlayerPreferences(
        inserter="fast-inserter",
        inserter_throughput_items_per_second=3.0,
    )
    plan = calculator.solve(
        ProductionRequest(
            outputs={"iron-gear-wheel": 10.0},
            available_inputs={"iron-ore": 100.0},
            preferences=preferences,
        )
    )

    sizing = {
        (entry.from_group, entry.to_group): entry
        for entry in calculator.size_transport(plan, preferences)
    }
    gear_feed = sizing[("line:iron-plate", "line:iron-gear-wheel")]
    # 20 items/s spread across 10 machines = 2 each; ceil(2 / 3) = 1 per machine
    assert gear_feed.inserter_name == "fast-inserter"
    assert gear_feed.inserters_per_machine == 1
    assert gear_feed.inserter_count == 10


def test_transport_unknown_belt_tier_is_rejected(data: PrototypeData) -> None:
    calculator = ProductionCalculator(data)
    plan = calculator.solve(
        ProductionRequest(
            outputs={"iron-plate": 5.0},
            available_inputs={"iron-ore": 100.0},
            preferences=PlayerPreferences(belt_tier="pink"),
        )
    )

    with pytest.raises(ValueError, match="not in the exported game data"):
        calculator.size_transport(plan, PlayerPreferences(belt_tier="pink"))


def test_request_validates_rates_and_overlap() -> None:
    with pytest.raises(ValueError, match="must be positive"):
        ProductionRequest(outputs={"iron-plate": 0.0})
    with pytest.raises(ValueError, match="both output and external input"):
        ProductionRequest(
            outputs={"iron-plate": 1.0},
            available_inputs={"iron-plate": 5.0},
        )


def test_prototype_payload_round_trip(tmp_path: Path) -> None:
    data = PrototypeData.from_payload(fixture_payload())
    path = tmp_path / "game-data.json"
    path.write_text(json.dumps(fixture_payload()), encoding="utf-8")

    loaded = PrototypeData.load(path)

    assert loaded == data
    assert data.producing("plastic-bar") == (
        "plastic-bar-coal",
        "plastic-bar-gas",
    )
    assert [machine.name for machine in data.machines_for("smelting")] == [
        "electric-furnace",
        "stone-furnace",
    ]
