"""Contracts for a bounded, independently checked solver synthesis loop."""

from __future__ import annotations

from typing import Literal

from pydantic import Field, model_validator

from ..models import FrozenModel


class Variable(FrozenModel):
    name: str = Field(min_length=1)
    lower: int
    upper: int

    @model_validator(mode="after")
    def valid_bounds(self) -> Variable:
        if self.lower > self.upper:
            raise ValueError("lower bound exceeds upper bound")
        return self


class Constraint(FrozenModel):
    id: str = Field(min_length=1)
    coefficients: dict[str, int]
    relation: Literal["<=", ">=", "=="]
    rhs: int


class Objective(FrozenModel):
    coefficients: dict[str, int]
    direction: Literal["min", "max"] = "min"


class ProblemSpec(FrozenModel):
    """Trusted, normalized constraints; unknown natural-language needs stay open."""

    description: str = Field(min_length=1)
    variables: tuple[Variable, ...]
    constraints: tuple[Constraint, ...] = ()
    objective: Objective | None = None
    assumptions: tuple[str, ...] = ()
    unresolved: tuple[str, ...] = ()


class SolverSpec(FrozenModel):
    variables: tuple[Variable, ...]
    constraints: tuple[Constraint, ...] = ()
    objective: Objective | None = None
    rationale: str = ""


class SolverRun(FrozenModel):
    status: Literal["feasible", "optimal", "infeasible", "timeout", "invalid", "error"]
    candidate: dict[str, int] | None = None
    examined: int = 0
    diagnostics: tuple[str, ...] = ()


class VerificationReport(FrozenModel):
    passed: bool
    checks: tuple[str, ...] = ()
    failures: tuple[str, ...] = ()
    uncovered: tuple[str, ...] = ()


class Attempt(FrozenModel):
    spec: SolverSpec | None = None
    run: SolverRun
    verification: VerificationReport | None = None


class Resolution(FrozenModel):
    status: Literal["success", "partial", "infeasible", "timeout", "invalid", "error"]
    attempts: tuple[Attempt, ...]
    unresolved: tuple[str, ...] = ()
