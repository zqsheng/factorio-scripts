"""Tests for read-only perception skills used by the main graph."""

from __future__ import annotations

from runtime import (
    AnalyzeCircuitNetworkSkill,
    DescribeLocalFactorySkill,
    GameContextBuilder,
    Goal,
    InspectSelectedEntitySkill,
    PerceiveCharacterEnvironmentSkill,
    PlanStep,
    PlayerEnvironmentObservation,
    SkillContext,
    SkillOutcome,
    WorldObservation,
)
from test_single_player_bridge import environment_state_payload


class PerceptionBridgeStub:
    def __init__(self) -> None:
        self.environment = PlayerEnvironmentObservation.model_validate(
            environment_state_payload()["data"]
        )
        self.calls = 0

    def observe(self) -> WorldObservation:
        return WorldObservation(
            tick=self.environment.observed_at_tick,
            revision=self.environment.observed_at_tick,
        )

    def wait(self, ticks: int) -> None:
        pass

    def build_game_context(self, **kwargs):
        self.calls += 1
        builder = GameContextBuilder()
        return builder.build(
            self.environment,
            request_scope=kwargs.get("request_scope", "test"),
            current_tick=kwargs.get("current_tick"),
        )

    def observe_entity(self, unit_number: int, **kwargs):
        self.calls += 1
        return next(
            entity
            for entity in self.environment.entities
            if entity.unit_number == unit_number
        )


def skill_context(skill: str, arguments: dict | None = None) -> SkillContext:
    return SkillContext(
        session_id="test-session",
        goal=Goal(id="perceive", description="Perceive the local factory"),
        step=PlanStep(
            id="step-1",
            skill=skill,
            arguments=arguments or {},
        ),
        observation=WorldObservation(tick=180, revision=180),
        attempt=1,
    )


def test_perceive_character_environment_returns_typed_context() -> None:
    bridge = PerceptionBridgeStub()
    skill = PerceiveCharacterEnvironmentSkill()
    context = skill_context(skill.name, {"radius": 16})

    result = skill.execute(bridge, context)

    assert result.outcome is SkillOutcome.SUCCESS
    assert result.data["game_context"]["world_revision"] == 180
    assert skill.verify(bridge.observe(), result, context) is True
    assert bridge.calls == 1


def test_inspect_selected_entity_uses_stable_unit_number() -> None:
    bridge = PerceptionBridgeStub()
    skill = InspectSelectedEntitySkill()
    context = skill_context(skill.name, {"unit_number": 100})

    result = skill.execute(bridge, context)

    assert result.outcome is SkillOutcome.SUCCESS
    assert result.data["entity"]["name"] == "stone-furnace"
    assert skill.verify(bridge.observe(), result, context) is True


def test_describe_local_factory_aggregates_only_observed_facts() -> None:
    bridge = PerceptionBridgeStub()
    skill = DescribeLocalFactorySkill()
    context = skill_context(skill.name)

    result = skill.execute(bridge, context)

    assert result.outcome is SkillOutcome.SUCCESS
    assert result.data["entity_counts"] == {
        "stone-furnace": 1,
        "transport-belt": 1,
    }
    assert result.data["resource_amounts"] == {"iron-ore": 1000}
    assert skill.verify(bridge.observe(), result, context) is True


def test_analyze_circuit_network_uses_observed_topology() -> None:
    bridge = PerceptionBridgeStub()
    skill = AnalyzeCircuitNetworkSkill()
    context = skill_context(skill.name, {"radius": 16})

    result = skill.execute(bridge, context)

    assert result.outcome is SkillOutcome.SUCCESS
    assert result.data["analysis"]["network_count"] == 1
    assert result.data["analysis"]["connection_count"] == 1
    assert result.data["observed_at_tick"] == 180
    assert skill.verify(bridge.observe(), result, context) is True
