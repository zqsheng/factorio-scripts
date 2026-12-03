"""Typed belt-routing and lab models ported from the layout-optimizer project."""

from __future__ import annotations

from enum import StrEnum
from typing import Literal

from pydantic import Field

from ..models import FrozenModel

Point = tuple[int, int]


class BeltKind(StrEnum):
    YELLOW = "yellow"
    RED = "red"
    BLUE = "blue"


BELT_SPEED: dict[BeltKind, float] = {
    BeltKind.YELLOW: 15.0,
    BeltKind.RED: 30.0,
    BeltKind.BLUE: 45.0,
}
BELT_COST: dict[BeltKind, int] = {
    BeltKind.YELLOW: 10,
    BeltKind.RED: 20,
    BeltKind.BLUE: 30,
}


class UndergroundBeltKind(StrEnum):
    YELLOW = "yellow"
    RED = "red"
    BLUE = "blue"


UNDERGROUND_SPEED = BELT_SPEED
UNDERGROUND_COST_PER_UNIT = BELT_COST
UNDERGROUND_MAX_DISTANCE: dict[UndergroundBeltKind, int] = {
    UndergroundBeltKind.YELLOW: 4,
    UndergroundBeltKind.RED: 4,
    UndergroundBeltKind.BLUE: 4,
}


class BeltSegment(FrozenModel):
    """Segment of a belt path: either surface belt or underground segment."""

    path: tuple[Point, ...] = Field(min_length=1)
    mode: Literal["belt", "underground"] = "belt"
    belt_kind: BeltKind = BeltKind.YELLOW
    underground_kind: UndergroundBeltKind | None = None
    direction: Point | None = None

    @property
    def length(self) -> int:
        return max(0, len(self.path) - 1)

    @property
    def segment_speed(self) -> float:
        if self.mode == "belt":
            return BELT_SPEED[self.belt_kind]
        if self.underground_kind is None:
            return BELT_SPEED[BeltKind.YELLOW]
        return UNDERGROUND_SPEED[self.underground_kind]

    @property
    def travel_time(self) -> float:
        return self.length / self.segment_speed

    @property
    def segment_cost(self) -> float:
        if self.mode == "belt":
            return float(self.length)
        if self.underground_kind is None:
            return 0.0
        return float(self.length * UNDERGROUND_COST_PER_UNIT[self.underground_kind])

    @property
    def resolved_direction(self) -> Point | None:
        if self.direction is not None:
            return self.direction
        if len(self.path) >= 2:
            (ax, ay), (bx, by) = self.path[0], self.path[1]
            return (bx - ax, by - ay)
        return None


class BeltPath(FrozenModel):
    """A belt path composed of one or more segments."""

    source: Point
    target: Point
    turn_penalty: float = 2.0
    segments: tuple[BeltSegment, ...] = Field(min_length=1)

    @classmethod
    def from_path(
        cls,
        source: Point,
        target: Point,
        path: list[Point] | tuple[Point, ...],
        *,
        belt_kind: BeltKind = BeltKind.YELLOW,
        turn_penalty: float = 2.0,
    ) -> "BeltPath":
        return cls(
            source=source,
            target=target,
            turn_penalty=turn_penalty,
            segments=(
                BeltSegment(
                    path=tuple(path),
                    mode="belt",
                    belt_kind=belt_kind,
                ),
            ),
        )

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
    def length(self) -> int:
        return sum(segment.length for segment in self.segments)

    @property
    def turns(self) -> int:
        points = self.full_path
        if len(points) < 3:
            return 0
        count = 0
        for first, second, third in zip(points, points[1:], points[2:]):
            current_direction = (second[0] - first[0], second[1] - first[1])
            next_direction = (third[0] - second[0], third[1] - second[1])
            if current_direction != next_direction:
                count += 1
        return count

    @property
    def travel_time(self) -> float:
        return sum(segment.travel_time for segment in self.segments)

    @property
    def capacity(self) -> float:
        return min(segment.segment_speed for segment in self.segments)

    @property
    def cost(self) -> float:
        return sum(segment.segment_cost for segment in self.segments) + (
            self.turn_penalty * float(self.turns)
        )

    def describe(self) -> str:
        return (
            f"BeltPath({self.source} -> {self.target}, length={self.length}, "
            f"turns={self.turns}, travel_time={self.travel_time:.2f}s, "
            f"capacity={self.capacity:.1f}, cost={self.cost:.1f})"
        )


