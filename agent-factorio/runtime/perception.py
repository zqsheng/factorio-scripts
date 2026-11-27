"""Read-only perception skills for the main LangGraph runtime."""

from __future__ import annotations

from typing import Any, Protocol, cast

from .bridge import FactorioBridgeError
from .circuit import CircuitNetworkAnalyzer
from .context import CircuitEnvironmentSnapshot, EntitySnapshot, GameContext
from .contracts import GameBridge
from .models import SkillContext, SkillOutcome, SkillResult, WorldObservation


class CharacterEnvironmentBridge(GameBridge, Protocol):
    def build_game_context(self, **kwargs: Any) -> GameContext: ...

    def observe_entity(self, unit_number: int, **kwargs: Any) -> EntitySnapshot: ...

    def observe_circuit_networks(self, **kwargs: Any) -> CircuitEnvironmentSnapshot: ...


def _failure(exc: Exception) -> SkillResult:
    if isinstance(exc, FactorioBridgeError):
        return SkillResult(
            outcome=SkillOutcome.FAILED,
            message=exc.message,
            error_code=exc.code,
        )
    return SkillResult(
        outcome=SkillOutcome.FAILED,
        message=str(exc),
        error_code="INVALID_PERCEPTION_REQUEST",
    )


class PerceiveCharacterEnvironmentSkill:
    name = "perceive_character_environment"

    def execute(self, bridge: GameBridge, context: SkillContext) -> SkillResult:
        environment_bridge = cast(CharacterEnvironmentBridge, bridge)
        arguments = context.step.arguments
        try:
            game_context = environment_bridge.build_game_context(
                radius=arguments.get("radius"),
                entity_limit=arguments.get("entity_limit"),
                resource_limit=arguments.get("resource_limit"),
                entity_fields=(
                    tuple(arguments["entity_fields"])
                    if arguments.get("entity_fields")
                    else None
                ),
                request_scope=str(
                    arguments.get("request_scope", "character-environment")
                ),
                current_tick=context.observation.tick,
            )
        except (FactorioBridgeError, TypeError, ValueError) as exc:
            return _failure(exc)
        return SkillResult(
            outcome=SkillOutcome.SUCCESS,
            message="character environment observed",
            data={"game_context": game_context.model_dump(mode="json")},
        )

    def verify(
        self,
        observation: WorldObservation,
        result: SkillResult,
        context: SkillContext,
    ) -> bool:
        payload = result.data.get("game_context")
        return (
            isinstance(payload, dict)
            and isinstance(payload.get("world_revision"), int)
            and payload["world_revision"] <= observation.revision
        )


class InspectSelectedEntitySkill:
    name = "inspect_selected_entity"

    def execute(self, bridge: GameBridge, context: SkillContext) -> SkillResult:
        environment_bridge = cast(CharacterEnvironmentBridge, bridge)
        arguments = context.step.arguments
        try:
            unit_number = int(arguments["unit_number"])
            entity = environment_bridge.observe_entity(
                unit_number,
                entity_fields=(
                    tuple(arguments["entity_fields"])
                    if arguments.get("entity_fields")
                    else None
                ),
            )
        except (FactorioBridgeError, KeyError, TypeError, ValueError) as exc:
            return _failure(exc)
        return SkillResult(
            outcome=SkillOutcome.SUCCESS,
            message="entity observed",
            data={"entity": entity.model_dump(mode="json")},
        )

    def verify(
        self,
        observation: WorldObservation,
        result: SkillResult,
        context: SkillContext,
    ) -> bool:
        entity = result.data.get("entity")
        return isinstance(entity, dict) and entity.get("unit_number") == int(
            context.step.arguments["unit_number"]
        )


class DescribeLocalFactorySkill:
    """Produce an evidence-only summary without asking an LLM to infer facts."""

    name = "describe_local_factory"

    def execute(self, bridge: GameBridge, context: SkillContext) -> SkillResult:
        environment_bridge = cast(CharacterEnvironmentBridge, bridge)
        try:
            game_context = environment_bridge.build_game_context(
                radius=context.step.arguments.get("radius"),
                entity_limit=context.step.arguments.get("entity_limit"),
                resource_limit=context.step.arguments.get("resource_limit"),
                request_scope="describe-local-factory",
                current_tick=context.observation.tick,
            )
        except (FactorioBridgeError, TypeError, ValueError) as exc:
            return _failure(exc)
        entity_counts: dict[str, int] = {}
        for entity in game_context.nearby_entities:
            entity_counts[entity.name] = entity_counts.get(entity.name, 0) + 1
        resource_amounts: dict[str, int] = {}
        for resource in game_context.nearby_resources:
            resource_amounts[resource.name] = (
                resource_amounts.get(resource.name, 0) + resource.amount
            )
        return SkillResult(
            outcome=SkillOutcome.SUCCESS,
            message="local factory summarized from direct observations",
            data={
                "observed_at_tick": game_context.observed_at_tick,
                "entity_counts": entity_counts,
                "resource_amounts": resource_amounts,
                "inventory": (
                    game_context.player.inventory.model_dump(mode="json")
                    if game_context.player.inventory is not None
                    else None
                ),
                "unknowns": [
                    unknown.model_dump(mode="json")
                    for unknown in game_context.unknowns
                ],
            },
        )

    def verify(
        self,
        observation: WorldObservation,
        result: SkillResult,
        context: SkillContext,
    ) -> bool:
        tick = result.data.get("observed_at_tick")
        return isinstance(tick, int) and tick <= observation.revision


class AnalyzeCircuitNetworkSkill:
    """Analyze directly observed topology without inferring the player's intent."""

    name = "analyze_circuit_network"

    def execute(self, bridge: GameBridge, context: SkillContext) -> SkillResult:
        environment_bridge = cast(CharacterEnvironmentBridge, bridge)
        try:
            game_context = environment_bridge.build_game_context(
                radius=context.step.arguments.get("radius"),
                request_scope="analyze-circuit-network",
                current_tick=context.observation.tick,
            )
            snapshot = game_context.circuit_networks
            analysis = CircuitNetworkAnalyzer().analyze(snapshot)
        except (FactorioBridgeError, TypeError, ValueError) as exc:
            return _failure(exc)
        return SkillResult(
            outcome=SkillOutcome.SUCCESS,
            message="circuit topology analyzed from direct observations",
            data={
                "circuit": snapshot.model_dump(mode="json"),
                "analysis": analysis.model_dump(mode="json"),
                "observed_at_tick": game_context.observed_at_tick,
                "world_revision": game_context.world_revision,
                "unknowns": [
                    unknown.model_dump(mode="json")
                    for unknown in game_context.unknowns
                    if unknown.path.startswith("circuit")
                ],
            },
        )

    def verify(
        self,
        observation: WorldObservation,
        result: SkillResult,
        context: SkillContext,
    ) -> bool:
        snapshot = result.data.get("circuit")
        analysis = result.data.get("analysis")
        return (
            isinstance(snapshot, dict)
            and isinstance(analysis, dict)
            and analysis.get("network_count") == len(snapshot.get("networks", ()))
            and analysis.get("connection_count")
            == len(snapshot.get("connections", ()))
        )
