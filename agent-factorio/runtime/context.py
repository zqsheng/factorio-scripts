"""Typed character-environment observations and task-scoped game context."""

from __future__ import annotations

from enum import StrEnum
from typing import Literal

from pydantic import Field, field_validator, model_validator

from .models import (
    BridgeErrorDetail,
    FrozenModel,
    MapPosition,
    PlayerIdentity,
    SpaceCoordinate,
    TimeCoordinate,
)


class InventoryItem(FrozenModel):
    name: str = Field(min_length=1)
    quality: str = Field(default="normal", min_length=1)
    count: int = Field(gt=0)


class InventorySnapshot(FrozenModel):
    """Main inventory; unavailable is distinct from an observed empty inventory."""

    available: bool
    items: tuple[InventoryItem, ...] = ()
    total_count: int = Field(default=0, ge=0)
    slot_count: int = Field(default=0, ge=0)
    empty_slot_count: int = Field(default=0, ge=0)

    @field_validator("items", mode="before")
    @classmethod
    def normalize_empty_items(cls, value: object) -> object:
        return () if value == {} else value

    @model_validator(mode="after")
    def validate_counts(self) -> "InventorySnapshot":
        if sum(item.count for item in self.items) != self.total_count:
            raise ValueError("inventory total_count must equal the item count sum")
        if self.empty_slot_count > self.slot_count:
            raise ValueError("empty slots cannot exceed inventory slots")
        if not self.available and (
            self.items or self.total_count or self.slot_count or self.empty_slot_count
        ):
            raise ValueError("unavailable inventory cannot contain observed values")
        keys = {(item.name, item.quality) for item in self.items}
        if len(keys) != len(self.items):
            raise ValueError("inventory item and quality pairs must be unique")
        return self


class EntitySnapshot(FrozenModel):
    """Bounded, read-only summary of one nearby entity."""

    unit_number: int | None = Field(default=None, gt=0)
    name: str = Field(min_length=1)
    type: str = Field(min_length=1)
    position: MapPosition
    distance: float = Field(ge=0)
    direction: int | None = Field(default=None, ge=0)
    force: str | None = None
    status_code: int | None = Field(default=None, ge=0)
    health: float | None = Field(default=None, ge=0)
    max_health: float | None = Field(default=None, gt=0)
    recipe: str | None = None

    @model_validator(mode="after")
    def validate_health(self) -> "EntitySnapshot":
        if self.health is not None and self.max_health is None:
            raise ValueError("entity health requires max_health")
        return self


class ResourceSnapshot(FrozenModel):
    name: str = Field(min_length=1)
    position: MapPosition
    distance: float = Field(ge=0)
    amount: int = Field(ge=0)


CircuitWireColor = Literal["red", "green"]


class CircuitSignalSnapshot(FrozenModel):
    """One signed signal value observed on a circuit network."""

    type: str = Field(min_length=1)
    name: str = Field(min_length=1)
    quality: str | None = None
    count: int


class CircuitWireEndpoint(FrozenModel):
    """Stable-enough identity for one entity connector at observation time."""

    unit_number: int | None = Field(default=None, gt=0)
    entity_name: str = Field(min_length=1)
    entity_type: str = Field(min_length=1)
    surface_name: str = Field(min_length=1)
    position: MapPosition
    connector_id: int = Field(ge=1)
    in_scope: bool


class CircuitWireConnection(FrozenModel):
    """One de-duplicated physical red or green wire."""

    color: CircuitWireColor
    network_id: int = Field(gt=0)
    source: CircuitWireEndpoint
    target: CircuitWireEndpoint
    origin_code: int | None = Field(default=None, ge=0)

    @model_validator(mode="after")
    def validate_endpoints(self) -> "CircuitWireConnection":
        if self.source == self.target:
            raise ValueError("circuit wire endpoints must be different")
        return self


class CircuitNetworkSnapshot(FrozenModel):
    """Signals and size metadata for one color-specific network."""

    network_id: int = Field(gt=0)
    color: CircuitWireColor
    connected_circuit_count: int = Field(ge=0)
    signals: tuple[CircuitSignalSnapshot, ...] = ()
    signals_truncated: bool = False

    @field_validator("signals", mode="before")
    @classmethod
    def normalize_empty_signals(cls, value: object) -> object:
        return () if value == {} else value

    @model_validator(mode="after")
    def validate_signals(self) -> "CircuitNetworkSnapshot":
        keys = {(signal.type, signal.name, signal.quality) for signal in self.signals}
        if len(keys) != len(self.signals):
            raise ValueError("circuit signals must be unique within a network")
        return self


