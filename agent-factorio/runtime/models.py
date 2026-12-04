"""Typed state shared by the context-aware Factorio agent graph."""

from __future__ import annotations

import operator
from enum import StrEnum
from typing import Annotated, Any, TypedDict

from pydantic import BaseModel, ConfigDict, Field, model_validator


class FrozenModel(BaseModel):
    """Base model for checkpoint-safe immutable runtime values."""

    model_config = ConfigDict(frozen=True, extra="forbid")


class Goal(FrozenModel):
    """A user-visible objective evaluated against world observations."""

    id: str = Field(min_length=1)
    description: str = Field(min_length=1)
    success_criteria: dict[str, Any] = Field(default_factory=dict)


class PlanStep(FrozenModel):
    """One registered skill invocation in a plan."""

    id: str = Field(min_length=1)
    skill: str = Field(min_length=1)
    arguments: dict[str, Any] = Field(default_factory=dict)
    success_conditions: tuple[str, ...] = ()


class Plan(FrozenModel):
    """An ordered plan whose progress can be checkpointed."""

    id: str = Field(min_length=1)
    goal_id: str = Field(min_length=1)
    steps: tuple[PlanStep, ...]
    current_index: int = Field(default=0, ge=0)

    @model_validator(mode="after")
    def validate_current_index(self) -> "Plan":
        if self.current_index > len(self.steps):
            raise ValueError("current_index cannot be greater than the step count")
        return self

    @property
    def is_complete(self) -> bool:
        return self.current_index >= len(self.steps)

    @property
    def current_step(self) -> PlanStep | None:
        if self.is_complete:
            return None
        return self.steps[self.current_index]

    def advance(self) -> "Plan":
        if self.is_complete:
            return self
        return self.model_copy(update={"current_index": self.current_index + 1})


class WorldObservation(FrozenModel):
    """A compact, task-oriented snapshot returned by the game bridge."""

    tick: int = Field(ge=0)
    revision: int = Field(ge=0)
    inventory: dict[str, int] = Field(default_factory=dict)
    production: dict[str, float] = Field(default_factory=dict)
    facts: dict[str, Any] = Field(default_factory=dict)


class TimeCoordinate(FrozenModel):
    """Factorio's deterministic simulation-time coordinate."""

    tick: int = Field(ge=0)
    ticks_per_second: int = Field(default=60, gt=0)


class MapPosition(FrozenModel):
    """A two-dimensional position in Factorio tile coordinates."""

    x: float
    y: float


class SpaceCoordinate(FrozenModel):
    """A map position qualified by its Factorio surface."""

    coordinate_system: str = "factorio-map-position"
    surface_name: str = Field(min_length=1)
    surface_index: int = Field(gt=0)
    position: MapPosition


class PlayerIdentity(FrozenModel):
    """Identity and connection state of the observed player."""

    index: int = Field(gt=0)
    # Factorio's headless test player legitimately has an empty display name.
    name: str
    connected: bool
    character_present: bool


class PlayerSpacetimeObservation(FrozenModel):
    """A read-only observation of a character's time and space coordinates."""

    kind: str = "player-spacetime"
    observed_at_tick: int = Field(ge=0)
    player: PlayerIdentity
    time: TimeCoordinate
    space: SpaceCoordinate

    @model_validator(mode="after")
    def validate_tick_consistency(self) -> "PlayerSpacetimeObservation":
        if self.observed_at_tick != self.time.tick:
            raise ValueError("observed_at_tick must match time.tick")
        return self


class BridgeErrorDetail(FrozenModel):
    """Stable error returned by the Factorio bridge mod."""

    code: str = Field(min_length=1)
    message: str = Field(min_length=1)


class PlayerSpacetimeResponse(FrozenModel):
    """Wire response for the player spacetime observation command."""

    protocol_version: str = Field(min_length=1)
    ok: bool
    observed_at_tick: int = Field(ge=0)
    data: PlayerSpacetimeObservation | None = None
    error: BridgeErrorDetail | None = None

    @model_validator(mode="after")
    def validate_result_shape(self) -> "PlayerSpacetimeResponse":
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


class SkillOutcome(StrEnum):
    """The only control-flow outcomes a skill may return."""

    SUCCESS = "success"
    RETRY = "retry"
    REPLAN = "replan"
    WAIT = "wait"
    APPROVAL_REQUIRED = "approval_required"
    FAILED = "failed"


class SkillResult(FrozenModel):
    """Structured output from a skill execution."""

    outcome: SkillOutcome
    message: str = ""
    data: dict[str, Any] = Field(default_factory=dict)
    error_code: str | None = None
    wait_ticks: int = Field(default=0, ge=0)


class SkillContext(FrozenModel):
    """Stable inputs supplied to a skill by the graph."""

    session_id: str
    goal: Goal
    step: PlanStep
    observation: WorldObservation
    attempt: int = Field(ge=1)
    approved: bool = False


class LoopEvent(FrozenModel):
    """Small append-only audit event emitted at graph boundaries."""

    iteration: int = Field(ge=0)
    node: str
    message: str
    data: dict[str, Any] = Field(default_factory=dict)


class AgentState(TypedDict, total=False):
    """Checkpointed state for the main graph."""

    session_id: str
    goal: Goal
    observation: WorldObservation
    game_context: Any | None
    plan: Plan | None
    previous_plan: Plan | None
    current_step: PlanStep | None
    last_skill_result: SkillResult | None
    approved_step_ids: list[str]

    route: str
    iteration_count: int
    retry_count: int
    replan_count: int
    max_iterations: int
    max_step_retries: int
    max_replans: int

    completed: bool
    terminal_reason: str | None
    events: Annotated[list[LoopEvent], operator.add]
