"""Instructions and bounded computation tool for the reasoning specialist."""

from __future__ import annotations

from typing import Any

from langchain_core.tools import tool

from runtime.meta_resolver import MetaResolver, ProblemSpec, SolverSpec

META_RESOLVER_INSTRUCTION = """
You are the meta-resolver specialist for abstract or open-ended Factorio
problems. Reason about the user's goal, missing facts, assumptions, and possible
models. Use available prototype search and deterministic production tools for
game facts and calculations; never fabricate prototype values. Decompose the
problem and revise your model when tools return errors or counterexamples.

For bounded integer linear subproblems use solve_integer_model. Build the
ProblemSpec from the stated requirements and verified facts: integer variables
with finite bounds, integer linear constraints, and optionally one linear
objective. Explain units and scaling; do not invent bounds. Supply unknown or
unsupported requirements in unresolved. If a requirement cannot be represented
or independently checked, report it as unresolved and do not claim full success.
The tool verifies the supplied model, not whether your model captured the user's
intent. Its optimality and infeasibility claims apply only to that model and
its explicit bounds. For problems outside its scope, reason explicitly about
alternatives and limitations rather than inventing a computational result.
""".strip()


class _ProposedModel:
    """The specialist has already proposed the model in the tool arguments."""

    def propose(self, problem: ProblemSpec, feedback: tuple[str, ...]) -> SolverSpec:
        return SolverSpec(
            variables=problem.variables,
            constraints=problem.constraints,
            objective=problem.objective,
        )


@tool("solve_integer_model")
def solve_integer_model(problem: dict[str, Any]) -> dict[str, Any]:
    """Solve a bounded integer linear model; returns checks and limitations.

    Args:
        problem: ProblemSpec with description, variables (name, lower, upper),
            constraints (id, coefficients, relation, rhs), optional objective
            (coefficients, direction), assumptions, and unresolved requirements.
    """
    try:
        parsed = ProblemSpec.model_validate(problem)
        result = MetaResolver(_ProposedModel(), max_attempts=1).resolve(parsed)
        response = result.model_dump(mode="json")
        response["scope"] = (
            "Verifies the supplied bounded integer model only; it does not verify "
            "that the model represents the user's intent or game facts."
        )
        return response
    except Exception as exc:
        return {"error": f"{type(exc).__name__}: {exc}"}
