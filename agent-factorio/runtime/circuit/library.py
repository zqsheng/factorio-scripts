"""Reusable combinator templates for common Factorio circuit units."""

from __future__ import annotations

from .models import (
    ArithmeticCombinator,
    ArithmeticOperator,
    CircuitPort,
    CircuitUnitDesign,
    CircuitUnitKind,
    Comparator,
    Comparison,
    ConditionClause,
    ConditionExpression,
    DeciderCombinator,
    DeciderOutput,
    PortDirection,
)


def compare_signal(signal: str, comparator: Comparator, constant: int) -> Comparison:
    return Comparison(
        first_signal=signal,
        comparator=comparator,
        constant=constant,
    )


def all_of(*comparisons: Comparison) -> ConditionClause:
    return ConditionClause(comparisons=comparisons)


def any_clause(*clauses: ConditionClause) -> ConditionExpression:
    return ConditionExpression(clauses=clauses)


def make_sr_flip_flop(
    *,
    name: str = "sr-flip-flop",
    state_signal: str = "signal-Q",
    set_signal: str = "signal-S",
    reset_signal: str = "signal-R",
) -> CircuitUnitDesign:
    """Reset-priority SR memory cell implemented by one feedback decider."""
    return CircuitUnitDesign(
        id=name,
        unit_kind=CircuitUnitKind.SR_FLIP_FLOP,
        name=name,
        description="Reset-priority SR flip-flop with a one-tick state delay.",
        networks=("control", "state"),
        ports=(
            CircuitPort(
                name="set",
                direction=PortDirection.INPUT,
                network="control",
                signal=set_signal,
            ),
            CircuitPort(
                name="reset",
                direction=PortDirection.INPUT,
                network="control",
                signal=reset_signal,
            ),
            CircuitPort(
                name="q",
                direction=PortDirection.OUTPUT,
                network="state",
                signal=state_signal,
            ),
        ),
        combinators=(
            DeciderCombinator(
                id="memory",
                input_networks=("control", "state"),
                output_network="state",
                condition=any_clause(
                    all_of(
                        compare_signal(set_signal, Comparator.GREATER_THAN, 0),
                        compare_signal(reset_signal, Comparator.EQUAL, 0),
                    ),
                    all_of(
                        compare_signal(state_signal, Comparator.GREATER_THAN, 0),
                        compare_signal(reset_signal, Comparator.EQUAL, 0),
                    ),
                ),
                outputs=(
                    DeciderOutput(
                        signal=state_signal,
                        copy_count_from_input=False,
                        constant=1,
                    ),
                ),
            ),
        ),
        latency_ticks=1,
        parameters={
            "state_signal": state_signal,
            "set_signal": set_signal,
            "reset_signal": reset_signal,
        },
        assumptions=(
            "set and reset are level signals; reset has priority when both are active",
        ),
        invariants=(
            "reset > 0 forces q to zero after one tick",
            "a set pulse stores q=1 until reset",
            "q is always either zero or one",
        ),
    )


def make_counter(
    *,
    name: str = "counter",
    count_signal: str = "signal-C",
    pulse_signal: str = "signal-P",
    reset_signal: str = "signal-R",
    step: int = 1,
) -> CircuitUnitDesign:
    """Pulse accumulator with a resettable feedback memory cell."""
    return CircuitUnitDesign(
        id=name,
        unit_kind=CircuitUnitKind.COUNTER,
        name=name,
        description="Accumulate pulse values into a signed 32-bit count.",
        networks=("control", "state"),
        ports=(
            CircuitPort(
                name="pulse",
                direction=PortDirection.INPUT,
                network="control",
                signal=pulse_signal,
            ),
            CircuitPort(
                name="reset",
                direction=PortDirection.INPUT,
                network="control",
                signal=reset_signal,
            ),
            CircuitPort(
                name="count",
                direction=PortDirection.OUTPUT,
                network="state",
                signal=count_signal,
            ),
        ),
        combinators=(
            ArithmeticCombinator(
                id="pulse-to-count",
                input_networks=("control",),
                output_network="state",
                left_signal=pulse_signal,
                operator=ArithmeticOperator.MULTIPLY,
                right_constant=step,
                output_signal=count_signal,
            ),
            DeciderCombinator(
                id="memory",
                input_networks=("control", "state"),
                output_network="state",
                condition=any_clause(
                    all_of(compare_signal(reset_signal, Comparator.EQUAL, 0))
                ),
                outputs=(DeciderOutput(signal=count_signal),),
            ),
        ),
        latency_ticks=1,
        parameters={
            "count_signal": count_signal,
            "pulse_signal": pulse_signal,
            "reset_signal": reset_signal,
            "step": step,
        },
        assumptions=(
            "pulse is zero except on ticks that should be counted",
            "do not assert pulse on the same tick as a one-tick reset",
        ),
        invariants=(
            "each pulse changes count by pulse*step after one tick",
            "reset clears count after one tick",
            "count uses Factorio signed 32-bit wraparound",
        ),
    )


