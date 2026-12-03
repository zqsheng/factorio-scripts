"""Command-line entry point for live Factorio runtime observations."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from .bridge import FactorioBridgeError
from .circuit import (
    CircuitNetworkAnalyzer,
    CircuitSubagent,
    CircuitUnitRequest,
    build_default_circuit_catalog,
)
from .production import (
    ProductionCalculator,
    ProductionRequest,
    PrototypeData,
)
from .single_player_bridge import (
    SinglePlayerBridgeConfig,
    SinglePlayerEventBridge,
    default_game_data_path,
)


def add_state_paths(parser: argparse.ArgumentParser) -> None:
    parser.add_argument(
        "--state-path",
        type=Path,
        help="override the Factorio script-output spacetime path",
    )
    parser.add_argument(
        "--environment-state-path",
        type=Path,
        help="override the Factorio script-output environment path",
    )


def add_area_arguments(parser: argparse.ArgumentParser) -> None:
    parser.add_argument("--radius", type=float)
    parser.add_argument("--entity-limit", type=int)
    parser.add_argument("--resource-limit", type=int)
    parser.add_argument(
        "--entity-fields",
        nargs="+",
        choices=(
            "direction",
            "force",
            "health",
            "max_health",
            "recipe",
            "status_code",
        ),
    )


def add_circuit_arguments(parser: argparse.ArgumentParser) -> None:
    parser.add_argument("kind", choices=build_default_circuit_catalog().kinds())
    parser.add_argument("--variant")
    parser.add_argument("--version", type=int)
    parser.add_argument("--implementation-id")
    parser.add_argument("--name", default="circuit-unit")
    parser.add_argument("--state-signal")
    parser.add_argument("--set-signal", default="signal-S")
    parser.add_argument("--reset-signal", default="signal-R")
    parser.add_argument("--pulse-signal", default="signal-P")
    parser.add_argument("--trigger-signal", default="signal-S")
    parser.add_argument("--enable-signal", default="signal-E")
    parser.add_argument("--done-signal", default="signal-D")
    parser.add_argument("--step", type=int, default=1)
    parser.add_argument("--duration-ticks", type=int, default=60)


def circuit_request(options: argparse.Namespace) -> CircuitUnitRequest:
    return CircuitUnitRequest(
        unit_kind=options.kind,
        variant=options.variant,
        version=options.version,
        implementation_id=options.implementation_id,
        name=options.name,
        state_signal=options.state_signal,
        set_signal=options.set_signal,
        reset_signal=options.reset_signal,
        pulse_signal=options.pulse_signal,
        trigger_signal=options.trigger_signal,
        enable_signal=options.enable_signal,
        done_signal=options.done_signal,
        step=options.step,
        duration_ticks=options.duration_ticks,
    )


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="python -m runtime",
        description="Read live Factorio context through the read-only bridge mod.",
    )
    subcommands = parser.add_subparsers(dest="command", required=True)
    coordinates = subcommands.add_parser(
        "player-coordinates",
        help="read a player's tick, surface, and x/y position",
    )
    add_state_paths(coordinates)
    coordinates.add_argument(
        "--max-age",
        type=float,
        help="reject player state older than this many wall-clock seconds",
    )
    watch = subcommands.add_parser(
        "watch-player-coordinates",
        help="stream event-driven player coordinate changes",
    )
    add_state_paths(watch)
    watch.add_argument(
        "--timeout",
        type=float,
        help="stop after this many seconds; wait indefinitely when omitted",
    )
    environment = subcommands.add_parser(
        "player-environment",
        help="read inventory, nearby entities, and nearby resources",
    )
    add_state_paths(environment)
    add_area_arguments(environment)
    environment.add_argument("--max-age", type=float)
    watch_environment = subcommands.add_parser(
        "watch-player-environment",
        help="stream event-driven character-environment changes",
    )
    add_state_paths(watch_environment)
    watch_environment.add_argument("--timeout", type=float)
    context = subcommands.add_parser(
        "player-context",
        help="build task-scoped context with freshness and unknown markers",
    )
    add_state_paths(context)
    add_area_arguments(context)
    context.add_argument("--max-age", type=float)
    context.add_argument("--current-tick", type=int)
    context.add_argument("--max-age-ticks", type=int, default=600)
    inspect_entity = subcommands.add_parser(
        "inspect-entity",
        help="read one nearby entity by its stable unit number",
    )
    add_state_paths(inspect_entity)
    inspect_entity.add_argument("unit_number", type=int)
    inspect_entity.add_argument("--max-age", type=float)
    inspect_entity.add_argument(
        "--entity-fields",
        nargs="+",
        choices=(
            "direction",
            "force",
            "health",
            "max_health",
            "recipe",
            "status_code",
        ),
    )
    circuit_network = subcommands.add_parser(
        "circuit-network",
        help="read bounded red/green circuit topology and current signals",
    )
    add_state_paths(circuit_network)
    circuit_network.add_argument("--radius", type=float)
    circuit_network.add_argument("--max-age", type=float)
    analyze_circuit = subcommands.add_parser(
        "analyze-circuit-network",
        help="summarize observed circuit topology and uncertainty",
    )
    add_state_paths(analyze_circuit)
    analyze_circuit.add_argument("--radius", type=float)
    analyze_circuit.add_argument("--max-age", type=float)
    circuit = subcommands.add_parser(
        "design-circuit-unit",
        help="synthesize and validate a reusable combinator circuit unit",
    )
    add_circuit_arguments(circuit)
    subcommands.add_parser(
        "list-circuit-units",
        help="list versioned circuit variants, ports, and parameters",
    )
    blueprint = subcommands.add_parser(
        "generate-circuit-blueprint",
        help="generate an importable Factorio blueprint string for a circuit unit",
    )
    add_circuit_arguments(blueprint)
    blueprint.add_argument(
        "--format",
        choices=("string", "json"),
        default="string",
        help="print only the import string or the full blueprint artifact",
    )
    production = subcommands.add_parser(
        "plan-production",
        help="compute a Helmod-style production plan from exported game data",
    )
    production.add_argument(
        "--game-data",
        type=Path,
        help="override the exported game prototype data path",
    )
    production.add_argument(
        "--output",
        action="append",
        required=True,
        metavar="ITEM=RATE",
        help="required output rate in items per second (repeatable)",
    )
    production.add_argument(
        "--input",
        action="append",
        default=[],
        metavar="ITEM=RATE",
        help="declared external supply rate (repeatable)",
    )
    production.add_argument(
        "--prefer",
        action="append",
        default=[],
        metavar="ITEM=RECIPE",
        help="explicit recipe choice for an item (repeatable)",
    )
    production.add_argument(
        "--machine",
        action="append",
        default=[],
        metavar="RECIPE=MACHINE",
        help="explicit machine choice for a recipe (repeatable)",
    )
    return parser


def _parse_rate_pairs(pairs: list[str]) -> dict[str, float]:
    result: dict[str, float] = {}
    for pair in pairs:
        item, separator, raw_rate = pair.partition("=")
        if not separator:
            raise ValueError(f"expected ITEM=RATE, got {pair!r}")
        result[item] = float(raw_rate)
    return result


def _parse_name_pairs(pairs: list[str]) -> dict[str, str]:
    result: dict[str, str] = {}
    for pair in pairs:
        key, separator, value = pair.partition("=")
        if not separator:
            raise ValueError(f"expected KEY=VALUE, got {pair!r}")
        result[key] = value
    return result


def main(arguments: list[str] | None = None) -> int:
    parser = build_parser()
    options = parser.parse_args(arguments)

    if options.command == "list-circuit-units":
        contracts = build_default_circuit_catalog().contracts()
        print(
            json.dumps(
                [contract.model_dump(mode="json") for contract in contracts],
                ensure_ascii=False,
                indent=2,
            )
        )
        return 0

    if options.command == "design-circuit-unit":
        try:
            result = CircuitSubagent().design_and_validate(
                circuit_request(options)
            )
        except ValueError as exc:
            print(f"circuit design failed: {exc}", file=sys.stderr)
            return 1
        print(result.model_dump_json(indent=2))
        return 0 if result.validation.valid else 2

    if options.command == "generate-circuit-blueprint":
        try:
            artifact = CircuitSubagent().design_blueprint(circuit_request(options))
        except ValueError as exc:
            print(f"circuit blueprint generation failed: {exc}", file=sys.stderr)
            return 1
        if options.format == "json":
            print(artifact.model_dump_json(indent=2))
        else:
            print(artifact.blueprint_string)
        return 0

    if options.command == "plan-production":
        try:
            data = PrototypeData.load(
                options.game_data or default_game_data_path()
            )
            request = ProductionRequest(
                outputs=_parse_rate_pairs(options.output),
                available_inputs=_parse_rate_pairs(options.input),
                recipe_choices=_parse_name_pairs(options.prefer),
                machine_choices=_parse_name_pairs(options.machine),
            )
            plan = ProductionCalculator(data).solve(request)
        except ValueError as exc:
            print(f"production planning failed: {exc}", file=sys.stderr)
            return 1
        print(plan.model_dump_json(indent=2))
        return 0 if plan.valid else 2

    bridge_commands = {
        "player-coordinates",
        "watch-player-coordinates",
        "player-environment",
        "watch-player-environment",
        "player-context",
        "inspect-entity",
        "circuit-network",
        "analyze-circuit-network",
    }
    if options.command in bridge_commands:
        try:
            defaults = SinglePlayerBridgeConfig.default(
                max_age_seconds=getattr(options, "max_age", None)
            )
            config = SinglePlayerBridgeConfig(
                state_path=options.state_path or defaults.state_path,
                max_age_seconds=getattr(options, "max_age", None),
                environment_state_path=(
                    options.environment_state_path
                    or (
                        options.state_path.with_name("player-environment.json")
                        if options.state_path
                        else defaults.environment_state_path
                    )
                ),
            )
            bridge = SinglePlayerEventBridge(config)
            if options.command == "watch-player-coordinates":
                for observation in bridge.iter_player_spacetime_changes(
                    timeout_seconds=options.timeout
                ):
                    print(observation.model_dump_json(), flush=True)
                return 0
            if options.command == "watch-player-environment":
                for observation in bridge.iter_player_environment_changes(
                    timeout_seconds=options.timeout
                ):
                    print(observation.model_dump_json(), flush=True)
                return 0
            if options.command == "player-environment":
                observation = bridge.observe_area(
                    radius=options.radius,
                    entity_limit=options.entity_limit,
                    resource_limit=options.resource_limit,
                    entity_fields=(
                        tuple(options.entity_fields)
                        if options.entity_fields
                        else None
                    ),
                )
            elif options.command == "player-context":
                observation = bridge.build_game_context(
                    radius=options.radius,
                    entity_limit=options.entity_limit,
                    resource_limit=options.resource_limit,
                    entity_fields=(
                        tuple(options.entity_fields)
                        if options.entity_fields
                        else None
                    ),
                    current_tick=options.current_tick,
                    max_age_ticks=options.max_age_ticks,
                )
            elif options.command == "inspect-entity":
                observation = bridge.observe_entity(
                    options.unit_number,
                    entity_fields=(
                        tuple(options.entity_fields)
                        if options.entity_fields
                        else None
                    ),
                )
            elif options.command in {"circuit-network", "analyze-circuit-network"}:
                context = bridge.build_game_context(
                    radius=options.radius,
                    request_scope=options.command,
                )
                if options.command == "analyze-circuit-network":
                    print(
                        json.dumps(
                            {
                                "observed_at_tick": context.observed_at_tick,
                                "world_revision": context.world_revision,
                                "circuit": context.circuit_networks.model_dump(mode="json"),
                                "analysis": CircuitNetworkAnalyzer()
                                .analyze(context.circuit_networks)
                                .model_dump(mode="json"),
                                "unknowns": [
                                    unknown.model_dump(mode="json")
                                    for unknown in context.unknowns
                                    if unknown.path.startswith("circuit")
                                ],
                            },
                            indent=2,
                        )
                    )
                    return 0
                observation = context
            else:
                observation = bridge.observe_player_spacetime()
        except (FactorioBridgeError, ValueError) as exc:
            print(f"Factorio observation failed: {exc}", file=sys.stderr)
            return 1
        print(observation.model_dump_json(indent=2))
        return 0

    parser.error(f"unsupported command: {options.command}")


if __name__ == "__main__":
    raise SystemExit(main())
