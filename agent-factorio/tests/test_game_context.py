"""Tests for task-scoped context, uncertainty, and the fake bridge."""

from __future__ import annotations

from runtime import (
    FakeFactorioBridge,
    FreshnessState,
    GameContextBuilder,
    ObservationCompleteness,
    PlayerEnvironmentObservation,
    UnknownReason,
    WorldObservation,
)
from test_single_player_bridge import environment_state_payload


def observation() -> PlayerEnvironmentObservation:
    return PlayerEnvironmentObservation.model_validate(
        environment_state_payload()["data"]
    )


def test_context_builder_preserves_direct_sources_and_empty_vs_unknown() -> None:
    source = observation()
    empty_inventory = source.inventory.model_copy(
        update={"items": (), "total_count": 0, "empty_slot_count": 80}
    )
    source = source.model_copy(update={"inventory": empty_inventory})

    context = GameContextBuilder(max_age_ticks=60).build(source)

    assert context.is_complete is True
    assert context.player.inventory is not None
    assert context.player.inventory.items == ()
    assert context.sources[0].direct_observation is True
    assert context.freshness["inventory"].state is FreshnessState.FRESH


def test_context_builder_marks_truncated_and_stale_facts() -> None:
    source = observation().model_copy(
        update={
            "completeness": ObservationCompleteness(entities_truncated=True)
        }
    )

    context = GameContextBuilder(max_age_ticks=5).build(
        source,
        current_tick=source.observed_at_tick + 10,
    )

    assert context.is_complete is False
    reasons = {unknown.reason for unknown in context.unknowns}
    assert UnknownReason.STALE in reasons
    assert UnknownReason.TRUNCATED in reasons
    assert context.freshness["entities"].state is FreshnessState.STALE


def test_context_builder_marks_unavailable_inventory_as_unknown() -> None:
    source = observation()
    unavailable = source.inventory.model_copy(
        update={
            "available": False,
            "items": (),
            "total_count": 0,
            "slot_count": 0,
            "empty_slot_count": 0,
        }
    )
    source = source.model_copy(update={"inventory": unavailable})

    context = GameContextBuilder().build(source)

    assert any(
        unknown.path == "player.inventory"
        and unknown.reason is UnknownReason.NOT_AVAILABLE
        for unknown in context.unknowns
    )


def test_fake_bridge_advances_without_factorio() -> None:
    bridge = FakeFactorioBridge(
        [WorldObservation(tick=10, revision=3, facts={"ready": False})]
    )

    initial = bridge.observe()
    bridge.wait(30)
    advanced = bridge.observe()

    assert initial.tick == 10
    assert advanced.tick == 40
    assert advanced.revision == 33
    assert bridge.waited_ticks == 30


def test_reconcile_marks_same_revision_disagreement() -> None:
    source = observation()
    builder = GameContextBuilder()
    previous = builder.build(source)
    changed_inventory = source.inventory.model_copy(
        update={
            "items": (),
            "total_count": 0,
            "empty_slot_count": source.inventory.slot_count,
        }
    )
    conflicting = source.model_copy(update={"inventory": changed_inventory})

    context = builder.reconcile(previous, conflicting)

    assert any(
        unknown.path == "player.inventory"
        and unknown.reason is UnknownReason.CONFLICT
        for unknown in context.unknowns
    )


def test_reconcile_does_not_let_old_revision_replace_new_context() -> None:
    builder = GameContextBuilder()
    current_source = PlayerEnvironmentObservation.model_validate(
        environment_state_payload(tick=200)["data"]
    )
    previous = builder.build(current_source)
    older = observation()

    context = builder.reconcile(previous, older, current_tick=200)

    assert context.world_revision == 200
    assert any(
        unknown.path == "world_revision"
        and unknown.reason is UnknownReason.CONFLICT
        for unknown in context.unknowns
    )


def test_reconcile_accepts_normal_newer_tick_changes() -> None:
    builder = GameContextBuilder()
    previous = builder.build(observation())
    newer = PlayerEnvironmentObservation.model_validate(
        environment_state_payload(tick=181)["data"]
    )

    context = builder.reconcile(previous, newer)

    assert context.world_revision == 181
    assert not any(
        unknown.reason is UnknownReason.CONFLICT for unknown in context.unknowns
    )


def test_reconcile_accepts_new_revision_within_same_tick() -> None:
    builder = GameContextBuilder()
    previous = builder.build(observation())
    later_event = PlayerEnvironmentObservation.model_validate(
        environment_state_payload(tick=180, revision=181)["data"]
    )

    context = builder.reconcile(previous, later_event)

    assert context.world_revision == 181
    assert not any(
        unknown.reason is UnknownReason.CONFLICT for unknown in context.unknowns
    )
