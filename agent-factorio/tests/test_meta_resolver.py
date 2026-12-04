from runtime.meta_resolver import (
    Constraint,
    LLMSolverDesigner,
    MetaResolver,
    Objective,
    ProblemSpec,
    SolverSpec,
    Variable,
    verify,
)


def problem(**kwargs):
    return ProblemSpec(
        description="make at least five units",
        variables=(Variable(name="machines", lower=0, upper=5),),
        constraints=(
            Constraint(id="output", coefficients={"machines": 2}, relation=">=", rhs=5),
        ),
        objective=Objective(coefficients={"machines": 1}),
        **kwargs,
    )


class Designer:
    def __init__(self):
        self.feedback = []

    def propose(self, p, feedback):
        self.feedback.append(feedback)
        constraints = () if len(self.feedback) == 1 else p.constraints
        return SolverSpec(
            variables=p.variables, constraints=constraints, objective=p.objective
        )


def test_repair_and_find_optimum():
    designer = Designer()
    result = MetaResolver(designer).resolve(problem())
    assert result.status == "success"
    assert result.attempts[-1].run.status == "optimal"
    assert result.attempts[-1].run.candidate == {"machines": 3}
    assert "constraints differ" in designer.feedback[1][0]


def test_uncovered_requirement_is_partial():
    result = MetaResolver(Designer()).resolve(
        problem(unresolved=("electricity coverage",))
    )
    assert result.status == "partial"
    assert result.attempts[-1].verification.uncovered == ("electricity coverage",)


def test_timeout_is_not_infeasible():
    result = MetaResolver(Designer(), max_assignments=2).resolve(problem())
    assert result.status == "timeout"


def test_verifier_checks_original_constraints():
    report = verify(problem(), {"machines": 2})
    assert not report.passed
    assert report.failures == ("constraint output failed",)


def test_llm_adapter_passes_feedback_and_parses_structured_response():
    class Model:
        def with_structured_output(self, schema):
            assert schema is SolverSpec
            return self

        def invoke(self, messages):
            assert "repair this" in messages[1][1]
            return {"variables": [{"name": "machines", "lower": 0, "upper": 5}]}

    assert (
        LLMSolverDesigner(Model())
        .propose(problem(), ("repair this",))
        .variables[0]
        .name
        == "machines"
    )
