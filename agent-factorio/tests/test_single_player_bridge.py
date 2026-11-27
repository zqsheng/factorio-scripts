"""Tests for event-driven local single-player perception."""

from __future__ import annotations

import json
import os
import time
from pathlib import Path

import pytest

from runtime import (
    FactorioBridgeError,
    SinglePlayerBridgeConfig,
    SinglePlayerEventBridge,
    default_environment_state_path,
    default_player_state_path,
)


def player_state_payload(
    *, tick: int = 180, x: float = 3.5, y: float = -7.25
) -> dict:
    return {
        "protocol_version": "1",
        "ok": True,
        "observed_at_tick": tick,
        "data": {
            "kind": "player-spacetime",
            "observed_at_tick": tick,
            "player": {
                "index": 1,
                "name": "engineer",
                "connected": True,
                "character_present": True,
            },
            "time": {"tick": tick, "ticks_per_second": 60},
            "space": {
                "coordinate_system": "factorio-map-position",
                "surface_name": "nauvis",
                "surface_index": 1,
                "position": {"x": x, "y": y},
            },
        },
    }


def environment_state_payload(*, tick: int = 180, revision: int | None = None) -> dict:
    return {
        "protocol_version": "1",
        "ok": True,
        "observed_at_tick": tick,
        "data": {
            "kind": "player-environment",
            "observed_at_tick": tick,
            "revision": revision or tick,
            "player": {
                "index": 1,
                "name": "engineer",
                "connected": True,
                "character_present": True,
            },
            "time": {"tick": tick, "ticks_per_second": 60},
            "space": {
                "coordinate_system": "factorio-map-position",
                "surface_name": "nauvis",
                "surface_index": 1,
                "position": {"x": 3.5, "y": -7.25},
            },
            "inventory": {
                "available": True,
                "items": [
                    {"name": "iron-plate", "quality": "normal", "count": 42}
                ],
                "total_count": 42,
                "slot_count": 80,
                "empty_slot_count": 79,
            },
            "scope": {
                "surface_name": "nauvis",
                "center": {"x": 3.5, "y": -7.25},
                "radius": 32,
                "entity_limit": 2,
                "resource_limit": 2,
                "entity_fields": [
                    "direction",
                    "force",
                    "health",
                    "max_health",
                    "recipe",
                    "status_code",
                ],
            },
            "entities": [
                {
                    "unit_number": 100,
                    "name": "stone-furnace",
                    "type": "furnace",
                    "position": {"x": 4.5, "y": -7.25},
                    "distance": 1,
                    "direction": 0,
                    "force": "player",
                    "status_code": 1,
                    "health": 200,
                    "max_health": 200,
                    "recipe": None,
                },
                {
                    "unit_number": 101,
                    "name": "transport-belt",
                    "type": "transport-belt",
                    "position": {"x": 6.5, "y": -7.25},
                    "distance": 3,
                    "direction": 4,
                    "force": "player",
                    "status_code": 1,
                    "health": 150,
                    "max_health": 150,
                    "recipe": None,
                },
            ],
            "resources": [
                {
                    "name": "iron-ore",
                    "position": {"x": 3.5, "y": -5.25},
                    "distance": 2,
                    "amount": 1000,
                }
            ],
            "circuit": {
                "networks": [
                    {
                        "network_id": 900,
                        "color": "red",
                        "connected_circuit_count": 2,
                        "signals": [
                            {
                                "type": "item",
                                "name": "iron-plate",
                                "quality": "normal",
                                "count": 42,
                            }
                        ],
                        "signals_truncated": False,
                    }
                ],
                "connections": [
                    {
                        "color": "red",
                        "network_id": 900,
                        "source": {
                            "unit_number": 100,
                            "entity_name": "stone-furnace",
                            "entity_type": "furnace",
                            "surface_name": "nauvis",
                            "position": {"x": 4.5, "y": -7.25},
                            "connector_id": 1,
                            "in_scope": True,
                        },
                        "target": {
                            "unit_number": 101,
                            "entity_name": "transport-belt",
                            "entity_type": "transport-belt",
                            "surface_name": "nauvis",
                            "position": {"x": 6.5, "y": -7.25},
                            "connector_id": 1,
                            "in_scope": True,
                        },
                        "origin_code": 1,
                    }
                ],
                "network_limit": 256,
                "connection_limit": 512,
                "signal_limit": 128,
                "networks_truncated": False,
                "connections_truncated": False,
            },
            "completeness": {
                "entities_truncated": False,
                "resources_truncated": False,
            },
        },
    }


def write_player_state(path: Path, payload: object) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload), encoding="utf-8")


def test_single_player_bridge_reads_typed_state(tmp_path: Path) -> None:
    path = tmp_path / "player-spacetime.json"
    write_player_state(path, player_state_payload())

    observation = SinglePlayerEventBridge(
        SinglePlayerBridgeConfig(path)
    ).observe()

    assert observation.tick == 180
    assert observation.revision == 180
    coordinates = observation.facts["player_spacetime"]
    assert coordinates["space"]["surface_name"] == "nauvis"
    assert coordinates["space"]["position"] == {"x": 3.5, "y": -7.25}


