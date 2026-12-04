"""Bounded solver synthesis; the problem contract remains the authority."""

from __future__ import annotations

from itertools import product
from typing import Protocol

from .models import (
    Attempt,
    Constraint,
    ProblemSpec,
    Resolution,
    SolverRun,
    SolverSpec,
    VerificationReport,
)


class SolverDesigner(Protocol):
    def propose(
        self, problem: ProblemSpec, feedback: tuple[str, ...]
    ) -> SolverSpec: ...


def _check_contract(problem: ProblemSpec, spec: SolverSpec) -> tuple[str, ...]:
    """Require exact representation so extra restrictions cannot fabricate infeasibility."""
    errors = []
    for label, variables, constraints, objective in (
        ("problem", problem.variables, problem.constraints, problem.objective),
        ("solver", spec.variables, spec.constraints, spec.objective),
    ):
        names = [v.name for v in variables]
        ids = [c.id for c in constraints]
        if len(names) != len(set(names)) or len(ids) != len(set(ids)):
            errors.append(f"{label}: duplicate variable or constraint ID")
        references = set().union(*(set(c.coefficients) for c in constraints))
        if objective:
            references.update(objective.coefficients)
        if references - set(names):
            errors.append(
                f"{label}: unknown variables {sorted(references - set(names))}"
            )
    if {v.name: v for v in problem.variables} != {v.name: v for v in spec.variables}:
        errors.append("solver variables or bounds differ from problem")
    if {c.id: c for c in problem.constraints} != {c.id: c for c in spec.constraints}:
        errors.append("solver constraints differ from problem")
    if problem.objective != spec.objective:
        errors.append("solver objective differs from problem")
    return tuple(errors)


def _satisfied(constraint: Constraint, candidate: dict[str, int]) -> bool:
    value = sum(
        candidate[name] * coeff for name, coeff in constraint.coefficients.items()
    )
    if constraint.relation == "<=":
        return value <= constraint.rhs
    if constraint.relation == ">=":
        return value >= constraint.rhs
    return value == constraint.rhs


def execute(spec: SolverSpec, max_assignments: int) -> SolverRun:
    """Enumerate bounded integer assignments; budget bounds work, not wall time."""
    ranges = [range(v.lower, v.upper + 1) for v in spec.variables]
    # itertools.product materializes each range; reject huge domains before constructing it.
    if any(v.upper - v.lower + 1 > max_assignments for v in spec.variables):
        return SolverRun(
            status="timeout", diagnostics=("variable domain exceeds budget",)
        )
    best = None
    best_score = None
    examined = 0
    for values in product(*ranges):
        if examined >= max_assignments:
            return SolverRun(status="timeout", candidate=best, examined=examined)
        examined += 1
        candidate = dict(zip((v.name for v in spec.variables), values, strict=True))
        if not all(_satisfied(c, candidate) for c in spec.constraints):
            continue
        if spec.objective is None:
            return SolverRun(status="feasible", candidate=candidate, examined=examined)
        score = sum(candidate[n] * c for n, c in spec.objective.coefficients.items())
        if best_score is None or (
            score < best_score
            if spec.objective.direction == "min"
            else score > best_score
        ):
            best, best_score = candidate, score
    return SolverRun(
        status="optimal" if best is not None else "infeasible",
        candidate=best,
        examined=examined,
    )


def verify(problem: ProblemSpec, candidate: dict[str, int]) -> VerificationReport:
    failures = []
    variables = {v.name: v for v in problem.variables}
    if set(candidate) != set(variables):
        failures.append("candidate variables do not match problem")
    else:
        for name, variable in variables.items():
            value = candidate[name]
            if type(value) is not int or not variable.lower <= value <= variable.upper:
                failures.append(f"{name}: invalid value or outside bounds")
        if not failures:
            failures.extend(
                f"constraint {c.id} failed"
                for c in problem.constraints
                if not _satisfied(c, candidate)
            )
    return VerificationReport(
        passed=not failures and not problem.unresolved,
        failures=tuple(failures),
        uncovered=problem.unresolved,
        checks=("variable bounds", "original constraints"),
    )


class MetaResolver:
    def __init__(
        self,
        designer: SolverDesigner,
        *,
        max_attempts: int = 3,
        max_assignments: int = 10000,
    ):
        if max_attempts < 1 or max_assignments < 1:
            raise ValueError("budgets must be positive")
        self.designer = designer
        self.max_attempts = max_attempts
        self.max_assignments = max_assignments

    def resolve(self, problem: ProblemSpec) -> Resolution:
        attempts = []
        feedback: tuple[str, ...] = ()
        for _ in range(self.max_attempts):
            try:
                spec = SolverSpec.model_validate(
                    self.designer.propose(problem, feedback)
                )
                errors = _check_contract(problem, spec)
                run = (
                    SolverRun(status="invalid", diagnostics=errors)
                    if errors
                    else execute(spec, self.max_assignments)
                )
                report = (
                    verify(problem, run.candidate)
                    if run.candidate is not None
                    else None
                )
            except Exception as exc:
                attempts.append(
                    Attempt(
                        run=SolverRun(
                            status="error",
                            diagnostics=(f"{type(exc).__name__}: {exc}",),
                        )
                    )
                )
                return Resolution(
                    status="error",
                    attempts=tuple(attempts),
                    unresolved=problem.unresolved,
                )
            attempts.append(Attempt(spec=spec, run=run, verification=report))
            if report and report.passed:
                # A budget-limited candidate is feasible, not a proven optimum.
                status = (
                    "partial"
                    if run.status == "timeout" and problem.objective
                    else "success"
                )
                return Resolution(
                    status=status,
                    attempts=tuple(attempts),
                    unresolved=problem.unresolved,
                )
            if run.status in ("infeasible", "timeout"):
                return Resolution(
                    status="partial" if problem.unresolved else run.status,
                    attempts=tuple(attempts),
                    unresolved=problem.unresolved,
                )
            if report and report.uncovered and not report.failures:
                return Resolution(
                    status="partial",
                    attempts=tuple(attempts),
                    unresolved=report.uncovered,
                )
            feedback = run.diagnostics + (report.failures if report else ())
        return Resolution(
            status="invalid", attempts=tuple(attempts), unresolved=problem.unresolved
        )
