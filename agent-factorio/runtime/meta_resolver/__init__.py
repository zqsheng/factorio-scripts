"""LLM-proposed bounded models with independent deterministic verification."""

from .engine import MetaResolver, SolverDesigner, execute, verify
from .llm import LLMSolverDesigner
from .models import (
    Attempt,
    Constraint,
    Objective,
    ProblemSpec,
    Resolution,
    SolverRun,
    SolverSpec,
    Variable,
    VerificationReport,
)

__all__ = [
    "Attempt",
    "Constraint",
    "LLMSolverDesigner",
    "MetaResolver",
    "Objective",
    "ProblemSpec",
    "Resolution",
    "SolverDesigner",
    "SolverRun",
    "SolverSpec",
    "Variable",
    "VerificationReport",
    "execute",
    "verify",
]
