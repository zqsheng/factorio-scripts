"""Typed belt-routing models ported from the layout-optimizer project.

Belt tier properties are game data (PrototypeData.belt_tiers) resolved through
configure_belt_tiers(); entities are generic Building footprints.
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import Literal

from pydantic import Field, model_validator

from ..models import FrozenModel
from ..production.models import BeltTierSpec, PlayerPreferences

Point = tuple[int, int]


# Belt tiers are game data (PrototypeData.belt_tiers), not hardcoded values.
# The models below resolve tier properties through this registry, populated by
# configure_belt_tiers() whenever game data is loaded.
_belt_tiers: dict[str, BeltTierSpec] = {}


def configure_belt_tiers(tiers: Mapping[str, BeltTierSpec]) -> None:
    global _belt_tiers
    _belt_tiers = dict(tiers)


def belt_tier(tier: str) -> BeltTierSpec:
    spec = _belt_tiers.get(tier)
    if spec is None:
        available = ", ".join(sorted(_belt_tiers)) or "none loaded"
        raise ValueError(f"unknown belt tier {tier!r} (loaded tiers: {available})")
    return spec


class FlowSegment(FrozenModel):
    """One contiguous run of belt, underground belt, or pipe of a single tier."""

    path: tuple[Point, ...] = Field(min_length=1)
    mode: Literal["belt", "underground", "pipe"] = "belt"
    tier: str = "yellow"

    @model_validator(mode="after")
    def validate_path(self) -> "FlowSegment":
        for (ax, ay), (bx, by) in zip(self.path, self.path[1:]):
            if abs(ax - bx) + abs(ay - by) != 1:
                raise ValueError("segment path must move between adjacent tiles")
        if self.mode == "underground":
            max_distance = belt_tier(self.tier).underground_max_distance
            if self.length > max_distance:
                raise ValueError(
                    f"underground segment length {self.length} exceeds tier "
                    f"maximum {max_distance}"
                )
        return self

    @property
    def length(self) -> int:
        return max(0, len(self.path) - 1)

    @property
    def medium_family(self) -> Literal["item", "fluid"]:
        return "fluid" if self.mode == "pipe" else "item"

    @property
    def speed(self) -> float:
        """Item throughput for belt/underground; pipes have no constant speed."""
        if self.mode == "pipe":
            raise ValueError(
                "pipe throughput decays with run length; "
                "it is not a constant per segment"
            )
        return belt_tier(self.tier).throughput_items_per_second

    @property
    def travel_time(self) -> float:
        return self.length / self.speed

    @property
    def segment_cost(self) -> float:
        return float(self.length)

    @property
    def resolved_direction(self) -> Point | None:
        if len(self.path) >= 2:
            (ax, ay), (bx, by) = self.path[0], self.path[1]
            return (bx - ax, by - ay)
        return None


class FlowPath(FrozenModel):
    """A routed line composed of segments of one medium (items or fluids)."""

    source: Point
    target: Point
    turn_penalty: float = 2.0
    segments: tuple[FlowSegment, ...] = Field(min_length=1)

    @model_validator(mode="after")
    def validate_single_medium(self) -> "FlowPath":
        families = {segment.medium_family for segment in self.segments}
        if len(families) > 1:
            raise ValueError(
                "a flow path cannot mix item and fluid segments"
            )
        if self.is_loop and self.length < 4:
            raise ValueError(
                "closed flow loops must span at least 4 tiles"
            )
        return self

    @classmethod
    def from_path(
        cls,
        source: Point,
        target: Point,
        path: list[Point] | tuple[Point, ...],
        *,
        tier: str = "yellow",
        turn_penalty: float = 2.0,
    ) -> "FlowPath":
        return cls(
            source=source,
            target=target,
            turn_penalty=turn_penalty,
            segments=(
                FlowSegment(
                    path=tuple(path),
                    mode="belt",
                    tier=tier,
                ),
            ),
        )

    @property
    def medium_family(self) -> Literal["item", "fluid"]:
        return self.segments[0].medium_family

    @property
    def full_path(self) -> tuple[Point, ...]:
        points: list[Point] = []
        for segment in self.segments:
            if not points:
                points.extend(segment.path)
            else:
                points.extend(segment.path[1:])
        return tuple(points)

    @property
    def is_loop(self) -> bool:
        points = self.full_path
        return len(points) >= 2 and points[0] == points[-1]

    @property
    def length(self) -> int:
        return sum(segment.length for segment in self.segments)

    @property
    def turns(self) -> int:
        points = self.full_path
        directions = [
            (second[0] - first[0], second[1] - first[1])
            for first, second in zip(points, points[1:])
        ]
        if not directions:
            return 0
        if self.is_loop:
            # a closed ring counts the wrap-around corner too
            return sum(
                1
                for index in range(len(directions))
                if directions[index] != directions[(index + 1) % len(directions)]
            )
        return sum(
            1
            for first, second in zip(directions, directions[1:])
            if first != second
        )

    @property
    def travel_time(self) -> float:
        return sum(segment.travel_time for segment in self.segments)

    @property
    def capacity(self) -> float | None:
        """Item throughput for item paths; None for fluid paths."""
        if self.medium_family == "fluid":
            return None
        return min(segment.speed for segment in self.segments)

    @property
    def cost(self) -> float:
        return sum(segment.segment_cost for segment in self.segments) + (
            self.turn_penalty * float(self.turns)
        )

    def describe(self) -> str:
        capacity = (
            f"{self.capacity:.1f}" if self.capacity is not None else "n/a"
        )
        return (
            f"FlowPath({self.source} -> {self.target}, length={self.length}, "
            f"turns={self.turns}, travel_time={self.travel_time:.2f}s, "
            f"capacity={capacity}, cost={self.cost:.1f})"
        )


class Link(FrozenModel):
    source: Point
    target: Point
    name: str = ""
    tier: str = "yellow"


class LayoutValidationResult(FrozenModel):
    """Deterministic QA verdict for a generated layout (analytic level)."""

    level: Literal["analytic"] = "analytic"
    valid: bool
    checks: dict[str, bool]
    messages: tuple[str, ...] = ()


class FlowNetwork(FrozenModel):
    """A routed network of item/fluid lines plus its connection elements."""

    paths: tuple[FlowPath, ...] = ()
    inserters: tuple["Inserter", ...] = ()
    junctions: tuple["FlowJunction", ...] = ()

    @property
    def total_length(self) -> int:
        return sum(path.length for path in self.paths)

    @property
    def total_turns(self) -> int:
        return sum(path.turns for path in self.paths)

    @property
    def average_travel_time(self) -> float:
        if not self.paths:
            return 0.0
        return sum(path.travel_time for path in self.paths) / len(self.paths)

    @property
    def bottleneck_capacity(self) -> float | None:
        capacities = [
            path.capacity for path in self.paths if path.capacity is not None
        ]
        if not capacities:
            return None
        return min(capacities)

    @property
    def total_cost(self) -> float:
        return sum(path.cost for path in self.paths)

    def _junction_feeder_capacity(self, junction: "FlowJunction") -> float | None:
        """Conservative item capacity arriving at the junction input ports."""
        feeder_capacities = [
            path.capacity
            for path in self.paths
            if path.capacity is not None and path.target in junction.inputs
        ]
        if not feeder_capacities:
            return None
        return min(feeder_capacities)

    def junction_output_capacity(
        self, junction: "FlowJunction", output_index: int
    ) -> float | None:
        """Item capacity available at one output port of a junction.

        Returns None when nothing feeds the junction, or (priority mode) when
        the remainder after the priority output cannot be determined yet.
        """
        if junction not in self.junctions:
            raise ValueError("junction is not part of this network")
        if not 0 <= output_index < len(junction.outputs):
            raise ValueError(f"output index {output_index} out of range")
        incoming = self._junction_feeder_capacity(junction)
        if incoming is None:
            return None
        if junction.split_mode == "balanced":
            return incoming / len(junction.outputs)
        if junction.priority_output_index == output_index:
            return incoming
        return None

    def summary(self) -> str:
        bottleneck = (
            f"{self.bottleneck_capacity:.1f}"
            if self.bottleneck_capacity is not None
            else "n/a"
        )
        return (
            f"FlowNetwork(total_length={self.total_length}, total_turns={self.total_turns}, "
            f"avg_travel_time={self.average_travel_time:.2f}s, "
            f"bottleneck_capacity={bottleneck}, "
            f"total_cost={self.total_cost:.1f})"
        )


class Building(FrozenModel):
    """A placed building footprint reserved on the routing grid.

    Buildings are geometry only here — prototype properties (speed, slots,
    power) come from the exported game data, not from per-entity classes.
    """

    name: str = ""
    position: Point
    dimensions: tuple[int, int]

    @model_validator(mode="after")
    def validate_dimensions(self) -> "Building":
        width, height = self.dimensions
        if width < 1 or height < 1:
            raise ValueError("building dimensions must be positive")
        return self

    def footprint(self) -> list[Point]:
        """Tiles occupied by this building; `position` is the top-left corner."""
        width, height = self.dimensions
        x0, y0 = self.position
        return [(x0 + dx, y0 + dy) for dx in range(width) for dy in range(height)]


class Inserter(FrozenModel):
    """A placed inserter picking up at `source` and dropping at `target`.

    The inserter tile sits exactly between source and target: adjacent tiles
    (span 2) for a standard inserter, or span 4 for a long-handed inserter.
    Throughput comes from the exported game data, not from this model.
    """

    name: str = ""
    position: Point
    source: Point
    target: Point

    @model_validator(mode="after")
    def validate_alignment(self) -> "Inserter":
        if (
            self.source[0] + self.target[0] != 2 * self.position[0]
            or self.source[1] + self.target[1] != 2 * self.position[1]
        ):
            raise ValueError("inserter position must be the midpoint of source and target")
        span = abs(self.source[0] - self.target[0]) + abs(
            self.source[1] - self.target[1]
        )
        if span not in (2, 4):
            raise ValueError(
                f"inserter reach must span 2 (standard) or 4 (long-handed) tiles, "
                f"got {span}"
            )
        return self


class FlowJunction(FrozenModel):
    """A splitter or merger joining belt lines (up to 2 inputs, 2 outputs).

    Footprint dimensions come from the exported game data; ports are the belt
    tiles feeding into and leaving the junction. Balanced mode divides the
    incoming capacity evenly across outputs; priority mode gives the priority
    output everything first and leaves the remainder undetermined until the
    downstream consumption is known.
    """

    name: str = ""
    position: Point
    dimensions: tuple[int, int]
    inputs: tuple[Point, ...] = ()
    outputs: tuple[Point, ...] = ()
    split_mode: Literal["balanced", "priority"] = "balanced"
    priority_output_index: int | None = None

    @model_validator(mode="after")
    def validate_ports(self) -> "FlowJunction":
        width, height = self.dimensions
        if width < 1 or height < 1:
            raise ValueError("junction dimensions must be positive")
        if not 1 <= len(self.inputs) <= 2:
            raise ValueError(f"junction must have 1 or 2 inputs, got {len(self.inputs)}")
        if not 1 <= len(self.outputs) <= 2:
            raise ValueError(
                f"junction must have 1 or 2 outputs, got {len(self.outputs)}"
            )
        if self.split_mode == "priority":
            index = self.priority_output_index
            if index is None or not 0 <= index < len(self.outputs):
                raise ValueError(
                    "priority junction requires priority_output_index within outputs"
                )
        elif self.priority_output_index is not None:
            raise ValueError(
                "priority_output_index is only valid with split_mode='priority'"
            )
        return self

    def footprint(self) -> list[Point]:
        width, height = self.dimensions
        x0, y0 = self.position
        return [(x0 + dx, y0 + dy) for dx in range(width) for dy in range(height)]
