"""Adapter for a chat model supporting LangChain structured output."""

from __future__ import annotations

import json
from typing import Any

from .models import ProblemSpec, SolverSpec


class LLMSolverDesigner:
    """Ask a model to propose a bounded integer solver specification.

    The first execution language only supports exact representations of the
    normalized problem. Unsupported needs must remain in problem.unresolved.
    """

    def __init__(self, model: Any):
        self._model = model.with_structured_output(SolverSpec)

    def propose(self, problem: ProblemSpec, feedback: tuple[str, ...]) -> SolverSpec:
        result = self._model.invoke(
            [
                (
                    "system",
                    "Design a bounded integer linear solver specification for the supplied "
                    "normalized problem. Preserve every variable, bound, constraint and "
                    "objective exactly; do not invent facts or omit requirements. "
                    "Use feedback to correct the specification. Return the structured schema.",
                ),
                (
                    "human",
                    json.dumps(
                        {
                            "problem": problem.model_dump(mode="json"),
                            "feedback": feedback,
                        },
                        ensure_ascii=False,
                    ),
                ),
            ]
        )
        return SolverSpec.model_validate(result)
