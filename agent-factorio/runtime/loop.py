"""Checkpointed observe-plan-act-verify loop built with LangGraph."""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

from langgraph.graph import END, START, StateGraph
from langgraph.types import Command, RetryPolicy, interrupt

from .checkpointing import create_sqlite_checkpointer
from .context import GameContext
from .contracts import GameBridge, GoalEvaluator, Planner, SkillRegistry
from .models import (
    AgentState,
    Goal,
    LoopEvent,
    Plan,
    SkillContext,
    SkillOutcome,
    SkillResult,
)


class AgentLoop:
    """Run a bounded context-aware agent workflow against a game bridge."""

    def __init__(
        self,
        *,
        bridge: GameBridge,
        planner: Planner,
        goal_evaluator: GoalEvaluator,
        skills: SkillRegistry,
        checkpointer: Any | None = None,
    ) -> None:
        self.bridge = bridge
        self.planner = planner
        self.goal_evaluator = goal_evaluator
        self.skills = skills
        self.checkpointer = checkpointer or create_sqlite_checkpointer()
        self.graph = self._build_graph()

    def run(
        self,
        goal: Goal,
        *,
        session_id: str,
        max_iterations: int = 100,
        max_step_retries: int = 2,
        max_replans: int = 3,
    ) -> AgentState:
        """Start a session and run until completion, failure, or interruption."""
        if not session_id:
            raise ValueError("session_id cannot be empty")
        if max_iterations < 1:
            raise ValueError("max_iterations must be at least 1")
        if max_step_retries < 0 or max_replans < 0:
            raise ValueError("retry and replan limits cannot be negative")

        initial: AgentState = {
            "session_id": session_id,
            "goal": goal,
            "game_context": None,
            "plan": None,
            "previous_plan": None,
            "current_step": None,
            "last_skill_result": None,
            "approved_step_ids": [],
            "route": "observe",
            "iteration_count": 0,
            "retry_count": 0,
            "replan_count": 0,
            "max_iterations": max_iterations,
            "max_step_retries": max_step_retries,
            "max_replans": max_replans,
            "completed": False,
            "terminal_reason": None,
            "events": [],
        }
        return self.graph.invoke(
            initial, config=self._config(session_id, max_iterations)
        )

    def resume_approval(
        self,
        *,
        session_id: str,
        approved: bool,
        note: str = "",
        max_iterations: int = 100,
    ) -> AgentState:
        """Resume a session paused by an approval-required skill result."""
        decision = {"approved": approved, "note": note}
        return self.graph.invoke(
            Command(resume=decision),
            config=self._config(session_id, max_iterations),
        )

    @staticmethod
    def _config(session_id: str, max_iterations: int) -> dict[str, Any]:
        return {
            "configurable": {"thread_id": session_id},
            "recursion_limit": max(50, max_iterations * 12),
        }

    @staticmethod
    def _event(
        state: AgentState, node: str, message: str, **data: Any
    ) -> list[LoopEvent]:
        return [
            LoopEvent(
                iteration=state.get("iteration_count", 0),
                node=node,
                message=message,
                data=data,
            )
        ]

    def _build_graph(self):
        workflow = StateGraph(AgentState)
        retry_external = RetryPolicy(max_attempts=3, initial_interval=0.2, jitter=False)

        workflow.add_node("observe", self._observe, retry_policy=retry_external)
        workflow.add_node("assess_goal", self._assess_goal)
        workflow.add_node("plan", self._plan, retry_policy=retry_external)
        workflow.add_node("dispatch", self._dispatch)
        workflow.add_node("execute", self._execute)
        workflow.add_node("refresh", self._refresh, retry_policy=retry_external)
        workflow.add_node("verify", self._verify)
        workflow.add_node("wait", self._wait, retry_policy=retry_external)
        workflow.add_node("approval", self._approval)

        workflow.add_edge(START, "observe")
        workflow.add_conditional_edges(
            "observe", self._route, {"assess": "assess_goal", "end": END}
        )
        workflow.add_conditional_edges(
            "assess_goal",
            self._route,
            {"plan": "plan", "dispatch": "dispatch", "end": END},
        )
        workflow.add_conditional_edges(
            "plan", self._route, {"dispatch": "dispatch", "end": END}
        )
        workflow.add_conditional_edges(
            "dispatch",
            self._route,
            {"execute": "execute", "observe": "observe", "plan": "plan", "end": END},
        )
        workflow.add_edge("execute", "refresh")
        workflow.add_conditional_edges(
            "refresh", self._route, {"verify": "verify", "end": END}
        )
        workflow.add_conditional_edges(
            "verify",
            self._route,
            {
                "observe": "observe",
                "dispatch": "dispatch",
                "plan": "plan",
                "wait": "wait",
                "approval": "approval",
                "end": END,
            },
        )
        workflow.add_edge("wait", "observe")
        workflow.add_conditional_edges(
            "approval", self._route, {"dispatch": "dispatch", "end": END}
        )

        return workflow.compile(
            checkpointer=self.checkpointer, name="factorio_main_loop"
        )

    @staticmethod
    def _route(state: AgentState) -> str:
        return state["route"]

    def _capture_observation(self, state: AgentState, *, next_route: str) -> AgentState:
        iteration = state.get("iteration_count", 0)
        if iteration >= state["max_iterations"]:
            return {
                "route": "end",
                "terminal_reason": "maximum observation iterations reached",
                "events": self._event(state, "observe", "iteration limit reached"),
            }

        observation = self.bridge.observe()
        update: AgentState = {
            "observation": observation,
            "iteration_count": iteration + 1,
            "route": next_route,
            "events": self._event(
                state,
                "observe",
                "world observation captured",
                tick=observation.tick,
                revision=observation.revision,
            ),
        }
        context_payload = observation.facts.get("game_context")
        if isinstance(context_payload, dict):
            update["game_context"] = GameContext.model_validate(context_payload)
        return update

    def _observe(self, state: AgentState) -> AgentState:
        return self._capture_observation(state, next_route="assess")

    def _refresh(self, state: AgentState) -> AgentState:
        return self._capture_observation(state, next_route="verify")

    def _assess_goal(self, state: AgentState) -> AgentState:
        observation = state["observation"]
        if self.goal_evaluator.is_satisfied(state["goal"], observation):
            return {
                "completed": True,
                "terminal_reason": "goal satisfied",
                "route": "end",
                "events": self._event(state, "assess_goal", "goal satisfied"),
            }

        plan = state.get("plan")
        if plan is None:
            return {
                "route": "plan",
                "events": self._event(state, "assess_goal", "a plan is required"),
            }
        if not plan.is_complete:
            return {
                "route": "dispatch",
                "events": self._event(state, "assess_goal", "continuing current plan"),
            }
        return self._request_replan(state, "plan completed but goal is not satisfied")

    def _plan(self, state: AgentState) -> AgentState:
        if state["replan_count"] > state["max_replans"]:
            return {
                "route": "end",
                "terminal_reason": "maximum replans reached",
                "events": self._event(state, "plan", "replan limit reached"),
            }

        plan = self.planner.create_plan(
            goal=state["goal"],
            observation=state["observation"],
            previous_plan=state.get("previous_plan"),
            last_result=state.get("last_skill_result"),
        )
        if plan.goal_id != state["goal"].id:
            return {
                "route": "end",
                "terminal_reason": "planner returned a plan for a different goal",
                "events": self._event(state, "plan", "invalid goal id in plan"),
            }
        if not plan.steps:
            return {
                "route": "end",
                "terminal_reason": "planner returned an empty plan",
                "events": self._event(state, "plan", "empty plan rejected"),
            }

        unknown = sorted(
            {step.skill for step in plan.steps if not self.skills.contains(step.skill)}
        )
        if unknown:
            return {
                "route": "end",
                "terminal_reason": f"plan contains unregistered skills: {', '.join(unknown)}",
                "events": self._event(
                    state, "plan", "plan contains unregistered skills", skills=unknown
                ),
            }

        return {
            "plan": plan,
            "current_step": None,
            "retry_count": 0,
            "route": "dispatch",
            "events": self._event(
                state, "plan", "plan accepted", plan_id=plan.id, steps=len(plan.steps)
            ),
        }

    def _dispatch(self, state: AgentState) -> AgentState:
        plan = state.get("plan")
        if plan is None:
            return {
                "route": "plan",
                "events": self._event(state, "dispatch", "no active plan"),
            }
        step = plan.current_step
        if step is None:
            return {
                "current_step": None,
                "route": "observe",
                "events": self._event(state, "dispatch", "plan steps exhausted"),
            }
        if not self.skills.contains(step.skill):
            return self._request_replan(state, f"skill is not registered: {step.skill}")
        return {
            "current_step": step,
            "route": "execute",
            "events": self._event(
                state,
                "dispatch",
                "skill selected",
                step_id=step.id,
                skill=step.skill,
            ),
        }

    def _skill_context(self, state: AgentState) -> SkillContext:
        step = state["current_step"]
        if step is None:
            raise RuntimeError("current_step is required for skill execution")
        return SkillContext(
            session_id=state["session_id"],
            goal=state["goal"],
            step=step,
            observation=state["observation"],
            attempt=state["retry_count"] + 1,
            approved=step.id in state.get("approved_step_ids", []),
        )

    def _execute(self, state: AgentState) -> AgentState:
        context = self._skill_context(state)
        skill = self.skills.get(context.step.skill)
        try:
            result = skill.execute(self.bridge, context)
        except (
            Exception
        ) as exc:  # Skill boundaries must become inspectable graph state.
            result = SkillResult(
                outcome=SkillOutcome.FAILED,
                message=str(exc),
                error_code="SKILL_EXCEPTION",
            )
        return {
            "last_skill_result": result,
            "events": self._event(
                state,
                "execute",
                "skill execution finished",
                step_id=context.step.id,
                skill=context.step.skill,
                outcome=result.outcome.value,
            ),
        }

    def _verify(self, state: AgentState) -> AgentState:
        result = state["last_skill_result"]
        if result is None:
            return {
                "route": "end",
                "terminal_reason": "skill returned no result",
                "events": self._event(state, "verify", "missing skill result"),
            }

        if result.outcome is SkillOutcome.SUCCESS:
            context = self._skill_context(state)
            skill = self.skills.get(context.step.skill)
            try:
                verified = skill.verify(state["observation"], result, context)
            except Exception as exc:
                return self._handle_retry(state, f"verification error: {exc}")
            if not verified:
                return self._handle_retry(state, "post-action verification failed")

            plan = state["plan"]
            if plan is None:
                return {
                    "route": "end",
                    "terminal_reason": "active plan disappeared during verification",
                    "events": self._event(state, "verify", "missing active plan"),
                }
            advanced = plan.advance()
            return {
                "plan": advanced,
                "current_step": None,
                "retry_count": 0,
                "route": "observe",
                "events": self._event(
                    state,
                    "verify",
                    "step verified",
                    completed_step=context.step.id,
                    plan_complete=advanced.is_complete,
                ),
            }

        if result.outcome is SkillOutcome.RETRY:
            return self._handle_retry(state, result.message or "skill requested retry")
        if result.outcome is SkillOutcome.REPLAN:
            return self._request_replan(
                state, result.message or "skill requested replan"
            )
        if result.outcome is SkillOutcome.WAIT:
            return {
                "route": "wait",
                "events": self._event(
                    state, "verify", "skill requested wait", ticks=result.wait_ticks
                ),
            }
        if result.outcome is SkillOutcome.APPROVAL_REQUIRED:
            return {
                "route": "approval",
                "events": self._event(state, "verify", "human approval required"),
            }
        return {
            "route": "end",
            "terminal_reason": result.message or result.error_code or "skill failed",
            "events": self._event(
                state,
                "verify",
                "skill failed",
                error_code=result.error_code,
            ),
        }

    def _handle_retry(self, state: AgentState, reason: str) -> AgentState:
        retry_count = state["retry_count"] + 1
        if retry_count <= state["max_step_retries"]:
            return {
                "retry_count": retry_count,
                "route": "dispatch",
                "events": self._event(
                    state,
                    "verify",
                    "retrying current step",
                    reason=reason,
                    retry=retry_count,
                ),
            }
        state_with_retry: AgentState = {**state, "retry_count": retry_count}
        return self._request_replan(
            state_with_retry, f"step retry limit reached: {reason}"
        )

    def _request_replan(self, state: AgentState, reason: str) -> AgentState:
        replan_count = state["replan_count"] + 1
        if replan_count > state["max_replans"]:
            return {
                "replan_count": replan_count,
                "route": "end",
                "terminal_reason": f"maximum replans reached: {reason}",
                "events": self._event(
                    state, "replan", "replan limit reached", reason=reason
                ),
            }
        return {
            "previous_plan": state.get("plan"),
            "plan": None,
            "current_step": None,
            "retry_count": 0,
            "replan_count": replan_count,
            "route": "plan",
            "events": self._event(
                state,
                "replan",
                "replanning requested",
                reason=reason,
                count=replan_count,
            ),
        }

    def _wait(self, state: AgentState) -> AgentState:
        result = state.get("last_skill_result")
        ticks = result.wait_ticks if result is not None else 0
        self.bridge.wait(ticks)
        return {
            "route": "observe",
            "events": self._event(state, "wait", "wait completed", ticks=ticks),
        }

    def _approval(self, state: AgentState) -> AgentState:
        step = state.get("current_step")
        if step is None:
            return {
                "route": "end",
                "terminal_reason": "approval requested without an active step",
                "events": self._event(state, "approval", "missing active step"),
            }
        decision = interrupt(
            {
                "type": "factorio_action_approval",
                "session_id": state["session_id"],
                "goal": state["goal"].description,
                "step_id": step.id,
                "skill": step.skill,
                "arguments": step.arguments,
                "reason": (
                    state["last_skill_result"].message
                    if state.get("last_skill_result") is not None
                    else ""
                ),
            }
        )
        approved = isinstance(decision, Mapping) and decision.get("approved") is True
        if not approved:
            return {
                "route": "end",
                "terminal_reason": "action rejected by user",
                "events": self._event(state, "approval", "action rejected"),
            }
        approved_steps = [*state.get("approved_step_ids", [])]
        if step.id not in approved_steps:
            approved_steps.append(step.id)
        return {
            "approved_step_ids": approved_steps,
            "route": "dispatch",
            "events": self._event(state, "approval", "action approved"),
        }