class Link(FrozenModel):
    source: Point
    target: Point
    name: str = ""
    belt_kind: BeltKind = BeltKind.YELLOW


class BeltNetwork(FrozenModel):
    paths: tuple[BeltPath, ...] = ()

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
    def bottleneck_capacity(self) -> float:
        if not self.paths:
            return 0.0
        return min(path.capacity for path in self.paths)

    @property
    def total_cost(self) -> float:
        return sum(path.cost for path in self.paths)

    def summary(self) -> str:
        return (
            f"BeltNetwork(total_length={self.total_length}, total_turns={self.total_turns}, "
            f"avg_travel_time={self.average_travel_time:.2f}s, "
            f"bottleneck_capacity={self.bottleneck_capacity:.1f}, "
            f"total_cost={self.total_cost:.1f})"
        )


class UndergroundBelt(FrozenModel):
    position: Point
    belt_kind: UndergroundBeltKind = UndergroundBeltKind.YELLOW
    direction: Point | None = None

    @property
    def cost(self) -> int:
        return UNDERGROUND_COST_PER_UNIT[self.belt_kind]

    @property
    def speed(self) -> float:
        return UNDERGROUND_SPEED[self.belt_kind]

    @property
    def max_distance(self) -> int:
        return UNDERGROUND_MAX_DISTANCE[self.belt_kind]

    def describe(self) -> str:
        return (
            f"UndergroundBelt({self.position}, kind={self.belt_kind}, "
            f"speed={self.speed:.1f}, max_distance={self.max_distance}, cost={self.cost}, "
            f"direction={self.direction})"
        )


class UndergroundBeltPath(FrozenModel):
    source: Point
    target: Point
    path: tuple[Point, ...] = Field(min_length=1)
    belt_kind: UndergroundBeltKind = UndergroundBeltKind.YELLOW

    @property
    def length(self) -> int:
        return max(0, len(self.path) - 1)

    @property
    def total_cost(self) -> int:
        return self.length * UNDERGROUND_COST_PER_UNIT[self.belt_kind]

    @property
    def speed(self) -> float:
        return UNDERGROUND_SPEED[self.belt_kind]

    @property
    def capacity(self) -> float:
        return UNDERGROUND_SPEED[self.belt_kind]

    @property
    def travel_time(self) -> float:
        return self.length / UNDERGROUND_SPEED[self.belt_kind]

    def is_valid_distance(self) -> bool:
        return self.length <= UNDERGROUND_MAX_DISTANCE[self.belt_kind]

    def describe(self) -> str:
        validity = "✓" if self.is_valid_distance() else "✗"
        return (
            f"UndergroundBeltPath({self.source} -> {self.target}, kind={self.belt_kind}, "
            f"length={self.length}/{UNDERGROUND_MAX_DISTANCE[self.belt_kind]} {validity}, "
            f"speed={self.speed:.1f}, capacity={self.capacity:.1f}, "
            f"travel_time={self.travel_time:.2f}s, cost={self.total_cost})"
        )


class UndergroundBeltNetwork(FrozenModel):
    paths: tuple[UndergroundBeltPath, ...] = ()

    @property
    def total_length(self) -> int:
        return sum(path.length for path in self.paths)

    @property
    def total_cost(self) -> int:
        return sum(path.total_cost for path in self.paths)

    @property
    def total_capacity(self) -> float:
        return sum(path.capacity for path in self.paths)

    @property
    def bottleneck_capacity(self) -> float:
        if not self.paths:
            return 0.0
        return min(path.capacity for path in self.paths)

    @property
    def average_travel_time(self) -> float:
        if not self.paths:
            return 0.0
        return sum(path.travel_time for path in self.paths) / len(self.paths)

    @property
    def valid_paths_count(self) -> int:
        return sum(1 for path in self.paths if path.is_valid_distance())

    def summary(self) -> str:
        validity = f"{self.valid_paths_count}/{len(self.paths)}"
        return (
            f"UndergroundBeltNetwork(total_length={self.total_length}, "
            f"valid_paths={validity}, total_cost={self.total_cost}, "
            f"bottleneck_capacity={self.bottleneck_capacity:.1f}, "
            f"avg_travel_time={self.average_travel_time:.2f}s)"
        )


