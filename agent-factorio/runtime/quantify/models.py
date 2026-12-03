"""Typed models for the Helmod-style production quantification module."""

from __future__ import annotations

from typing import Literal

from pydantic import Field, model_validator

from ..models import FrozenModel


class MachineSpec(FrozenModel):
    """One crafting machine exported from Factorio prototypes."""

    name: str
    categories: tuple[str, ...] = ()
    crafting_speed: float = Field(gt=0)
    energy_kw: float = Field(ge=0)
    module_slots: int = Field(default=0, ge=0)
    width: int | None = Field(default=None, gt=0)
    height: int | None = Field(default=None, gt=0)

    @property
    def footprint(self) -> tuple[int, int] | None:
        if self.width is None or self.height is None:
            return None
        return (self.width, self.height)


class BuildingSpec(FrozenModel):
    """One non-crafting building (e.g. labs) exported from Factorio prototypes."""

    name: str
    width: int = Field(gt=0)
    height: int = Field(gt=0)
    module_slots: int = Field(default=0, ge=0)


ITEMS_PER_BELT_TILE = 8  # game constant: 4 items per lane, 2 lanes per tile


class BeltTierSpec(FrozenModel):
    """One belt tier exported from Factorio prototypes.

    `speed` is the raw prototype tiles/second; item throughput is derived.
    The relative underground cost is a modeling weight and lives in the
    layout model, not here — the game has no prices.
    """

    name: str
    speed: float = Field(gt=0)
    underground_max_distance: int = Field(gt=0)

    @property
    def throughput_items_per_second(self) -> float:
        return self.speed * ITEMS_PER_BELT_TILE


class PlayerPreferences(FrozenModel):
    """玩家倾向:preferred entities shared by quantification and layout.

    `machine` applies globally at quantification time — every recipe whose
    category the machine can craft uses it, so machine counts are recomputed
    for the preferred crafting speed — unless a per-recipe
    `machine_choices` entry overrides it. `belt_tier` selects the belt used
    for transport sizing; `inserter` + `inserter_throughput_items_per_second`
    size the inserter count per machine (throughput is player-declared: the
    runtime API does not expose a reliable inserter items/s).
    """

    machine: str | None = None
    inserter: str | None = None
    belt_tier: str = "yellow"
    inserter_throughput_items_per_second: float | None = Field(default=None, gt=0)


class RecipeSpec(FrozenModel):
    """One recipe exported from Factorio prototypes."""

    name: str
    category: str = "crafting"
    time_seconds: float = Field(gt=0)
    ingredients: dict[str, float]
    products: dict[str, float]
    hidden: bool = False

    @model_validator(mode="after")
    def validate_non_empty(self) -> "RecipeSpec":
        if not self.ingredients:
            raise ValueError("recipe ingredients cannot be empty")
        if not self.products:
            raise ValueError("recipe products cannot be empty")
        return self


class RecipeResolution(FrozenModel):
    """Recorded recipe choice when several recipes produce the same item."""

    item: str
    recipe: str
    reason: Literal["explicit", "default"]
    alternatives: tuple[str, ...] = ()


class UnresolvedItem(FrozenModel):
    """An honestly reported gap: never invented away."""

    item: str
    reason: Literal["no_recipe", "cycle", "blocked", "supply_shortfall"]
    detail: str


class FlowEdge(FrozenModel):
    """One rated material flow between planner groups."""

    item: str
    rate_per_second: float
    from_group: str  # machine group | boundary port | bus
    to_group: str


class TransportSizing(FrozenModel):
    """Belt/inserter quantities quantified from one rated flow edge."""

    item: str
    rate_per_second: float
    from_group: str
    to_group: str
    belt_tier: str
    belt_lanes: int
    belt_utilization: float
    belt_alternatives: dict[str, int]  # every exported tier -> lanes needed
    inserter_name: str | None = None
    inserters_per_machine: int | None = None
    inserter_count: int | None = None


class ProductionRequest(FrozenModel):
    outputs: dict[str, float]
    available_inputs: dict[str, float] = Field(default_factory=dict)
    recipe_choices: dict[str, str] = Field(default_factory=dict)
    machine_choices: dict[str, str] = Field(default_factory=dict)
    preferences: PlayerPreferences = Field(default_factory=PlayerPreferences)

    @model_validator(mode="after")
    def validate_request(self) -> "ProductionRequest":
        for item, rate in self.outputs.items():
            if rate <= 0:
                raise ValueError(f"output rate must be positive: {item}")
        for item, rate in self.available_inputs.items():
            if rate < 0:
                raise ValueError(f"input rate cannot be negative: {item}")
        overlap = sorted(set(self.outputs) & set(self.available_inputs))
        if overlap:
            raise ValueError(
                f"items declared as both output and external input: {overlap}"
            )
        return self


class ProductionLine(FrozenModel):
    """One recipe line: machine, counts, and rated in/out flows."""

    item: str
    recipe: str
    machine: str
    machine_count: int
    exact_machine_count: float
    target_rate: float
    inputs: dict[str, float]
    outputs: dict[str, float]
    resolution: RecipeResolution | None = None


class ProductionPlan(FrozenModel):
    lines: tuple[ProductionLine, ...] = ()
    flows: tuple[FlowEdge, ...] = ()
    raw_inputs: dict[str, float] = Field(default_factory=dict)
    net_outputs: dict[str, float] = Field(default_factory=dict)
    total_energy_kw: float = 0.0
    unresolved: tuple[UnresolvedItem, ...] = ()
    outputs_status: dict[str, str] = Field(default_factory=dict)
    assumptions: tuple[str, ...] = ()

    @property
    def valid(self) -> bool:
        return not self.unresolved and all(
            status == "guaranteed" for status in self.outputs_status.values()
        )
