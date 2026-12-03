"""Behavior tests for the context-aware agent main loop."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any
from uuid import uuid4

from langgraph.checkpoint.memory import MemorySaver

from runtime import (
    AgentLoop,
    Goal,
    Plan,
    PlanStep,
    SkillContext,
    SkillOutcome,
    SkillRegistry,
    SkillResult,
    WorldObservation,
)


@dataclass
class FakeBridge:
    facts: dict[str, Any] = field(default_factory=dict)
    tick: int = 0
    revision: int = 0
    waited_ticks: int = 0

    def observe(self) -> WorldObservation:
        return WorldObservation(
            tick=self.tick,
            revision=self.revision,
            facts=dict(self.facts),
        )

    def wait(self, ticks: int) -> None:
        self.waited_ticks += ticks
        self.tick += ticks

    def set_fact(self, name: str, value: Any) -> None:
        self.facts[name] = value
        self.tick += 1
        self.revision += 1


class FactGoalEvaluator:
    def is_satisfied(self, goal: Goal, observation: WorldObservation) -> bool:
        key = goal.success_criteria["fact"]
        expected = goal.success_criteria.get("equals", True)
        return observation.facts.get(key) == expected


class SequencePlanner:
    def __init__(self, skill_names: list[str]) -> None:
        self.skill_names = skill_names
        self.calls = 0

    def create_plan(self, *, goal, observation, previous_plan, last_result) -> Plan:
        index = min(self.calls, len(self.skill_names) - 1)
        skill_name = self.skill_names[index]
        self.calls += 1
        return Plan(
            id=f"plan-{self.calls}",
            goal_id=goal.id,
            steps=(PlanStep(id=f"step-{self.calls}", skill=skill_name),),
        )


class SetFactSkill:
    name = "set_fact"

    def execute(self, bridge: FakeBridge, context: SkillContext) -> SkillResult:
        bridge.set_fact("ready", True)
        return SkillResult(outcome=SkillOutcome.SUCCESS)

    def verify(self, observation, result, context) -> bool:
        return observation.facts.get("ready") is True


class RetryThenSetFactSkill:
    name = "retry_then_set_fact"

    def __init__(self) -> None:
        self.calls = 0

    def execute(self, bridge: FakeBridge, context: SkillContext) -> SkillResult:
        self.calls += 1
        if self.calls == 1:
            return SkillResult(outcome=SkillOutcome.RETRY, message="temporary conflict")
        bridge.set_fact("ready", True)
        return SkillResult(outcome=SkillOutcome.SUCCESS)

    def verify(self, observation, result, context) -> bool:
        return observation.facts.get("ready") is True


class ReplanSkill:
    name = "request_replan"

    def execute(self, bridge, context) -> SkillResult:
        return SkillResult(outcome=SkillOutcome.REPLAN, message="route is blocked")

    def verify(self, observation, result, context) -> bool:
        return False


class AlwaysRetrySkill:
    name = "always_retry"

    def __init__(self) -> None:
        self.calls = 0

    def execute(self, bridge, context) -> SkillResult:
        self.calls += 1
        return SkillResult(outcome=SkillOutcome.RETRY, message="still blocked")

    def verify(self, observation, result, context) -> bool:
        return False


class WaitThenSetFactSkill:
    name = "wait_then_set_fact"

    def __init__(self) -> None:
        self.calls = 0

    def execute(self, bridge: FakeBridge, context: SkillContext) -> SkillResult:
        self.calls += 1
        if self.calls == 1:
            return SkillResult(outcome=SkillOutcome.WAIT, wait_ticks=30)
        bridge.set_fact("ready", True)
        return SkillResult(outcome=SkillOutcome.SUCCESS)

    def verify(self, observation, result, context) -> bool:
        return observation.facts.get("ready") is True


class ApprovalSkill:
    name = "approval_skill"

    def execute(self, bridge: FakeBridge, context: SkillContext) -> SkillResult:
        if not context.approved:
            return SkillResult(
                outcome=SkillOutcome.APPROVAL_REQUIRED,
                message="Approve the simulated world change",
            )
        bridge.set_fact("ready", True)
        return SkillResult(outcome=SkillOutcome.SUCCESS)

    def verify(self, observation, result, context) -> bool:
        return observation.facts.get("ready") is True


def make_goal() -> Goal:
    return Goal(
        id="goal-ready",
        description="Make the simulated factory ready",
        success_criteria={"fact": "ready", "equals": True},
    )


def make_loop(bridge, planner, *skills) -> AgentLoop:
    return AgentLoop(
        bridge=bridge,
        planner=planner,
        goal_evaluator=FactGoalEvaluator(),
        skills=SkillRegistry(list(skills)),
        checkpointer=MemorySaver(),
    )


def test_main_loop_completes_after_verified_skill() -> None:
    bridge = FakeBridge()
    planner = SequencePlanner(["set_fact"])
    loop = make_loop(bridge, planner, SetFactSkill())

    result = loop.run(make_goal(), session_id=str(uuid4()))

    assert result["completed"] is True
    assert result["terminal_reason"] == "goal satisfied"
    assert result["plan"].is_complete
    assert bridge.facts["ready"] is True
    assert any(event.node == "verify" for event in result["events"])


def test_main_loop_retries_a_recoverable_skill() -> None:
    bridge = FakeBridge()
    skill = RetryThenSetFactSkill()
    loop = make_loop(bridge, SequencePlanner([skill.name]), skill)

    result = loop.run(
        make_goal(),
        session_id=str(uuid4()),
        max_step_retries=2,
    )

    assert result["completed"] is True
    assert skill.calls == 2
    assert result["retry_count"] == 0


def test_main_loop_replans_when_skill_requests_it() -> None:
    bridge = FakeBridge()
    planner = SequencePlanner(["request_replan", "set_fact"])
    loop = make_loop(bridge, planner, ReplanSkill(), SetFactSkill())

    result = loop.run(make_goal(), session_id=str(uuid4()), max_replans=2)

    assert result["completed"] is True
    assert planner.calls == 2
    assert result["replan_count"] == 1


def test_main_loop_stops_after_retry_and_replan_limits() -> None:
    bridge = FakeBridge()
    skill = AlwaysRetrySkill()
    planner = SequencePlanner([skill.name])
    loop = make_loop(bridge, planner, skill)

    result = loop.run(
        make_goal(),
        session_id=str(uuid4()),
        max_step_retries=1,
        max_replans=1,
    )

    assert result["completed"] is False
    assert "maximum replans reached" in result["terminal_reason"]
    assert skill.calls == 4


def test_main_loop_waits_then_retries_the_same_step() -> None:
    bridge = FakeBridge()
    skill = WaitThenSetFactSkill()
    loop = make_loop(bridge, SequencePlanner([skill.name]), skill)

    result = loop.run(make_goal(), session_id=str(uuid4()))

    assert result["completed"] is True
    assert bridge.waited_ticks == 30
    assert skill.calls == 2


def test_main_loop_pauses_and_resumes_for_approval() -> None:
    bridge = FakeBridge()
    skill = ApprovalSkill()
    loop = make_loop(bridge, SequencePlanner([skill.name]), skill)
    session_id = str(uuid4())

    interrupted = loop.run(make_goal(), session_id=session_id)

    assert interrupted["completed"] is False
    assert interrupted["__interrupt__"]

    resumed = loop.resume_approval(session_id=session_id, approved=True)

    assert resumed["completed"] is True
    assert bridge.facts["ready"] is True