class CircuitEnvironmentSnapshot(FrozenModel):
    """Bounded circuit topology contained in a player environment export."""

    networks: tuple[CircuitNetworkSnapshot, ...] = ()
    connections: tuple[CircuitWireConnection, ...] = ()
    network_limit: int = Field(default=256, gt=0)
    connection_limit: int = Field(default=512, gt=0)
    signal_limit: int = Field(default=128, gt=0)
    networks_truncated: bool = False
    connections_truncated: bool = False

    @field_validator("networks", "connections", mode="before")
    @classmethod
    def normalize_empty_arrays(cls, value: object) -> object:
        return () if value == {} else value

    @model_validator(mode="after")
    def validate_bounds_and_identity(self) -> "CircuitEnvironmentSnapshot":
        if len(self.networks) > self.network_limit:
            raise ValueError("circuit network result exceeds the declared limit")
        if len(self.connections) > self.connection_limit:
            raise ValueError("circuit connection result exceeds the declared limit")
        network_keys = {
            (network.color, network.network_id) for network in self.networks
        }
        if len(network_keys) != len(self.networks):
            raise ValueError("circuit color and network id pairs must be unique")
        if any(len(network.signals) > self.signal_limit for network in self.networks):
            raise ValueError("circuit signal result exceeds the declared limit")
        return self


ENTITY_DETAIL_FIELDS = frozenset(
    {"direction", "force", "status_code", "health", "max_health", "recipe"}
)


class EnvironmentScope(FrozenModel):
    surface_name: str = Field(min_length=1)
    center: MapPosition
    radius: float = Field(gt=0)
    entity_limit: int = Field(gt=0)
    resource_limit: int = Field(gt=0)
    entity_fields: tuple[str, ...] = tuple(sorted(ENTITY_DETAIL_FIELDS))

    @model_validator(mode="after")
    def validate_fields(self) -> "EnvironmentScope":
        unknown = set(self.entity_fields) - ENTITY_DETAIL_FIELDS
        if unknown:
            raise ValueError(f"unsupported entity fields: {sorted(unknown)}")
        selected = set(self.entity_fields)
        if ("health" in selected) != ("max_health" in selected):
            raise ValueError("health and max_health must be selected together")
        return self


class ObservationCompleteness(FrozenModel):
    entities_truncated: bool = False
    resources_truncated: bool = False


class PlayerEnvironmentObservation(FrozenModel):
    """Read-only character inventory and bounded nearby-world observation."""

    kind: Literal["player-environment"] = "player-environment"
    observed_at_tick: int = Field(ge=0)
    revision: int = Field(ge=1)
    player: PlayerIdentity
    time: TimeCoordinate
    space: SpaceCoordinate
    inventory: InventorySnapshot
    scope: EnvironmentScope
    entities: tuple[EntitySnapshot, ...] = ()
    resources: tuple[ResourceSnapshot, ...] = ()
    circuit: CircuitEnvironmentSnapshot = CircuitEnvironmentSnapshot()
    completeness: ObservationCompleteness = ObservationCompleteness()

    @field_validator("entities", "resources", mode="before")
    @classmethod
    def normalize_empty_arrays(cls, value: object) -> object:
        return () if value == {} else value

    @model_validator(mode="after")
    def validate_consistency(self) -> "PlayerEnvironmentObservation":
        if self.observed_at_tick != self.time.tick:
            raise ValueError("observed_at_tick must match time.tick")
        if self.scope.surface_name != self.space.surface_name:
            raise ValueError("environment scope must use the player surface")
        if self.scope.center != self.space.position:
            raise ValueError("environment scope must be centered on the player")
        if len(self.entities) > self.scope.entity_limit:
            raise ValueError("entity result exceeds the declared limit")
        if len(self.resources) > self.scope.resource_limit:
            raise ValueError("resource result exceeds the declared limit")
        return self


class PlayerEnvironmentResponse(FrozenModel):
    protocol_version: str = Field(min_length=1)
    ok: bool
    observed_at_tick: int = Field(ge=0)
    data: PlayerEnvironmentObservation | None = None
    error: BridgeErrorDetail | None = None

    @model_validator(mode="after")
    def validate_result_shape(self) -> "PlayerEnvironmentResponse":
        if self.ok and (self.data is None or self.error is not None):
            raise ValueError("successful response must contain data and no error")
        if not self.ok and (self.error is None or self.data is not None):
            raise ValueError("failed response must contain an error and no data")
        if (
            self.data is not None
            and self.data.observed_at_tick != self.observed_at_tick
        ):
            raise ValueError("response and observation ticks must match")
        return self


