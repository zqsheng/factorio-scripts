"""CP-SAT placement backend: min-cost group anchors (OR-Tools).

Solves placement as a CP problem: rectangular group boxes on a canvas that
must not overlap, minimizing the rate-weighted flow distance plus a small
area weight — the min Σ r(e) · dist(e) objective from docs/factory-layout.md
§6.1, restricted to group anchors (routing happens afterwards with A*).
"""

from __future__ import annotations

from .grid import Point


def solve_group_anchors(
    groups: list[tuple[str, int, int]],
    flows: list[tuple[str, str, float]],
    *,
    input_edges: list[tuple[str, float]],
    output_edges: list[tuple[str, float]],
    width: int,
    height: int,
    margin: int = 2,
    area_weight: float = 0.05,
    max_time_in_seconds: float = 10.0,
) -> dict[str, Point]:
    """Place non-overlapping group boxes minimizing Σ r(e)·dist(e) + α·(width + height).

    Groups: (group_id, box_width, box_height); anchors are top-left corners.
    Flows: (from_group, to_group, rate) — cost is rate × center distance.
    Input edges pull groups toward the left boundary column; output edges
    toward the right boundary column. Deterministic: single worker, fixed
    10 s solve limit.
    """
    if not groups:
        return {}
    try:
        from ortools.sat.python import cp_model
    except ImportError as exc:
        raise ValueError(
            "cp-sat backend requires ortools: pip install ortools"
        ) from exc

    for group_id, box_width, box_height in groups:
        if box_width <= 0 or box_height <= 0 or box_width > width - 2 * margin or box_height > height - 2:
            raise ValueError(f"group {group_id!r} does not fit within the canvas")

    model = cp_model.CpModel()
    xs: dict[str, object] = {}
    ys: dict[str, object] = {}
    sizes: dict[str, tuple[int, int]] = {}
    for group_id, box_width, box_height in groups:
        xs[group_id] = model.NewIntVar(
            margin, max(margin, width - margin - box_width), f"x_{group_id}"
        )
        ys[group_id] = model.NewIntVar(
            1, max(1, height - 1 - box_height), f"y_{group_id}"
        )
        sizes[group_id] = (box_width, box_height)

    cost_terms: list[object] = []

    def add_flow_cost(a: str, b: str, rate: float, key: str) -> None:
        dx = model.NewIntVar(0, width, f"dx_{key}")
        dy = model.NewIntVar(0, height, f"dy_{key}")
        model.AddAbsEquality(dx, xs[a] - xs[b])
        model.AddAbsEquality(dy, ys[a] - ys[b])
        cost_terms.append(rate * dx + rate * dy)

    for from_group, to_group, rate in flows:
        add_flow_cost(from_group, to_group, rate, f"{from_group}->{to_group}")
    for group_id, rate in input_edges:
        cost_terms.append(rate * xs[group_id])
    for group_id, rate in output_edges:
        box_width, _ = sizes[group_id]
        cost_terms.append(rate * (width - margin - (xs[group_id] + box_width)))

    # pairwise rectangle non-overlap: one of four separations must hold
    group_ids = list(sizes)
    for index, a_id in enumerate(group_ids):
        a_w, a_h = sizes[a_id]
        for b_id in group_ids[index + 1 :]:
            b_w, b_h = sizes[b_id]
            a_left = model.NewBoolVar(f"{a_id}_left_of_{b_id}")
            a_above = model.NewBoolVar(f"{a_id}_above_{b_id}")
            b_left = model.NewBoolVar(f"{b_id}_left_of_{a_id}")
            b_above = model.NewBoolVar(f"{b_id}_above_{a_id}")
            model.Add(xs[a_id] + a_w <= xs[b_id]).OnlyEnforceIf(a_left)
            model.Add(ys[a_id] + a_h <= ys[b_id]).OnlyEnforceIf(a_above)
            model.Add(xs[b_id] + b_w <= xs[a_id]).OnlyEnforceIf(b_left)
            model.Add(ys[b_id] + b_h <= ys[a_id]).OnlyEnforceIf(b_above)
            model.AddBoolOr([a_left, a_above, b_left, b_above])

    max_x = model.NewIntVar(0, width, "max_x")
    min_x = model.NewIntVar(0, width, "min_x")
    max_y = model.NewIntVar(0, height, "max_y")
    min_y = model.NewIntVar(0, height, "min_y")
    model.AddMaxEquality(max_x, [xs[g] + sizes[g][0] for g in group_ids])
    model.AddMinEquality(min_x, [xs[g] for g in group_ids])
    model.AddMaxEquality(max_y, [ys[g] + sizes[g][1] for g in group_ids])
    model.AddMinEquality(min_y, [ys[g] for g in group_ids])
    span_x = model.NewIntVar(0, width, "span_x")
    span_y = model.NewIntVar(0, height, "span_y")
    model.Add(span_x == max_x - min_x)
    model.Add(span_y == max_y - min_y)
    model.Minimize(sum(cost_terms) + area_weight * (span_x + span_y))

    solver = cp_model.CpSolver()
    solver.parameters.max_time_in_seconds = max_time_in_seconds
    solver.parameters.num_workers = 1  # deterministic
    status = solver.Solve(model)
    if status not in (cp_model.OPTIMAL, cp_model.FEASIBLE):
        raise ValueError(
            f"CP-SAT found no placement (status {solver.StatusName(status)})"
        )
    return {
        group_id: (solver.Value(xs[group_id]), solver.Value(ys[group_id]))
        for group_id, _, _ in groups
    }