class LabKind(StrEnum):
    STANDARD = "standard"
    BIOLAB = "biolab"


class LabProperties(FrozenModel):
    speed_multiplier: float
    science_drain: float
    energy_consumption_kw: float
    module_slots: int
    cost: int
    dimensions: tuple[int, int]


LAB_PROPERTIES: dict[LabKind, LabProperties] = {
    LabKind.STANDARD: LabProperties(
        speed_multiplier=1.0,
        science_drain=1.0,
        energy_consumption_kw=60.0,
        module_slots=2,
        cost=10,
        dimensions=(2, 2),
    ),
    LabKind.BIOLAB: LabProperties(
        speed_multiplier=2.0,
        science_drain=0.5,
        energy_consumption_kw=300.0,
        module_slots=4,
        cost=100,
        dimensions=(5, 5),
    ),
}


class Lab(FrozenModel):
    position: Point
    lab_kind: LabKind = LabKind.STANDARD
    dimensions: tuple[int, int] | None = None

    @property
    def properties(self) -> LabProperties:
        return LAB_PROPERTIES[self.lab_kind]

    @property
    def resolved_dimensions(self) -> tuple[int, int]:
        if self.dimensions is not None:
            return self.dimensions
        return self.properties.dimensions

    @property
    def cost(self) -> int:
        return self.properties.cost

    @property
    def speed_multiplier(self) -> float:
        return self.properties.speed_multiplier

    @property
    def science_drain(self) -> float:
        return self.properties.science_drain

    @property
    def effective_speed(self) -> float:
        return self.properties.speed_multiplier / self.properties.science_drain

    @property
    def energy_consumption_kw(self) -> float:
        return self.properties.energy_consumption_kw

    @property
    def module_slots(self) -> int:
        return self.properties.module_slots

    def footprint(self) -> list[Point]:
        """Tiles occupied by this lab; `position` is the top-left corner."""
        width, height = self.resolved_dimensions
        x0, y0 = self.position
        return [(x0 + dx, y0 + dy) for dx in range(width) for dy in range(height)]

    def describe(self) -> str:
        return (
            f"Lab({self.position}, kind={self.lab_kind}, "
            f"speed={self.speed_multiplier:.1f}x, drain={self.science_drain:.0%}, "
            f"effective_speed={self.effective_speed:.2f}x, "
            f"power={self.energy_consumption_kw:.0f}kW, "
            f"slots={self.module_slots}, cost={self.cost})"
        )


class LabCluster(FrozenModel):
    labs: tuple[Lab, ...] = ()

    @property
    def lab_count(self) -> int:
        return len(self.labs)

    @property
    def total_cost(self) -> int:
        return sum(lab.cost for lab in self.labs)

    @property
    def total_energy_consumption_kw(self) -> float:
        return sum(lab.energy_consumption_kw for lab in self.labs)

    @property
    def average_speed_multiplier(self) -> float:
        if not self.labs:
            return 0.0
        return sum(lab.speed_multiplier for lab in self.labs) / len(self.labs)

    @property
    def average_science_drain(self) -> float:
        if not self.labs:
            return 0.0
        return sum(lab.science_drain for lab in self.labs) / len(self.labs)

    @property
    def average_effective_speed(self) -> float:
        if not self.labs:
            return 0.0
        return sum(lab.effective_speed for lab in self.labs) / len(self.labs)

    @property
    def total_module_slots(self) -> int:
        return sum(lab.module_slots for lab in self.labs)

    def biolab_count(self) -> int:
        return sum(1 for lab in self.labs if lab.lab_kind is LabKind.BIOLAB)

    def summary(self) -> str:
        return (
            f"LabCluster(labs={self.lab_count}, biolabs={self.biolab_count()}, "
            f"avg_speed={self.average_speed_multiplier:.1f}x, "
            f"avg_effective_speed={self.average_effective_speed:.2f}x, "
            f"total_power={self.total_energy_consumption_kw:.0f}kW, "
            f"total_cost={self.total_cost})"
        )