def make_timer(
    *,
    name: str = "timer",
    elapsed_signal: str = "signal-T",
    enable_signal: str = "signal-E",
    reset_signal: str = "signal-R",
    done_signal: str = "signal-D",
    duration_ticks: int = 60,
) -> CircuitUnitDesign:
    """Pausable repeating timer that emits a one-tick done pulse."""
    if duration_ticks < 1:
        raise ValueError("duration_ticks must be positive")
    return CircuitUnitDesign(
        id=name,
        unit_kind=CircuitUnitKind.TIMER,
        name=name,
        description=(
            "Count enabled ticks, emit a done pulse, then begin the next period."
        ),
        networks=("control", "state", "output"),
        ports=(
            CircuitPort(
                name="enable",
                direction=PortDirection.INPUT,
                network="control",
                signal=enable_signal,
            ),
            CircuitPort(
                name="reset",
                direction=PortDirection.INPUT,
                network="control",
                signal=reset_signal,
            ),
            CircuitPort(
                name="elapsed",
                direction=PortDirection.OUTPUT,
                network="state",
                signal=elapsed_signal,
            ),
            CircuitPort(
                name="done",
                direction=PortDirection.OUTPUT,
                network="output",
                signal=done_signal,
            ),
        ),
        combinators=(
            DeciderCombinator(
                id="enabled-tick",
                input_networks=("control",),
                output_network="state",
                condition=any_clause(
                    all_of(
                        compare_signal(enable_signal, Comparator.GREATER_THAN, 0),
                        compare_signal(reset_signal, Comparator.EQUAL, 0),
                    )
                ),
                outputs=(
                    DeciderOutput(
                        signal=elapsed_signal,
                        copy_count_from_input=False,
                        constant=1,
                    ),
                ),
            ),
            DeciderCombinator(
                id="memory",
                input_networks=("control", "state"),
                output_network="state",
                condition=any_clause(
                    all_of(
                        compare_signal(reset_signal, Comparator.EQUAL, 0),
                        compare_signal(
                            elapsed_signal,
                            Comparator.LESS_THAN,
                            duration_ticks,
                        ),
                    )
                ),
                outputs=(DeciderOutput(signal=elapsed_signal),),
            ),
            DeciderCombinator(
                id="done-pulse",
                input_networks=("control", "state"),
                output_network="output",
                condition=any_clause(
                    all_of(
                        compare_signal(reset_signal, Comparator.EQUAL, 0),
                        compare_signal(
                            elapsed_signal,
                            Comparator.GREATER_OR_EQUAL,
                            duration_ticks,
                        ),
                    )
                ),
                outputs=(
                    DeciderOutput(
                        signal=done_signal,
                        copy_count_from_input=False,
                        constant=1,
                    ),
                ),
            ),
        ),
        latency_ticks=1,
        parameters={
            "elapsed_signal": elapsed_signal,
            "enable_signal": enable_signal,
            "reset_signal": reset_signal,
            "done_signal": done_signal,
            "duration_ticks": duration_ticks,
        },
        assumptions=(
            "enable and reset are level signals",
            "done is observed one tick after elapsed reaches duration",
        ),
        invariants=(
            "elapsed advances once per enabled tick after pipeline warmup",
            "elapsed holds while enable is zero",
            "done is a one-tick pulse for each completed period",
            "reset clears elapsed and suppresses new increments",
        ),
    )