class FreshnessState(StrEnum):
    FRESH = "fresh"
    STALE = "stale"


class Freshness(FrozenModel):
    observed_at_tick: int = Field(ge=0)
    evaluated_at_tick: int = Field(ge=0)
    age_ticks: int = Field(ge=0)
    max_age_ticks: int = Field(ge=0)
    state: FreshnessState

    @model_validator(mode="after")
    def validate_age(self) -> "Freshness":
        expected = self.evaluated_at_tick - self.observed_at_tick
        if expected < 0 or self.age_ticks != expected:
            raise ValueError("freshness age must match evaluated minus observed tick")
        expected_state = (
            FreshnessState.FRESH
            if self.age_ticks <= self.max_age_ticks
            else FreshnessState.STALE
        )
        if self.state is not expected_state:
            raise ValueError("freshness state does not match age")
        return self


class UnknownReason(StrEnum):
    NOT_OBSERVED = "not_observed"
    NOT_AVAILABLE = "not_available"
    TRUNCATED = "truncated"
    STALE = "stale"
    CONFLICT = "conflict"


class UnknownFact(FrozenModel):
    path: str = Field(min_length=1)
    reason: UnknownReason
    message: str = Field(min_length=1)
    source_id: str | None = None


class ContextSource(FrozenModel):
    id: str = Field(min_length=1)
    tool: str = Field(min_length=1)
    observed_at_tick: int = Field(ge=0)
    world_revision: int = Field(ge=1)
    scope: EnvironmentScope
    direct_observation: bool = True


class PlayerContext(FrozenModel):
    identity: PlayerIdentity
    time: TimeCoordinate
    space: SpaceCoordinate
    inventory: InventorySnapshot | None


class GameContext(FrozenModel):
    """Task-scoped facts that are safe for planning or LLM explanation."""

    observed_at_tick: int = Field(ge=0)
    world_revision: int = Field(ge=0)
    request_scope: str = Field(min_length=1)
    player: PlayerContext
    nearby_entities: tuple[EntitySnapshot, ...] = ()
    nearby_resources: tuple[ResourceSnapshot, ...] = ()
    circuit_networks: CircuitEnvironmentSnapshot = CircuitEnvironmentSnapshot()
    sources: tuple[ContextSource, ...] = Field(min_length=1)
    freshness: dict[str, Freshness] = Field(default_factory=dict)
    unknowns: tuple[UnknownFact, ...] = ()

    @property
    def is_complete(self) -> bool:
        return not self.unknowns


