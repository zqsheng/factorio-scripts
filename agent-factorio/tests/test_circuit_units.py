from __future__ import annotations

import pytest
from pydantic import ValidationError

from runtime.circuit import (
    CircuitSimulator,
    CircuitSubagent,
    CircuitUnitKind,
    CircuitUnitRequest,
    int32,
    make_counter,
    make_sr_flip_flop,
    make_timer,
)
from runtime.circuit.models import Comparator, Comparison


def test_sr_flip_flop_sets_holds_and_resets() -> None:
    design = make_sr_flip_flop()
    simulation = CircuitSimulator().simulate(
        design,
        ticks=7,
        input_events={
            0: {"set": 1},
            1: {"set": 0},
            4: {"reset": 1},
            5: {"reset": 0},
        },
    )

    assert [tick.outputs["q"] for tick in simulation.ticks] == [0, 1, 1, 1, 1, 0, 0]


def test_counter_accumulates_pulses_and_resets() -> None:
    design = make_counter(step=2)
    simulation = CircuitSimulator().simulate(
        design,
        ticks=8,
        input_events={
            0: {"pulse": 1},
            1: {"pulse": 0},
            2: {"pulse": 1},
            3: {"pulse": 0},
            5: {"reset": 1},
            6: {"reset": 0},
        },
    )

    assert [tick.outputs["count"] for tick in simulation.ticks] == [
        0,
        2,
        2,
        4,
        4,
        4,
        0,
        0,
    ]


def test_timer_counts_emits_done_and_repeats() -> None:
    design = make_timer(duration_ticks=3)
    simulation = CircuitSimulator().simulate(
        design,
        ticks=6,
        input_events={0: {"enable": 1}},
    )

    assert [tick.outputs["elapsed"] for tick in simulation.ticks] == [0, 1, 2, 3, 1, 2]
    assert [tick.outputs["done"] for tick in simulation.ticks] == [0, 0, 0, 0, 1, 0]


def test_timer_holds_while_disabled_and_resumes() -> None:
    design = make_timer(duration_ticks=5)
    simulation = CircuitSimulator().simulate(
        design,
        ticks=7,
        input_events={
            0: {"enable": 1},
            2: {"enable": 0},
            4: {"enable": 1},
        },
    )

    assert [tick.outputs["elapsed"] for tick in simulation.ticks] == [
        0,
        1,
        2,
        2,
        2,
        3,
        4,
    ]


@pytest.mark.parametrize("kind", list(CircuitUnitKind))
def test_subagent_designs_and_validates_standard_units(kind: CircuitUnitKind) -> None:
    request = CircuitUnitRequest(
        unit_kind=kind,
        name=f"test-{kind.value}",
        duration_ticks=3,
    )

    result = CircuitSubagent().design_and_validate(request)

    assert result.design.unit_kind is kind
    assert result.validation.valid
    assert all(result.validation.checks.values())


def test_request_uses_unit_specific_default_state_signals() -> None:
    subagent = CircuitSubagent()

    flip_flop = subagent.design(
        CircuitUnitRequest(unit_kind=CircuitUnitKind.SR_FLIP_FLOP)
    )
    counter = subagent.design(CircuitUnitRequest(unit_kind=CircuitUnitKind.COUNTER))
    timer = subagent.design(CircuitUnitRequest(unit_kind=CircuitUnitKind.TIMER))

    assert flip_flop.parameters["state_signal"] == "signal-Q"
    assert counter.parameters["count_signal"] == "signal-C"
    assert timer.parameters["elapsed_signal"] == "signal-T"


def test_int32_uses_signed_wraparound() -> None:
    assert int32(2**31) == -(2**31)
    assert int32(-(2**31) - 1) == 2**31 - 1


def test_simulator_rejects_unknown_input_port() -> None:
    with pytest.raises(ValueError, match="unknown input ports"):
        CircuitSimulator().simulate(
            make_counter(),
            ticks=2,
            input_events={0: {"missing": 1}},
        )


def test_comparison_requires_exactly_one_right_operand() -> None:
    with pytest.raises(ValidationError, match="exactly one right operand"):
        Comparison(first_signal="signal-A", comparator=Comparator.EQUAL)
