"""Behavioral validators shared by catalog-backed circuit implementations."""

from __future__ import annotations

from collections.abc import Callable

from .models import CircuitUnitDesign, CircuitValidationResult
from .simulator import CircuitSimulator, int32

CircuitBehaviorValidator = Callable[
    [CircuitUnitDesign, CircuitSimulator], CircuitValidationResult
]


def validation_result(checks: dict[str, bool]) -> CircuitValidationResult:
    failures = tuple(name for name, passed in checks.items() if not passed)
    return CircuitValidationResult(
        valid=not failures,
        checks=checks,
        messages=tuple(f"failed: {name}" for name in failures),
    )


def validate_sr_flip_flop(
    design: CircuitUnitDesign,
    simulator: CircuitSimulator,
) -> CircuitValidationResult:
    simulation = simulator.simulate(
        design,
        ticks=7,
        input_events={
            0: {"set": 1, "reset": 0},
            1: {"set": 0},
            4: {"reset": 1},
            5: {"reset": 0},
        },
    )
    q = [tick.outputs["q"] for tick in simulation.ticks]
    return validation_result(
        {
            "set_after_one_tick": q[1] == 1,
            "hold_without_set": q[2:5] == [1, 1, 1],
            "reset_after_one_tick": q[5] == 0,
            "binary_output": set(q) <= {0, 1},
        }
    )


def validate_counter(
    design: CircuitUnitDesign,
    simulator: CircuitSimulator,
) -> CircuitValidationResult:
    step = int(design.parameters["step"])
    simulation = simulator.simulate(
        design,
        ticks=8,
        input_events={
            0: {"pulse": 1, "reset": 0},
            1: {"pulse": 0},
            2: {"pulse": 1},
            3: {"pulse": 0},
            5: {"reset": 1},
            6: {"reset": 0},
        },
    )
    count = [tick.outputs["count"] for tick in simulation.ticks]
    return validation_result(
        {
            "first_pulse": count[1] == int32(step),
            "second_pulse": count[3] == int32(step * 2),
            "hold_between_pulses": count[4] == int32(step * 2),
            "reset_after_one_tick": count[6] == 0,
        }
    )


def validate_repeating_timer(
    design: CircuitUnitDesign,
    simulator: CircuitSimulator,
) -> CircuitValidationResult:
    duration = int(design.parameters["duration_ticks"])
    reset_tick = duration + 2
    simulation = simulator.simulate(
        design,
        ticks=duration + 5,
        input_events={
            0: {"enable": 1, "reset": 0},
            reset_tick: {"reset": 1},
            reset_tick + 1: {"reset": 0},
        },
    )
    elapsed = [tick.outputs["elapsed"] for tick in simulation.ticks]
    done = [tick.outputs["done"] for tick in simulation.ticks]
    checks = {
        "starts_at_zero": elapsed[0] == 0,
        "counts_enabled_ticks": elapsed[duration] == duration,
        "done_after_duration": done[duration + 1] == 1,
        "restarts_period": elapsed[duration + 1] == 1,
        "reset_after_one_tick": elapsed[reset_tick + 1] == 0,
    }
    paused = simulator.simulate(
        design,
        ticks=4,
        input_events={
            0: {"enable": 0, "reset": 0},
            2: {"enable": 1},
        },
    )
    paused_elapsed = [tick.outputs["elapsed"] for tick in paused.ticks]
    checks["disabled_holds"] = paused_elapsed[:3] == [0, 0, 0]
    checks["resume_after_one_tick"] = paused_elapsed[3] == 1
    if duration > 1:
        checks["done_is_one_tick"] = done[duration + 2] == 0
    return validation_result(checks)


def validate_one_shot_timer(
    design: CircuitUnitDesign,
    simulator: CircuitSimulator,
) -> CircuitValidationResult:
    duration = int(design.parameters["duration_ticks"])
    simulation = simulator.simulate(
        design,
        ticks=duration + 7,
        input_events={
            0: {"trigger": 1, "reset": 0},
            1: {"trigger": 0},
        },
    )
    elapsed = [tick.outputs["elapsed"] for tick in simulation.ticks]
    done = [tick.outputs["done"] for tick in simulation.ticks]
    done_ticks = [tick for tick, value in enumerate(done) if value]

    reset = simulator.simulate(
        design,
        ticks=5,
        input_events={
            0: {"trigger": 1, "reset": 0},
            1: {"trigger": 0, "reset": 1},
            2: {"reset": 0},
        },
    )
    reset_elapsed = [tick.outputs["elapsed"] for tick in reset.ticks]
    reset_done = [tick.outputs["done"] for tick in reset.ticks]

    return validation_result(
        {
            "starts_at_zero": elapsed[0] == 0,
            "reaches_duration": elapsed[duration + 1] == duration,
            "single_done_pulse": done_ticks == [duration + 2],
            "disarms_after_done": all(
                value == 0 for value in elapsed[duration + 2 :]
            ),
            "does_not_repeat": all(value == 0 for value in done[duration + 3 :]),
            "reset_clears_elapsed": reset_elapsed[2:] == [0, 0, 0],
            "reset_suppresses_done": set(reset_done) == {0},
        }
    )


def validate_delayed_latch(
    design: CircuitUnitDesign,
    simulator: CircuitSimulator,
) -> CircuitValidationResult:
    duration = int(design.parameters["duration_ticks"])
    set_tick = duration + 3
    reset_tick = duration + 5
    simulation = simulator.simulate(
        design,
        ticks=duration + 8,
        input_events={
            0: {"start": 1, "reset": 0},
            1: {"start": 0},
            reset_tick: {"reset": 1},
            reset_tick + 1: {"reset": 0},
        },
    )
    q = [tick.outputs["q"] for tick in simulation.ticks]
    return validation_result(
        {
            "holds_low_while_waiting": all(value == 0 for value in q[:set_tick]),
            "sets_after_delay": q[set_tick] == 1,
            "holds_after_done": q[set_tick:reset_tick + 1] == [1, 1, 1],
            "reset_after_one_tick": q[reset_tick + 1] == 0,
            "binary_output": set(q) <= {0, 1},
        }
    )
