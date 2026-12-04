"""Event-driven bridge for a local Factorio single-player game."""

from __future__ import annotations

import json
import os
import sys
import time
from collections.abc import Callable, Iterator
from dataclasses import dataclass
from pathlib import Path
from queue import Empty, Queue
from typing import TypeVar

from watchdog.events import FileSystemEvent, FileSystemEventHandler

if sys.platform == "darwin":
    from watchdog.observers.kqueue import KqueueObserver as NativeObserver
else:
    from watchdog.observers import Observer as NativeObserver

from .bridge import (
    FactorioBridgeError,
    parse_player_environment_payload,
    parse_player_spacetime_payload,
)
from .context import (
    CircuitEnvironmentSnapshot,
    CircuitWireEndpoint,
    ENTITY_DETAIL_FIELDS,
    EntitySnapshot,
    EnvironmentScope,
    GameContext,
    GameContextBuilder,
    InventorySnapshot,
    ObservationCompleteness,
    PlayerEnvironmentObservation,
    ResourceSnapshot,
)
from .models import MapPosition, PlayerSpacetimeObservation, WorldObservation

ObservationT = TypeVar("ObservationT")


def _factorio_user_data_dir() -> Path:
    if sys.platform == "darwin":
        return Path.home() / "Library/Application Support/factorio"
    if sys.platform == "win32":
        app_data = os.environ.get("APPDATA")
        if not app_data:
            raise FactorioBridgeError(
                "STATE_PATH_UNAVAILABLE", "APPDATA is not defined"
            )
        return Path(app_data) / "Factorio"
    return Path.home() / ".factorio"


def default_player_state_path() -> Path:
    """Return the conventional Factorio spacetime-state path."""
    override = os.environ.get("FACTORIO_PLAYER_STATE")
    if override:
        return Path(override).expanduser()
    return _factorio_user_data_dir() / (
        "script-output/agent-factorio/player-spacetime.json"
    )


def default_environment_state_path() -> Path:
    """Return the conventional Factorio character-environment path."""
    override = os.environ.get("FACTORIO_ENVIRONMENT_STATE")
    if override:
        return Path(override).expanduser()
    return _factorio_user_data_dir() / (
        "script-output/agent-factorio/player-environment.json"
    )


def default_game_data_path() -> Path:
    """Return the conventional exported Factorio prototype-data path."""
    override = os.environ.get("FACTORIO_GAME_DATA")
    if override:
        return Path(override).expanduser()
    return _factorio_user_data_dir() / ("script-output/agent-factorio/game-data.json")


@dataclass(frozen=True, slots=True)
class SinglePlayerBridgeConfig:
    """Snapshot locations and optional wall-clock freshness limit."""

    state_path: Path
    max_age_seconds: float | None = None
    environment_state_path: Path | None = None

    def __post_init__(self) -> None:
        if self.max_age_seconds is not None and self.max_age_seconds <= 0:
            raise ValueError("player-state max age must be positive")

    @property
    def effective_environment_state_path(self) -> Path:
        return self.environment_state_path or self.state_path.with_name(
            "player-environment.json"
        )

    @classmethod
    def default(
        cls, *, max_age_seconds: float | None = None
    ) -> "SinglePlayerBridgeConfig":
        return cls(
            state_path=default_player_state_path(),
            max_age_seconds=max_age_seconds,
            environment_state_path=default_environment_state_path(),
        )


class _StateEventHandler(FileSystemEventHandler):
    def __init__(self, state_path: Path, changes: Queue[None]) -> None:
        self.state_path = state_path.resolve()
        self.changes = changes

    def on_any_event(self, event: FileSystemEvent) -> None:
        paths = [Path(event.src_path).resolve()]
        destination = getattr(event, "dest_path", "")
        if destination:
            paths.append(Path(destination).resolve())
        if self.state_path in paths:
            self.changes.put(None)


