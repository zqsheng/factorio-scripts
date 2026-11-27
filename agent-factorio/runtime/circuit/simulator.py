"""Deterministic offline simulator for the supported circuit-unit IR subset."""

from __future__ import annotations

from collections.abc import Mapping

from .models import (
    ArithmeticCombinator,
    ArithmeticOperator,
    CircuitSimulation,
    CircuitTick,
    CircuitUnitDesign,
    Comparator,
    Comparison,
    ConstantCombinator,
    DeciderCombinator,
    PortDirection,
)

INT32_MIN = -(2**31)
UINT32_MODULUS = 2**32


def int32(value: int) -> int:
    """Apply Factorio circuit-network signed 32-bit wraparound."""
    return ((value - INT32_MIN) % UINT32_MODULUS) + INT32_MIN


def _add_signal(signals: dict[str, int], signal: str, value: int) -> None:
    result = int32(signals.get(signal, 0) + value)
    if result:
        signals[signal] = result
    else:
        signals.pop(signal, None)


def _merge_networks(
    networks: Mapping[str, Mapping[str, int]], names: tuple[str, ...]
) -> dict[str, int]:
    result: dict[str, int] = {}
    for name in names:
        for signal, value in networks[name].items():
            _add_signal(result, signal, value)
    return result


def _compare(left: int, comparator: Comparator, right: int) -> bool:
    operations = {
        Comparator.EQUAL: left == right,
        Comparator.NOT_EQUAL: left != right,
        Comparator.LESS_THAN: left < right,
        Comparator.LESS_OR_EQUAL: left <= right,
        Comparator.GREATER_THAN: left > right,
        Comparator.GREATER_OR_EQUAL: left >= right,
    }
    return operations[comparator]


def _comparison_passes(comparison: Comparison, signals: Mapping[str, int]) -> bool:
    left = signals.get(comparison.first_signal, 0)
    right = (
        signals.get(comparison.second_signal, 0)
        if comparison.second_signal is not None
        else comparison.constant
    )
    assert right is not None
    return _compare(left, comparison.comparator, right)


def _arithmetic(left: int, operator: ArithmeticOperator, right: int) -> int:
    if operator is ArithmeticOperator.ADD:
        result = left + right
    elif operator is ArithmeticOperator.SUBTRACT:
        result = left - right
    elif operator is ArithmeticOperator.MULTIPLY:
        result = left * right
    elif operator is ArithmeticOperator.DIVIDE:
        result = 0 if right == 0 else int(left / right)
    elif operator is ArithmeticOperator.MODULO:
        result = 0 if right == 0 else left - int(left / right) * right
    elif operator is ArithmeticOperator.BITWISE_AND:
        result = left & right
    elif operator is ArithmeticOperator.BITWISE_OR:
        result = left | right
    elif operator is ArithmeticOperator.BITWISE_XOR:
        result = left ^ right
    elif operator is ArithmeticOperator.LEFT_SHIFT:
        result = left << (right & 31)
    elif operator is ArithmeticOperator.RIGHT_SHIFT:
        result = left >> (right & 31)
    else:  # pragma: no cover - exhaustive enum guard
        raise ValueError(f"unsupported arithmetic operator: {operator}")
    return int32(result)


class CircuitSimulator:
    """Evaluate external port events and delayed combinator outputs per game tick."""

    def simulate(
        self,
        design: CircuitUnitDesign,
        *,
        ticks: int,
        input_events: Mapping[int, Mapping[str, int]] | None = None,
    ) -> CircuitSimulation:
        if ticks < 1:
            raise ValueError("ticks must be positive")

        events = input_events or {}
        input_ports = {
            port.name: port
            for port in design.ports
            if port.direction is PortDirection.INPUT
        }
        output_ports = tuple(
            port for port in design.ports if port.direction is PortDirection.OUTPUT
        )
        unknown_ticks = [tick for tick in events if tick < 0 or tick >= ticks]
        if unknown_ticks:
            raise ValueError(f"input event ticks outside simulation: {unknown_ticks}")
        unknown_ports = {
            name for values in events.values() for name in values if name not in input_ports
        }
        if unknown_ports:
            raise ValueError(f"unknown input ports: {sorted(unknown_ports)}")

        levels = {name: 0 for name in input_ports}
        delayed_outputs: dict[str, dict[str, int]] = {
            node.id: {} for node in design.combinators
        }
        trace: list[CircuitTick] = []

        for tick in range(ticks):
            levels.update(events.get(tick, {}))
            networks: dict[str, dict[str, int]] = {
                name: {} for name in design.networks
            }

            for port_name, value in levels.items():
                port = input_ports[port_name]
                _add_signal(networks[port.network], port.signal, int32(value))

            for node in design.combinators:
                if isinstance(node, ConstantCombinator):
                    for constant in node.signals:
                        _add_signal(
                            networks[node.output_network],
                            constant.signal,
                            int32(constant.value),
                        )
                else:
                    for signal, value in delayed_outputs[node.id].items():
                        _add_signal(networks[node.output_network], signal, value)

            outputs = {
                port.name: networks[port.network].get(port.signal, 0)
                for port in output_ports
            }
            trace.append(
                CircuitTick(
                    tick=tick,
                    inputs=dict(levels),
                    outputs=outputs,
                    networks={
                        name: dict(signals) for name, signals in networks.items()
                    },
                )
            )

            next_outputs: dict[str, dict[str, int]] = {}
            for node in design.combinators:
                if isinstance(node, ConstantCombinator):
                    next_outputs[node.id] = {}
                    continue
                signals = _merge_networks(networks, node.input_networks)
                if isinstance(node, ArithmeticCombinator):
                    left = signals.get(node.left_signal, 0)
                    right = (
                        signals.get(node.right_signal, 0)
                        if node.right_signal is not None
                        else node.right_constant
                    )
                    assert right is not None
                    value = _arithmetic(left, node.operator, right)
                    next_outputs[node.id] = (
                        {node.output_signal: value} if value else {}
                    )
                    continue

                assert isinstance(node, DeciderCombinator)
                passes = any(
                    all(
                        _comparison_passes(comparison, signals)
                        for comparison in clause.comparisons
                    )
                    for clause in node.condition.clauses
                )
                result: dict[str, int] = {}
                if passes:
                    for output in node.outputs:
                        value = (
                            signals.get(output.signal, 0)
                            if output.copy_count_from_input
                            else output.constant
                        )
                        _add_signal(result, output.signal, value)
                next_outputs[node.id] = result
            delayed_outputs = next_outputs

        return CircuitSimulation(unit_id=design.id, ticks=tuple(trace))