def make_one_shot_timer(
    *,
    name: str = "one-shot-timer",
    elapsed_signal: str = "signal-T",
    trigger_signal: str = "signal-S",
    reset_signal: str = "signal-R",
    done_signal: str = "signal-D",
    active_signal: str = "signal-A",
    duration_ticks: int = 60,
) -> CircuitUnitDesign:
    """Triggered one-shot timer that emits one done pulse and then disarms."""
    if duration_ticks < 1:
        raise ValueError("duration_ticks must be positive")
    return CircuitUnitDesign(
        id=name,
        unit_kind=CircuitUnitKind.TIMER,
        name=name,
        description=(
            "Start on a trigger pulse, wait for the configured duration, emit one "
            "done pulse, and remain idle until the next trigger."
        ),
        networks=("control", "state", "output"),
        ports=(
            CircuitPort(
                name="trigger",
                direction=PortDirection.INPUT,
                network="control",
                signal=trigger_signal,
            ),
            CircuitPort(
                name="reset",
                direction=PortDirection.INPUT,
                network="control",
                signal=reset_signal,
            ),
            CircuitPort(
                name="elapsed",
                direction=PortDirection.OUTPUT,
                network="state",
                signal=elapsed_signal,
            ),
            CircuitPort(
                name="done",
                direction=PortDirection.OUTPUT,
                network="output",
                signal=done_signal,
            ),
        ),
        combinators=(
            DeciderCombinator(
                id="active-memory",
                input_networks=("control", "state"),
                output_network="state",
                condition=any_clause(
                    all_of(
                        compare_signal(trigger_signal, Comparator.GREATER_THAN, 0),
                        compare_signal(reset_signal, Comparator.EQUAL, 0),
                    ),
                    all_of(
                        compare_signal(active_signal, Comparator.GREATER_THAN, 0),
                        compare_signal(reset_signal, Comparator.EQUAL, 0),
                        compare_signal(
                            elapsed_signal,
                            Comparator.LESS_THAN,
                            duration_ticks,
                        ),
                    ),
                ),
                outputs=(
                    DeciderOutput(
                        signal=active_signal,
                        copy_count_from_input=False,
                        constant=1,
                    ),
                ),
            ),
            DeciderCombinator(
                id="enabled-tick",
                input_networks=("control", "state"),
                output_network="state",
                condition=any_clause(
                    all_of(
                        compare_signal(active_signal, Comparator.GREATER_THAN, 0),
                        compare_signal(reset_signal, Comparator.EQUAL, 0),
                        compare_signal(
                            elapsed_signal,
                            Comparator.LESS_THAN,
                            duration_ticks,
                        ),
                    )
                ),
                outputs=(
                    DeciderOutput(
                        signal=elapsed_signal,
                        copy_count_from_input=False,
                        constant=1,
                    ),
                ),
            ),
            DeciderCombinator(
                id="elapsed-memory",
                input_networks=("control", "state"),
                output_network="state",
                condition=any_clause(
                    all_of(
                        compare_signal(active_signal, Comparator.GREATER_THAN, 0),
                        compare_signal(reset_signal, Comparator.EQUAL, 0),
                        compare_signal(
                            elapsed_signal,
                            Comparator.LESS_THAN,
                            duration_ticks,
                        ),
                    )
                ),
                outputs=(DeciderOutput(signal=elapsed_signal),),
            ),
            DeciderCombinator(
                id="done-pulse",
                input_networks=("control", "state"),
                output_network="output",
                condition=any_clause(
                    all_of(
                        compare_signal(active_signal, Comparator.GREATER_THAN, 0),
                        compare_signal(reset_signal, Comparator.EQUAL, 0),
                        compare_signal(
                            elapsed_signal,
                            Comparator.GREATER_OR_EQUAL,
                            duration_ticks,
                        ),
                    )
                ),
                outputs=(
                    DeciderOutput(
                        signal=done_signal,
                        copy_count_from_input=False,
                        constant=1,
                    ),
                ),
            ),
        ),
        latency_ticks=1,
        parameters={
            "elapsed_signal": elapsed_signal,
            "trigger_signal": trigger_signal,
            "reset_signal": reset_signal,
            "done_signal": done_signal,
            "active_signal": active_signal,
            "duration_ticks": duration_ticks,
        },
        assumptions=(
            "trigger is a pulse; triggers while active do not restart the timer",
            "reset is a level signal and has priority",
        ),
        invariants=(
            "one trigger produces at most one done pulse",
            "elapsed advances once per active tick after pipeline warmup",
            "the timer disarms after done and does not repeat",
            "reset clears active and elapsed state",
        ),
    )
