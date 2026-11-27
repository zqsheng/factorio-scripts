"""Compile circuit-unit IR into Factorio 2.1 blueprint JSON and strings."""

from __future__ import annotations

import base64
import json
import math
import zlib
from collections import deque
from collections.abc import Mapping
from enum import StrEnum
from itertools import combinations
from typing import Any

from pydantic import Field

from ..models import FrozenModel
from .models import (
    ArithmeticCombinator,
    CircuitResolutionLock,
    CircuitUnitDesign,
    CircuitUnitRef,
    ConstantCombinator,
    DeciderCombinator,
)


def factorio_version(
    major: int = 2, minor: int = 1, patch: int = 24, build: int = 0
) -> int:
    return (major << 48) | (minor << 32) | (patch << 16) | build


FACTORIO_BLUEPRINT_VERSION = factorio_version()
MAX_CIRCUIT_WIRE_DISTANCE = 9.0
EAST = 4


class WireColor(StrEnum):
    RED = "red"
    GREEN = "green"


class BlueprintCompileError(ValueError):
    """Raised when a logical circuit cannot be represented by this compiler."""


class BlueprintValidationResult(FrozenModel):
    valid: bool
    checks: dict[str, bool]
    messages: tuple[str, ...] = ()


class CircuitBlueprintArtifact(FrozenModel):
    design_id: str
    unit_ref: CircuitUnitRef | None = None
    implementation_id: str | None = None
    resolution_lock: CircuitResolutionLock | None = None
    source_map: dict[str, str] = Field(default_factory=dict)
    blueprint_json: dict[str, Any]
    blueprint_string: str = Field(min_length=2)
    network_colors: dict[str, WireColor]
    entity_numbers: dict[str, int]
    validation: BlueprintValidationResult


def encode_blueprint(blueprint_json: Mapping[str, Any]) -> str:
    serialized = json.dumps(
        blueprint_json,
        ensure_ascii=False,
        separators=(",", ":"),
        sort_keys=True,
    ).encode("utf-8")
    return "0" + base64.b64encode(zlib.compress(serialized, level=9)).decode("ascii")


def decode_blueprint(blueprint_string: str) -> dict[str, Any]:
    if not blueprint_string.startswith("0"):
        raise ValueError("blueprint string must start with version byte 0")
    try:
        compressed = base64.b64decode(blueprint_string[1:], validate=True)
        payload = zlib.decompress(compressed)
        decoded = json.loads(payload.decode("utf-8"))
    except (ValueError, UnicodeError, zlib.error, json.JSONDecodeError) as exc:
        raise ValueError("invalid Factorio blueprint string") from exc
    if not isinstance(decoded, dict) or "blueprint" not in decoded:
        raise ValueError("decoded data is not a blueprint object")
    return decoded


def _signal_id(signal: str) -> dict[str, str]:
    signal_type = "virtual" if signal.startswith("signal-") else "item"
    return {"type": signal_type, "name": signal}


def _input_connector(color: WireColor) -> int:
    return 1 if color is WireColor.RED else 2


def _output_connector(color: WireColor) -> int:
    return 3 if color is WireColor.RED else 4


def _circuit_connector(color: WireColor) -> int:
    return 1 if color is WireColor.RED else 2