class SinglePlayerEventBridge:
    """Read current state and stream changes emitted by Factorio events."""

    PROTOCOL_VERSION = "1"

    def __init__(self, config: SinglePlayerBridgeConfig | None = None) -> None:
        self.config = config or SinglePlayerBridgeConfig.default()
        self._last_game_context: GameContext | None = None

    def observe_player_spacetime(self) -> PlayerSpacetimeObservation:
        payload = self._read_state(self.config.state_path)
        return parse_player_spacetime_payload(
            payload, protocol_version=self.PROTOCOL_VERSION
        )

    def observe_player_environment(self) -> PlayerEnvironmentObservation:
        payload = self._read_state(self.config.effective_environment_state_path)
        return parse_player_environment_payload(
            payload, protocol_version=self.PROTOCOL_VERSION
        )

    def observe_inventory(self) -> InventorySnapshot:
        return self.observe_player_environment().inventory

    def observe_area(
        self,
        *,
        radius: float | None = None,
        entity_limit: int | None = None,
        resource_limit: int | None = None,
        entity_fields: tuple[str, ...] | None = None,
    ) -> PlayerEnvironmentObservation:
        """Return a smaller task-scoped projection of the exported environment."""
        observation = self.observe_player_environment()
        scope = observation.scope
        selected_radius = scope.radius if radius is None else radius
        selected_entity_limit = (
            scope.entity_limit if entity_limit is None else entity_limit
        )
        selected_resource_limit = (
            scope.resource_limit if resource_limit is None else resource_limit
        )
        selected_fields = (
            scope.entity_fields if entity_fields is None else entity_fields
        )
        if selected_radius <= 0:
            raise ValueError("radius must be positive")
        if selected_radius > scope.radius:
            raise FactorioBridgeError(
                "SCOPE_NOT_AVAILABLE",
                f"requested radius {selected_radius} exceeds exported radius {scope.radius}",
            )
        if selected_entity_limit <= 0 or selected_resource_limit <= 0:
            raise ValueError("result limits must be positive")
        if selected_entity_limit > scope.entity_limit:
            raise FactorioBridgeError(
                "SCOPE_NOT_AVAILABLE",
                "requested entity limit exceeds the exported limit",
            )
        if selected_resource_limit > scope.resource_limit:
            raise FactorioBridgeError(
                "SCOPE_NOT_AVAILABLE",
                "requested resource limit exceeds the exported limit",
            )
        unknown_fields = set(selected_fields) - ENTITY_DETAIL_FIELDS
        if unknown_fields:
            raise ValueError(f"unsupported entity fields: {sorted(unknown_fields)}")

        nearby_entities = [
            entity
            for entity in observation.entities
            if entity.distance <= selected_radius
        ]
        nearby_resources = [
            resource
            for resource in observation.resources
            if resource.distance <= selected_radius
        ]
        entities_truncated = len(nearby_entities) > selected_entity_limit
        resources_truncated = len(nearby_resources) > selected_resource_limit
        if observation.completeness.entities_truncated and (
            not observation.entities
            or observation.entities[-1].distance <= selected_radius
        ):
            entities_truncated = True
        if observation.completeness.resources_truncated and (
            not observation.resources
            or observation.resources[-1].distance <= selected_radius
        ):
            resources_truncated = True

        projected_entities = tuple(
            self._project_entity(entity, selected_fields)
            for entity in nearby_entities[:selected_entity_limit]
        )
        projected_resources = tuple(nearby_resources[:selected_resource_limit])
        projected_circuit = self._project_circuit(
            observation.circuit,
            center=scope.center,
            surface_name=scope.surface_name,
            radius=selected_radius,
        )
        projected_scope = EnvironmentScope(
            surface_name=scope.surface_name,
            center=scope.center,
            radius=selected_radius,
            entity_limit=selected_entity_limit,
            resource_limit=selected_resource_limit,
            entity_fields=selected_fields,
        )
        return observation.model_copy(
            update={
                "scope": projected_scope,
                "entities": projected_entities,
                "resources": projected_resources,
                "circuit": projected_circuit,
                "completeness": ObservationCompleteness(
                    entities_truncated=entities_truncated,
                    resources_truncated=resources_truncated,
                ),
            }
        )

    def observe_entity(
        self,
        unit_number: int,
        *,
        entity_fields: tuple[str, ...] | None = None,
    ) -> EntitySnapshot:
        if unit_number <= 0:
            raise ValueError("unit_number must be positive")
        observation = self.observe_area(entity_fields=entity_fields)
        for entity in observation.entities:
            if entity.unit_number == unit_number:
                return entity
        code = (
            "ENTITY_NOT_IN_SNAPSHOT"
            if observation.completeness.entities_truncated
            else "ENTITY_NOT_FOUND"
        )
        raise FactorioBridgeError(
            code,
            f"entity {unit_number} is not present in the exported player area",
        )

    def find_nearby_resources(
        self, *, radius: float | None = None, limit: int | None = None
    ) -> tuple[ResourceSnapshot, ...]:
        return self.observe_area(
            radius=radius,
            resource_limit=limit,
        ).resources

    def observe_circuit_networks(
        self, *, radius: float | None = None
    ) -> CircuitEnvironmentSnapshot:
        """Read the bounded red/green circuit topology around the character."""
        return self.observe_area(radius=radius).circuit

    def build_game_context(
        self,
        *,
        radius: float | None = None,
        entity_limit: int | None = None,
        resource_limit: int | None = None,
        entity_fields: tuple[str, ...] | None = None,
        request_scope: str = "character-environment",
        current_tick: int | None = None,
        max_age_ticks: int = 600,
    ) -> GameContext:
        observation = self.observe_area(
            radius=radius,
            entity_limit=entity_limit,
            resource_limit=resource_limit,
            entity_fields=entity_fields,
        )
        return GameContextBuilder(max_age_ticks=max_age_ticks).build(
            observation,
            request_scope=request_scope,
            current_tick=current_tick,
        )

    def iter_player_spacetime_changes(
        self, *, timeout_seconds: float | None = None
    ) -> Iterator[PlayerSpacetimeObservation]:
        return self._iter_changes(
            self.config.state_path,
            self.observe_player_spacetime,
            timeout_seconds=timeout_seconds,
        )

    def iter_player_environment_changes(
        self, *, timeout_seconds: float | None = None
    ) -> Iterator[PlayerEnvironmentObservation]:
        return self._iter_changes(
            self.config.effective_environment_state_path,
            self.observe_player_environment,
            timeout_seconds=timeout_seconds,
        )

    def _iter_changes(
        self,
        state_path: Path,
        loader: Callable[[], ObservationT],
        *,
        timeout_seconds: float | None,
    ) -> Iterator[ObservationT]:
        """Yield initial state and subsequent native filesystem change events."""
        if not state_path.parent.is_dir():
            raise FactorioBridgeError(
                "STATE_NOT_FOUND",
                f"single-player state directory does not exist: {state_path.parent}",
            )

        changes: Queue[None] = Queue()
        handler = _StateEventHandler(state_path, changes)
        observer = NativeObserver()
        observer.schedule(handler, str(state_path.parent), recursive=False)
        observer.start()
        deadline = (
            time.monotonic() + timeout_seconds if timeout_seconds is not None else None
        )
        previous: ObservationT | None = None
        try:
            previous = loader()
            yield previous
            while True:
                wait_seconds = None
                if deadline is not None:
                    wait_seconds = deadline - time.monotonic()
                    if wait_seconds <= 0:
                        return
                try:
                    changes.get(timeout=wait_seconds)
                except Empty:
                    return
                while not changes.empty():
                    changes.get_nowait()
                current = loader()
                if current != previous:
                    previous = current
                    yield current
        finally:
            observer.stop()
            observer.join(timeout=2)

    def observe(self) -> WorldObservation:
        environment_path = self.config.effective_environment_state_path
        if environment_path.is_file():
            environment = self.observe_player_environment()
            context_builder = GameContextBuilder()
            game_context = (
                context_builder.reconcile(self._last_game_context, environment)
                if self._last_game_context is not None
                else context_builder.build(environment)
            )
            self._last_game_context = game_context
            inventory = {
                (
                    item.name
                    if item.quality == "normal"
                    else f"{item.name}@{item.quality}"
                ): item.count
                for item in environment.inventory.items
            }
            return WorldObservation(
                tick=environment.time.tick,
                revision=environment.revision,
                inventory=inventory,
                facts={
                    "player_environment": environment.model_dump(mode="json"),
                    "game_context": game_context.model_dump(mode="json"),
                    "player_spacetime": {
                        "kind": "player-spacetime",
                        "observed_at_tick": environment.observed_at_tick,
                        "player": environment.player.model_dump(mode="json"),
                        "time": environment.time.model_dump(mode="json"),
                        "space": environment.space.model_dump(mode="json"),
                    },
                },
            )
        player = self.observe_player_spacetime()
        return WorldObservation(
            tick=player.time.tick,
            revision=player.time.tick,
            facts={"player_spacetime": player.model_dump(mode="json")},
        )

    @staticmethod
    def wait(ticks: int) -> None:
        if ticks < 0:
            raise ValueError("ticks cannot be negative")
        time.sleep(ticks / 60)

    def _read_state(self, path: Path) -> object:
        try:
            metadata = path.stat()
        except FileNotFoundError as exc:
            raise FactorioBridgeError(
                "STATE_NOT_FOUND",
                f"single-player state does not exist: {path}",
            ) from exc
        except OSError as exc:
            raise FactorioBridgeError(
                "STATE_UNREADABLE", f"cannot inspect player state {path}: {exc}"
            ) from exc
        if self.config.max_age_seconds is not None:
            age_seconds = max(0.0, time.time() - metadata.st_mtime)
            if age_seconds > self.config.max_age_seconds:
                raise FactorioBridgeError(
                    "STALE_STATE",
                    f"player state is {age_seconds:.1f}s old; "
                    f"limit is {self.config.max_age_seconds:.1f}s",
                )
        return self._read_json(path)

    @staticmethod
    def _project_entity(
        entity: EntitySnapshot, selected_fields: tuple[str, ...]
    ) -> EntitySnapshot:
        updates = {
            field: None
            for field in ENTITY_DETAIL_FIELDS
            if field not in selected_fields
        }
        return entity.model_copy(update=updates)

    @classmethod
    def _project_circuit(
        cls,
        circuit: CircuitEnvironmentSnapshot,
        *,
        center: MapPosition,
        surface_name: str,
        radius: float,
    ) -> CircuitEnvironmentSnapshot:
        projected_connections = []
        network_keys: set[tuple[str, int]] = set()
        for connection in circuit.connections:
            source = cls._project_circuit_endpoint(
                connection.source,
                center=center,
                surface_name=surface_name,
                radius=radius,
            )
            target = cls._project_circuit_endpoint(
                connection.target,
                center=center,
                surface_name=surface_name,
                radius=radius,
            )
            if source.in_scope or target.in_scope:
                projected_connections.append(
                    connection.model_copy(update={"source": source, "target": target})
                )
                network_keys.add((connection.color, connection.network_id))
        projected_networks = tuple(
            network
            for network in circuit.networks
            if (network.color, network.network_id) in network_keys
        )
        return circuit.model_copy(
            update={
                "networks": projected_networks,
                "connections": tuple(projected_connections),
            }
        )

    @staticmethod
    def _project_circuit_endpoint(
        endpoint: CircuitWireEndpoint,
        *,
        center: MapPosition,
        surface_name: str,
        radius: float,
    ) -> CircuitWireEndpoint:
        x = endpoint.position.x - center.x
        y = endpoint.position.y - center.y
        in_scope = (
            endpoint.surface_name == surface_name and x * x + y * y <= radius * radius
        )
        return endpoint.model_copy(update={"in_scope": in_scope})

    @staticmethod
    def _read_json(path: Path) -> object:
        last_error: Exception | None = None
        for attempt in range(3):
            try:
                return json.loads(path.read_text(encoding="utf-8"))
            except (OSError, UnicodeError, json.JSONDecodeError) as exc:
                last_error = exc
                if attempt < 2:
                    time.sleep(0.02)
        raise FactorioBridgeError(
            "INVALID_RESPONSE", f"player state is not valid JSON: {last_error}"
        )