def test_single_player_bridge_streams_native_file_events(tmp_path: Path) -> None:
    path = tmp_path / "player-spacetime.json"
    write_player_state(path, player_state_payload())
    bridge = SinglePlayerEventBridge(SinglePlayerBridgeConfig(path))
    changes = bridge.iter_player_spacetime_changes(timeout_seconds=3)

    initial = next(changes)
    write_player_state(path, player_state_payload(tick=181, x=4.5))
    changed = next(changes)
    changes.close()

    assert initial.time.tick == 180
    assert changed.time.tick == 181
    assert changed.space.position.x == 4.5


def test_single_player_bridge_reads_character_environment(tmp_path: Path) -> None:
    player_path = tmp_path / "player-spacetime.json"
    environment_path = tmp_path / "player-environment.json"
    write_player_state(player_path, player_state_payload())
    write_player_state(environment_path, environment_state_payload())
    bridge = SinglePlayerEventBridge(SinglePlayerBridgeConfig(player_path))

    observation = bridge.observe_player_environment()
    inventory = bridge.observe_inventory()
    entity = bridge.observe_entity(100, entity_fields=("recipe",))
    resources = bridge.find_nearby_resources(radius=4, limit=1)
    circuit = bridge.observe_circuit_networks(radius=2)

    assert observation.scope.radius == 32
    assert inventory.total_count == 42
    assert inventory.items[0].name == "iron-plate"
    assert entity.name == "stone-furnace"
    assert entity.direction is None
    assert len(resources) == 1
    assert resources[0].name == "iron-ore"
    assert circuit.networks[0].signals[0].count == 42
    assert len(circuit.connections) == 1
    assert circuit.connections[0].target.in_scope is False
    world = bridge.observe()
    assert world.facts["game_context"]["player"]["inventory"]["total_count"] == 42
    assert world.facts["game_context"]["circuit_networks"]["networks"][0][
        "network_id"
    ] == 900


def test_area_projection_marks_result_limit_truncation(tmp_path: Path) -> None:
    player_path = tmp_path / "player-spacetime.json"
    write_player_state(player_path, player_state_payload())
    write_player_state(
        tmp_path / "player-environment.json", environment_state_payload()
    )
    bridge = SinglePlayerEventBridge(SinglePlayerBridgeConfig(player_path))

    observation = bridge.observe_area(radius=4, entity_limit=1)

    assert len(observation.entities) == 1
    assert observation.completeness.entities_truncated is True


def test_environment_changes_stream_from_native_file_events(tmp_path: Path) -> None:
    player_path = tmp_path / "player-spacetime.json"
    environment_path = tmp_path / "player-environment.json"
    write_player_state(player_path, player_state_payload())
    write_player_state(environment_path, environment_state_payload())
    bridge = SinglePlayerEventBridge(SinglePlayerBridgeConfig(player_path))
    changes = bridge.iter_player_environment_changes(timeout_seconds=3)

    initial = next(changes)
    write_player_state(environment_path, environment_state_payload(tick=181))
    changed = next(changes)
    changes.close()

    assert initial.observed_at_tick == 180
    assert changed.observed_at_tick == 181


def test_single_player_bridge_reports_missing_state(tmp_path: Path) -> None:
    with pytest.raises(FactorioBridgeError, match="STATE_NOT_FOUND") as caught:
        SinglePlayerEventBridge(
            SinglePlayerBridgeConfig(tmp_path / "missing.json")
        ).observe_player_spacetime()

    assert caught.value.code == "STATE_NOT_FOUND"


def test_single_player_bridge_can_reject_stale_state(tmp_path: Path) -> None:
    path = tmp_path / "stale.json"
    write_player_state(path, player_state_payload())
    old_time = time.time() - 30
    os.utime(path, (old_time, old_time))

    with pytest.raises(FactorioBridgeError, match="STALE_STATE"):
        SinglePlayerEventBridge(
            SinglePlayerBridgeConfig(path, max_age_seconds=5)
        ).observe_player_spacetime()


def test_player_state_path_can_be_overridden_by_environment(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    expected = tmp_path / "custom.json"
    monkeypatch.setenv("FACTORIO_PLAYER_STATE", str(expected))

    assert default_player_state_path() == expected


def test_environment_state_path_can_be_overridden(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    expected = tmp_path / "environment.json"
    monkeypatch.setenv("FACTORIO_ENVIRONMENT_STATE", str(expected))

    assert default_environment_state_path() == expected


@pytest.mark.parametrize(
    ("payload", "error_code"),
    [
        ({"protocol_version": "1", "ok": True}, "INVALID_RESPONSE"),
        ({**player_state_payload(), "protocol_version": "2"}, "PROTOCOL_MISMATCH"),
        (
            {
                "protocol_version": "1",
                "ok": False,
                "observed_at_tick": 42,
                "error": {
                    "code": "PLAYER_NOT_FOUND",
                    "message": "The requested player does not exist.",
                },
            },
            "PLAYER_NOT_FOUND",
        ),
    ],
)
def test_single_player_bridge_rejects_invalid_state_contract(
    tmp_path: Path, payload: object, error_code: str
) -> None:
    path = tmp_path / "invalid.json"
    write_player_state(path, payload)

    with pytest.raises(FactorioBridgeError) as caught:
        SinglePlayerEventBridge(
            SinglePlayerBridgeConfig(path)
        ).observe_player_spacetime()

    assert caught.value.code == error_code