class CircuitBlueprintCompiler:
    """Physicalize standard circuit IR using one colored anchor per network."""

    def assign_network_colors(
        self, design: CircuitUnitDesign
    ) -> dict[str, WireColor]:
        adjacency = {network: set() for network in design.networks}
        for node in design.combinators:
            if not isinstance(node, (ArithmeticCombinator, DeciderCombinator)):
                continue
            input_networks = tuple(dict.fromkeys(node.input_networks))
            if len(input_networks) > 2:
                raise BlueprintCompileError(
                    f"{node.id} reads more than two logical networks"
                )
            for left, right in combinations(input_networks, 2):
                adjacency[left].add(right)
                adjacency[right].add(left)

        colors: dict[str, WireColor] = {}
        opposite = {
            WireColor.RED: WireColor.GREEN,
            WireColor.GREEN: WireColor.RED,
        }
        for network in design.networks:
            if network in colors:
                continue
            colors[network] = WireColor.RED
            queue = deque([network])
            while queue:
                current = queue.popleft()
                expected = opposite[colors[current]]
                for neighbor in adjacency[current]:
                    if neighbor not in colors:
                        colors[neighbor] = expected
                        queue.append(neighbor)
                    elif colors[neighbor] is not expected:
                        raise BlueprintCompileError(
                            "logical input networks cannot be colored with red/green wires"
                        )
        return colors

    def compile(self, design: CircuitUnitDesign) -> CircuitBlueprintArtifact:
        network_colors = self.assign_network_colors(design)
        entities: list[dict[str, Any]] = []
        entity_numbers: dict[str, int] = {}
        positions: dict[int, tuple[float, float]] = {}

        for index, network in enumerate(design.networks):
            entity_number = len(entities) + 1
            position = (0.5, index * 2 + 0.5)
            entity_numbers[f"network:{network}"] = entity_number
            positions[entity_number] = position
            entities.append(
                {
                    "entity_number": entity_number,
                    "name": "constant-combinator",
                    "position": {"x": position[0], "y": position[1]},
                    "player_description": self._network_description(
                        design, network, network_colors[network]
                    ),
                }
            )

        for index, node in enumerate(design.combinators):
            entity_number = len(entities) + 1
            position = (4.0, index * 2 + 0.5)
            entity_numbers[f"node:{node.id}"] = entity_number
            positions[entity_number] = position
            entity = {
                "entity_number": entity_number,
                "position": {"x": position[0], "y": position[1]},
                "direction": EAST,
                "player_description": f"Agent Factorio node: {node.id}",
            }
            if isinstance(node, ArithmeticCombinator):
                entity["name"] = "arithmetic-combinator"
                entity["control_behavior"] = self._arithmetic_behavior(node)
            elif isinstance(node, DeciderCombinator):
                entity["name"] = "decider-combinator"
                entity["control_behavior"] = self._decider_behavior(node)
            else:
                assert isinstance(node, ConstantCombinator)
                entity["name"] = "constant-combinator"
                entity.pop("direction")
                entity["control_behavior"] = self._constant_behavior(node)
            entities.append(entity)

        wires: list[list[int]] = []
        for node in design.combinators:
            node_number = entity_numbers[f"node:{node.id}"]
            if isinstance(node, (ArithmeticCombinator, DeciderCombinator)):
                for network in dict.fromkeys(node.input_networks):
                    color = network_colors[network]
                    self._append_wire(
                        wires,
                        positions,
                        entity_numbers[f"network:{network}"],
                        _circuit_connector(color),
                        node_number,
                        _input_connector(color),
                    )
                color = network_colors[node.output_network]
                self._append_wire(
                    wires,
                    positions,
                    entity_numbers[f"network:{node.output_network}"],
                    _circuit_connector(color),
                    node_number,
                    _output_connector(color),
                )
            else:
                color = network_colors[node.output_network]
                self._append_wire(
                    wires,
                    positions,
                    entity_numbers[f"network:{node.output_network}"],
                    _circuit_connector(color),
                    node_number,
                    _circuit_connector(color),
                )

        blueprint_json: dict[str, Any] = {
            "blueprint": {
                "item": "blueprint",
                "label": design.name,
                "description": self._blueprint_description(design, network_colors),
                "icons": [
                    {
                        "signal": {"type": "item", "name": "decider-combinator"},
                        "index": 1,
                    }
                ],
                "entities": entities,
                "wires": sorted(wires),
                "version": FACTORIO_BLUEPRINT_VERSION,
            }
        }
        blueprint_string = encode_blueprint(blueprint_json)
        expected_wire_count = sum(
            len(set(node.input_networks)) + 1
            if isinstance(node, (ArithmeticCombinator, DeciderCombinator))
            else 1
            for node in design.combinators
        )
        validation = self.validate(
            design,
            blueprint_json,
            blueprint_string,
            entity_numbers,
            expected_wire_count,
        )
        if not validation.valid:
            raise BlueprintCompileError("; ".join(validation.messages))
        return CircuitBlueprintArtifact(
            design_id=design.id,
            unit_ref=design.unit_ref,
            implementation_id=design.implementation_id,
            resolution_lock=design.resolution_lock,
            source_map=design.source_map,
            blueprint_json=blueprint_json,
            blueprint_string=blueprint_string,
            network_colors=network_colors,
            entity_numbers=entity_numbers,
            validation=validation,
        )

    def validate(
        self,
        design: CircuitUnitDesign,
        blueprint_json: dict[str, Any],
        blueprint_string: str,
        entity_numbers: Mapping[str, int],
        expected_wire_count: int,
    ) -> BlueprintValidationResult:
        blueprint = blueprint_json.get("blueprint", {})
        entities = blueprint.get("entities", [])
        wires = blueprint.get("wires", [])
        numbers = [entity.get("entity_number") for entity in entities]
        number_set = set(numbers)
        positions = [
            (entity.get("position", {}).get("x"), entity.get("position", {}).get("y"))
            for entity in entities
        ]
        wire_endpoints_valid = all(
            isinstance(wire, list)
            and len(wire) == 4
            and wire[0] in number_set
            and wire[2] in number_set
            and wire[1] in {1, 2}
            and wire[3] in {1, 2, 3, 4}
            for wire in wires
        )
        try:
            codec_round_trip = decode_blueprint(blueprint_string) == blueprint_json
        except ValueError:
            codec_round_trip = False

        checks = {
            "codec_round_trip": codec_round_trip,
            "entity_numbers_unique": len(numbers) == len(number_set),
            "entity_numbers_consecutive": numbers == list(range(1, len(numbers) + 1)),
            "positions_unique": len(positions) == len(set(positions)),
            "wire_endpoints_valid": wire_endpoints_valid,
            "all_logical_nodes_present": all(
                f"node:{node.id}" in entity_numbers for node in design.combinators
            ),
            "all_network_anchors_present": all(
                f"network:{network}" in entity_numbers for network in design.networks
            ),
            "wire_count_matches_ir": len(wires) == expected_wire_count,
            "factorio_version_present": isinstance(blueprint.get("version"), int),
        }
        failures = tuple(name for name, passed in checks.items() if not passed)
        return BlueprintValidationResult(
            valid=not failures,
            checks=checks,
            messages=tuple(f"failed: {name}" for name in failures),
        )

    def _append_wire(
        self,
        wires: list[list[int]],
        positions: Mapping[int, tuple[float, float]],
        source_entity: int,
        source_connector: int,
        target_entity: int,
        target_connector: int,
    ) -> None:
        distance = math.dist(positions[source_entity], positions[target_entity])
        if distance > MAX_CIRCUIT_WIRE_DISTANCE:
            raise BlueprintCompileError(
                f"wire between entities {source_entity} and {target_entity} is too long"
            )
        wires.append(
            [source_entity, source_connector, target_entity, target_connector]
        )

    def _arithmetic_behavior(self, node: ArithmeticCombinator) -> dict[str, Any]:
        conditions: dict[str, Any] = {
            "first_signal": _signal_id(node.left_signal),
            "operation": node.operator.value,
            "output_signal": _signal_id(node.output_signal),
        }
        if node.right_signal is not None:
            conditions["second_signal"] = _signal_id(node.right_signal)
        else:
            conditions["second_constant"] = node.right_constant
        return {"arithmetic_conditions": conditions}

    def _decider_behavior(self, node: DeciderCombinator) -> dict[str, Any]:
        conditions: list[dict[str, Any]] = []
        for clause in node.condition.clauses:
            for comparison_index, comparison in enumerate(clause.comparisons):
                condition: dict[str, Any] = {
                    "first_signal": _signal_id(comparison.first_signal),
                    "comparator": comparison.comparator.value,
                }
                if conditions:
                    condition["compare_type"] = (
                        "and" if comparison_index > 0 else "or"
                    )
                if comparison.second_signal is not None:
                    condition["second_signal"] = _signal_id(
                        comparison.second_signal
                    )
                else:
                    condition["constant"] = comparison.constant
                conditions.append(condition)

        outputs = [
            {
                "signal": _signal_id(output.signal),
                "copy_count_from_input": output.copy_count_from_input,
                **(
                    {}
                    if output.copy_count_from_input
                    else {"constant": output.constant}
                ),
            }
            for output in node.outputs
        ]
        return {
            "decider_conditions": {
                "conditions": conditions,
                "outputs": outputs,
            }
        }

    def _constant_behavior(self, node: ConstantCombinator) -> dict[str, Any]:
        filters = [
            {
                "index": index,
                **_signal_id(signal.signal),
                "count": signal.value,
            }
            for index, signal in enumerate(node.signals, start=1)
        ]
        return {
            "sections": {
                "sections": [
                    {
                        "index": 1,
                        "filters": filters,
                    }
                ]
            }
        }

    def _network_description(
        self,
        design: CircuitUnitDesign,
        network: str,
        color: WireColor,
    ) -> str:
        ports = [port for port in design.ports if port.network == network]
        port_text = ", ".join(
            f"{port.direction.value} {port.name}={port.signal}" for port in ports
        )
        return (
            f"Agent Factorio network: {network} ({color.value}); "
            f"{port_text or 'internal'}"
        )

    def _blueprint_description(
        self,
        design: CircuitUnitDesign,
        colors: Mapping[str, WireColor],
    ) -> str:
        ports = "; ".join(
            f"{port.direction.value} {port.name}={port.signal} "
            f"on {port.network}/{colors[port.network].value}"
            for port in design.ports
        )
        return f"Generated by Agent Factorio. {design.description} Ports: {ports}"