class GameContextBuilder:
    """Normalize one direct observation and preserve uncertainty explicitly."""

    SUPPORTED_FIELDS = frozenset(
        {"player", "inventory", "entities", "resources", "circuit"}
    )

    def __init__(self, *, max_age_ticks: int = 600) -> None:
        if max_age_ticks < 0:
            raise ValueError("max_age_ticks cannot be negative")
        self.max_age_ticks = max_age_ticks

    def build(
        self,
        observation: PlayerEnvironmentObservation,
        *,
        request_scope: str = "character-environment",
        requested_fields: tuple[str, ...] = (
            "player",
            "inventory",
            "entities",
            "resources",
            "circuit",
        ),
        current_tick: int | None = None,
    ) -> GameContext:
        unknown_fields = set(requested_fields) - self.SUPPORTED_FIELDS
        if unknown_fields:
            raise ValueError(f"unsupported context fields: {sorted(unknown_fields)}")
        evaluated_tick = (
            observation.observed_at_tick if current_tick is None else current_tick
        )
        if evaluated_tick < observation.observed_at_tick:
            raise ValueError("current_tick cannot predate the observation")

        source_id = f"player-environment:{observation.revision}"
        source = ContextSource(
            id=source_id,
            tool="observe_player_environment",
            observed_at_tick=observation.observed_at_tick,
            world_revision=observation.revision,
            scope=observation.scope,
        )
        age = evaluated_tick - observation.observed_at_tick
        state = (
            FreshnessState.FRESH if age <= self.max_age_ticks else FreshnessState.STALE
        )
        freshness_value = Freshness(
            observed_at_tick=observation.observed_at_tick,
            evaluated_at_tick=evaluated_tick,
            age_ticks=age,
            max_age_ticks=self.max_age_ticks,
            state=state,
        )
        freshness = {field: freshness_value for field in requested_fields}
        unknowns: list[UnknownFact] = []
        if state is FreshnessState.STALE:
            for field in requested_fields:
                unknowns.append(
                    UnknownFact(
                        path=field,
                        reason=UnknownReason.STALE,
                        message=f"{field} was observed {age} ticks ago",
                        source_id=source_id,
                    )
                )
        if "inventory" in requested_fields and not observation.inventory.available:
            unknowns.append(
                UnknownFact(
                    path="player.inventory",
                    reason=UnknownReason.NOT_AVAILABLE,
                    message="the player has no readable main inventory",
                    source_id=source_id,
                )
            )
        if (
            "entities" in requested_fields
            and observation.completeness.entities_truncated
        ):
            unknowns.append(
                UnknownFact(
                    path="nearby_entities",
                    reason=UnknownReason.TRUNCATED,
                    message="nearby entities exceeded the observation limit",
                    source_id=source_id,
                )
            )
        if (
            "resources" in requested_fields
            and observation.completeness.resources_truncated
        ):
            unknowns.append(
                UnknownFact(
                    path="nearby_resources",
                    reason=UnknownReason.TRUNCATED,
                    message="nearby resources exceeded the observation limit",
                    source_id=source_id,
                )
            )
        if "circuit" in requested_fields:
            if observation.circuit.networks_truncated:
                unknowns.append(
                    UnknownFact(
                        path="circuit_networks.networks",
                        reason=UnknownReason.TRUNCATED,
                        message="circuit networks exceeded the observation limit",
                        source_id=source_id,
                    )
                )
            if observation.circuit.connections_truncated:
                unknowns.append(
                    UnknownFact(
                        path="circuit_networks.connections",
                        reason=UnknownReason.TRUNCATED,
                        message="circuit connections exceeded the observation limit",
                        source_id=source_id,
                    )
                )
            if any(
                network.signals_truncated for network in observation.circuit.networks
            ):
                unknowns.append(
                    UnknownFact(
                        path="circuit_networks.signals",
                        reason=UnknownReason.TRUNCATED,
                        message="one or more circuit signal sets exceeded the observation limit",
                        source_id=source_id,
                    )
                )

        return GameContext(
            observed_at_tick=observation.observed_at_tick,
            world_revision=observation.revision,
            request_scope=request_scope,
            player=PlayerContext(
                identity=observation.player,
                time=observation.time,
                space=observation.space,
                inventory=(
                    observation.inventory if "inventory" in requested_fields else None
                ),
            ),
            nearby_entities=(
                observation.entities if "entities" in requested_fields else ()
            ),
            nearby_resources=(
                observation.resources if "resources" in requested_fields else ()
            ),
            circuit_networks=(
                observation.circuit
                if "circuit" in requested_fields
                else CircuitEnvironmentSnapshot()
            ),
            sources=(source,),
            freshness=freshness,
            unknowns=tuple(unknowns),
        )

    def reconcile(
        self,
        previous: GameContext,
        observation: PlayerEnvironmentObservation,
        *,
        request_scope: str | None = None,
        current_tick: int | None = None,
    ) -> GameContext:
        """Merge revisions without treating normal later-tick changes as conflicts."""
        candidate = self.build(
            observation,
            request_scope=request_scope or previous.request_scope,
            current_tick=current_tick,
        )
        if candidate.world_revision > previous.world_revision:
            return candidate
        if candidate.world_revision < previous.world_revision:
            conflict = UnknownFact(
                path="world_revision",
                reason=UnknownReason.CONFLICT,
                message=(
                    f"ignored observation revision {candidate.world_revision}; "
                    f"current context is revision {previous.world_revision}"
                ),
                source_id=candidate.sources[0].id,
            )
            return previous.model_copy(
                update={"unknowns": (*previous.unknowns, conflict)}
            )

        conflicts: list[UnknownFact] = []
        comparisons = (
            ("player.identity", previous.player.identity, candidate.player.identity),
            ("player.space", previous.player.space, candidate.player.space),
            (
                "player.inventory",
                previous.player.inventory,
                candidate.player.inventory,
            ),
            (
                "nearby_entities",
                previous.nearby_entities,
                candidate.nearby_entities,
            ),
            (
                "nearby_resources",
                previous.nearby_resources,
                candidate.nearby_resources,
            ),
            (
                "circuit_networks",
                previous.circuit_networks,
                candidate.circuit_networks,
            ),
        )
        for path, old_value, new_value in comparisons:
            if old_value != new_value:
                conflicts.append(
                    UnknownFact(
                        path=path,
                        reason=UnknownReason.CONFLICT,
                        message=(
                            f"two direct observations disagree at revision "
                            f"{candidate.world_revision}"
                        ),
                        source_id=candidate.sources[0].id,
                    )
                )
        if not conflicts:
            return candidate
        return candidate.model_copy(
            update={"unknowns": (*candidate.unknowns, *conflicts)}
        )
