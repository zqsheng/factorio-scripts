"""Extension contracts for bridges, planners, goals, and skills."""

from __future__ import annotations

from typing import Protocol

from .models import (
    Goal,
    Plan,
    SkillContext,
    SkillResult,
    WorldObservation,
)


class GameBridge(Protocol):
    """Minimal game interface required by the orchestration loop."""

    def observe(self) -> WorldObservation:
        """Return a new compact world observation."""

    def wait(self, ticks: int) -> None:
        """Advance or wait for game time without inventing a world mutation."""


class Planner(Protocol):
    """Create a structured plan using the latest observed world state."""

    def create_plan(
        self,
        *,
        goal: Goal,
        observation: WorldObservation,
        previous_plan: Plan | None,
        last_result: SkillResult | None,
    ) -> Plan:
        """Return a non-empty plan containing only registered skill names."""


class GoalEvaluator(Protocol):
    """Evaluate the real goal condition independently from the planner."""

    def is_satisfied(self, goal: Goal, observation: WorldObservation) -> bool:
        """Return whether the user-visible goal is actually complete."""


class Skill(Protocol):
    """A deterministic, reusable operation selected by a plan step."""

    name: str

    def execute(self, bridge: GameBridge, context: SkillContext) -> SkillResult:
        """Perform the skill or request a graph-level control-flow outcome."""

    def verify(
        self,
        observation: WorldObservation,
        result: SkillResult,
        context: SkillContext,
    ) -> bool:
        """Validate success using a fresh post-action observation."""


class SkillRegistry:
    """Explicit allowlist of skills visible to the main loop."""

    def __init__(self, skills: list[Skill] | tuple[Skill, ...] = ()) -> None:
        self._skills: dict[str, Skill] = {}
        for skill in skills:
            self.register(skill)

    def register(self, skill: Skill) -> None:
        if not skill.name:
            raise ValueError("skill name cannot be empty")
        if skill.name in self._skills:
            raise ValueError(f"skill already registered: {skill.name}")
        self._skills[skill.name] = skill

    def contains(self, name: str) -> bool:
        return name in self._skills

    def get(self, name: str) -> Skill:
        try:
            return self._skills[name]
        except KeyError as exc:
            raise KeyError(f"skill is not registered: {name}") from exc

    @property
    def names(self) -> tuple[str, ...]:
        return tuple(sorted(self._skills))
