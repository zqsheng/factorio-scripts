from __future__ import annotations

import pytest
from runtime.__main__ import main
from runtime.circuit import (
    CircuitBlueprintCompiler,
    CircuitSubagent,
    CircuitUnitKind,
    CircuitUnitRequest,
    WireColor,
    decode_blueprint,
    encode_blueprint,
)


@pytest.mark.parametrize(
    ("kind", "entity_count", "wire_count"),
    [
        (CircuitUnitKind.SR_FLIP_FLOP, 3, 3),
        (CircuitUnitKind.COUNTER, 4, 5),
        (CircuitUnitKind.TIMER, 6, 8),
    ],
)
def test_standard_unit_blueprints_round_trip(
    kind: CircuitUnitKind,
    entity_count: int,
    wire_count: int,
) -> None:
    artifact = CircuitSubagent().design_blueprint(
        CircuitUnitRequest(
            unit_kind=kind,
            name=f"blueprint-{kind.value}",
            duration_ticks=3,
        )
    )

    decoded = decode_blueprint(artifact.blueprint_string)["blueprint"]

    assert artifact.validation.valid
    assert artifact.blueprint_string.startswith("0")
    assert len(decoded["entities"]) == entity_count
    assert len(decoded["wires"]) == wire_count
    assert decoded["label"] == f"blueprint-{kind.value}"


def test_network_coloring_separates_co_read_inputs() -> None:
    design = CircuitSubagent().design(
        CircuitUnitRequest(unit_kind=CircuitUnitKind.TIMER)
    )

    colors = CircuitBlueprintCompiler().assign_network_colors(design)

    assert colors == {
        "control": WireColor.RED,
        "state": WireColor.GREEN,
        "output": WireColor.RED,
    }


def test_sr_blueprint_preserves_dnf_condition_precedence() -> None:
    artifact = CircuitSubagent().design_blueprint(
        CircuitUnitRequest(unit_kind=CircuitUnitKind.SR_FLIP_FLOP)
    )
    entities = artifact.blueprint_json["blueprint"]["entities"]
    decider = next(
        entity for entity in entities if entity["name"] == "decider-combinator"
    )
    conditions = decider["control_behavior"]["decider_conditions"]["conditions"]

    assert [condition.get("compare_type") for condition in conditions] == [
        None,
        "and",
        "or",
        "and",
    ]
    assert [condition["first_signal"]["name"] for condition in conditions] == [
        "signal-S",
        "signal-R",
        "signal-Q",
        "signal-R",
    ]


def test_blueprint_codec_rejects_invalid_data() -> None:
    payload = {
        "blueprint": {
            "item": "blueprint",
            "entities": [],
            "version": 562954249961472,
        }
    }

    assert decode_blueprint(encode_blueprint(payload)) == payload
    with pytest.raises(ValueError, match="version byte 0"):
        decode_blueprint("1invalid")


def test_generate_blueprint_cli_prints_import_string(
    capsys: pytest.CaptureFixture[str],
) -> None:
    exit_code = main(
        [
            "generate-circuit-blueprint",
            "counter",
            "--name",
            "two-step-counter",
            "--step",
            "2",
        ]
    )

    output = capsys.readouterr().out.strip()
    assert exit_code == 0
    assert output.startswith("0")
    assert decode_blueprint(output)["blueprint"]["label"] == "two-step-counter"
