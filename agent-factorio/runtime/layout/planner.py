"""Feasible-mode layout planner: production plan + layout rules → placement.

Input is the quantifier's output (machine num/type, rated flows) plus layout
rules (orientation, machines per row, mirroring); output is a generated
layout: placed machine groups, routed flow belts, and honest capacity checks.
"""

from __future__ import annotations

import math
from typing import Literal

from pydantic import Field

from ..models import FrozenModel
from ..quantify.data import PrototypeData
from ..quantify.models import ProductionPlan
from .cpsat import solve_group_anchors
from .grid import Grid, Point, a_star
from .models import (
    Building,
    FlowNetwork,
    FlowPath,
    LayoutValidationResult,
    PlayerPreferences,
    configure_belt_tiers,
)
from .router import LayoutOptimizer


class LayoutRules(FrozenModel):
    """Pattern rules that shape the generated layout."""

    orientation: Literal["horizontal", "vertical"] = "horizontal"
    machines_per_row: int = Field(default=8, ge=1)
    channel_width: int = Field(default=3, ge=1)
    mirror: bool = False
    backend: Literal["greedy", "cp-sat"] = "greedy"
    canvas_width: int | None = Field(default=None, ge=1)
    canvas_height: int | None = Field(default=None, ge=1)
    preferences: PlayerPreferences = Field(default_factory=PlayerPreferences)


class RoutedFlow(FrozenModel):
    """One rated flow edge realized as a routed belt path."""

    item: str
    rate_per_second: float
    tier: str
    from_group: str
    to_group: str
    path: tuple[Point, ...]

    @property
    def source(self) -> Point:
        return self.path[0]

    @property
    def target(self) -> Point:
        return self.path[-1]


class LayoutSolution(FrozenModel):
    name: str
    width: int
    height: int
    buildings: tuple[Building, ...] = ()
    routed_flows: tuple[RoutedFlow, ...] = ()
    unrouted: tuple[str, ...] = ()
    capacity_violations: tuple[str, ...] = ()
    assumptions: tuple[str, ...] = ()
    verification: LayoutValidationResult | None = None

    @property
    def network(self) -> FlowNetwork:
        return FlowNetwork(
            paths=tuple(
                FlowPath.from_path(
                    flow.source, flow.target, list(flow.path), tier=flow.tier
                )
                for flow in self.routed_flows
            )
        )

    @property
    def transport_cost(self) -> float:
        """The min-cost objective Σ r(e) · len(e) over routed flows.

        r(e) is the demanded rate on edge e; the objective is
        backend-independent — greedy, CP-SAT, and SA candidates are all
        comparable by this single number.
        """
        return sum(
            flow.rate_per_second * (len(flow.path) - 1)
            for flow in self.routed_flows
        )

    def render(self) -> str:
        grid = Grid(self.width, self.height)
        paths = {
            str(index): list(flow.path) for index, flow in enumerate(self.routed_flows)
        }
        return grid.render(self.routed_flows, paths, buildings=self.buildings)


class LayoutProposal(FrozenModel):
    candidates: tuple[LayoutSolution, ...] = ()
    rules: LayoutRules = Field(default_factory=LayoutRules)


class _Group:
    """Bookkeeping for one machine group while the layout is assembled."""

    def __init__(
        self, group_id: str, machine: str, count: int, width: int, height: int
    ) -> None:
        self.group_id = group_id
        self.machine = machine
        self.count = count
        self.width = width
        self.height = height
        self.x0 = 0
        self.x1 = 0
        self.y_top = 0
        self.y_bottom = 0
        self.in_ports: list[Point] = []
        self.out_ports: list[Point] = []


class LayoutPlanner:
    """Generate a feasible layout from a ProductionPlan plus layout rules."""

    def __init__(self, data: PrototypeData, rules: LayoutRules | None = None) -> None:
        self._data = data
        self._rules = rules or LayoutRules()
        self._verifier = LayoutVerifier(data)
        configure_belt_tiers(data.belt_tiers)

    def generate(self, plan: ProductionPlan) -> LayoutProposal:
        if not plan.valid:
            details = (
                "; ".join(f"{item.item}: {item.reason}" for item in plan.unresolved)
                or "outputs are not guaranteed"
            )
            raise ValueError(
                f"refusing to lay out an invalid production plan: {details}"
            )
        self._validate_machine_preference(plan)
        normal = self._build_candidate(plan, mirrored=False)
        candidates = [normal]
        if self._rules.mirror:
            candidates.append(self._mirror(normal))
        if self._rules.orientation == "vertical":
            candidates = [self._transpose(candidate) for candidate in candidates]
        candidates = [
            candidate.model_copy(
                update={"verification": self._verifier.verify(candidate, plan)}
            )
            for candidate in candidates
        ]
        return LayoutProposal(candidates=tuple(candidates), rules=self._rules)

    def _validate_machine_preference(self, plan: ProductionPlan) -> None:
        preference = self._rules.preferences.machine
        if preference is None:
            return
        if preference not in self._data.machines:
            raise ValueError(
                f"preferred machine {preference!r} is not in the exported game data"
            )
        offenders = sorted(
            line.item for line in plan.lines if line.machine != preference
        )
        if offenders:
            raise ValueError(
                f"layout prefers machine {preference!r} but the plan places "
                f"{sorted({line.machine for line in plan.lines if line.item in offenders})} "
                f"for {offenders}; re-quantify with machine_choices in the "
                "production request so counts match the preferred speed"
            )

    # -- internal ---------------------------------------------------------

    def _ordered_line_ids(self, plan: ProductionPlan) -> list[str]:
        """Line groups in dependency order: feeders before consumers."""
        deps: dict[str, set[str]] = {}
        for flow in plan.flows:
            if flow.from_group.startswith("line:") and flow.to_group.startswith(
                "line:"
            ):
                deps.setdefault(flow.to_group, set()).add(flow.from_group)
        order: list[str] = []
        resolved: set[str] = set()
        remaining = {f"line:{line.item}" for line in plan.lines}
        while remaining:
            ready = sorted(
                group_id
                for group_id in remaining
                if deps.get(group_id, set()) <= resolved
            )
            if not ready:
                raise ValueError(
                    "production flows contain a cycle between machine groups"
                )
            for group_id in ready:
                order.append(group_id)
                resolved.add(group_id)
                remaining.discard(group_id)
        return order

    def _machine_footprint(self, machine_name: str) -> tuple[int, int, bool]:
        machine = self._data.machines.get(machine_name)
        if (
            machine is not None
            and machine.width is not None
            and machine.height is not None
        ):
            return machine.width, machine.height, True
        return 1, 1, False

    def _build_candidate(
        self, plan: ProductionPlan, *, mirrored: bool
    ) -> LayoutSolution:
        rules = self._rules
        lines_by_group = {f"line:{line.item}": line for line in plan.lines}
        order = self._ordered_line_ids(plan)
        groups: dict[str, _Group] = {}
        for group_id in order:
            line = lines_by_group[group_id]
            width, height, _ = self._machine_footprint(line.machine)
            groups[group_id] = _Group(
                group_id, line.machine, line.machine_count, width, height
            )

        # geometry pass: per-group box size (machines laid row-major inside);
        # anchor positions come from the selected backend
        assumptions: list[str] = []
        left_margin = 2
        boxes: dict[str, tuple[int, int]] = {}
        max_row_extent = 0
        for group_id in order:
            group = groups[group_id]
            _, _, from_data = self._machine_footprint(group.machine)
            if not from_data:
                assumptions.append(
                    f"machine {group.machine!r} footprint defaults to 1x1 "
                    "(exported prototypes lack dimensions)"
                )
            rows = math.ceil(group.count / rules.machines_per_row)
            extent = min(rules.machines_per_row, group.count) * group.width
            max_row_extent = max(max_row_extent, extent)
            boxes[group_id] = (extent, rows * group.height)

        if rules.backend == "cp-sat":
            width = rules.canvas_width or (
                left_margin
                + sum(box_width for box_width, _ in boxes.values())
                + 2 * len(boxes)
                + 2
            )
            height = rules.canvas_height or (
                1
                + sum(box_height for _, box_height in boxes.values())
                + rules.channel_width * len(boxes)
                + 1
            )
            anchors = solve_group_anchors(
                groups=[(gid, box_w, box_h) for gid, (box_w, box_h) in boxes.items()],
                flows=[
                    (flow.from_group, flow.to_group, flow.rate_per_second)
                    for flow in plan.flows
                    if flow.from_group.startswith("line:")
                    and flow.to_group.startswith("line:")
                ],
                input_edges=[
                    (flow.to_group, flow.rate_per_second)
                    for flow in plan.flows
                    if flow.from_group.startswith("input:")
                ],
                output_edges=[
                    (flow.from_group, flow.rate_per_second)
                    for flow in plan.flows
                    if flow.to_group.startswith("output:")
                ],
                width=width,
                height=height,
            )
            for group_id in order:
                group = groups[group_id]
                extent, box_height = boxes[group_id]
                group.x0, group.y_top = anchors[group_id]
                group.x1 = group.x0 + extent - 1
                group.y_bottom = group.y_top + box_height - 1
        else:
            # greedy: stack groups top to bottom, free belt channels between
            x0 = left_margin
            y = 1
            for group_id in order:
                group = groups[group_id]
                extent, box_height = boxes[group_id]
                group.x0 = x0
                group.y_top = y
                max_row_extent = max(max_row_extent, extent)
                group.x1 = x0 + extent - 1
                group.y_bottom = group.y_top + box_height - 1
                y = group.y_bottom + 1 + rules.channel_width
            width = rules.canvas_width or (x0 + max_row_extent + 2)
            height = rules.canvas_height or y

        # assign one distinct port tile per flow edge endpoint
        boundary_input_y = 1
        boundary_output_y = 1
        endpoints: dict[int, tuple[Point, Point]] = {}
        for index, flow in enumerate(plan.flows):
            if flow.from_group.startswith("input:"):
                source_point = (0, boundary_input_y)
                boundary_input_y += 1
            elif flow.from_group.startswith("line:"):
                group = groups[flow.from_group]
                port_y = group.y_bottom - len(group.out_ports)
                group.out_ports.append(port_y)
                source_point = (group.x1 + 1, port_y)
            else:
                raise ValueError(f"unknown flow source group: {flow.from_group!r}")
            if flow.to_group.startswith("output:"):
                target_point = (width - 1, boundary_output_y)
                boundary_output_y += 1
            elif flow.to_group.startswith("line:"):
                group = groups[flow.to_group]
                port_y = group.y_top + len(group.in_ports)
                group.in_ports.append(port_y)
                target_point = (group.x0 - 1, port_y)
            else:
                raise ValueError(f"unknown flow target group: {flow.to_group!r}")
            endpoints[index] = (source_point, target_point)

        # ports are fixed: reserve them upfront so no route may pass through
        # another flow's port tile (each edge exempt its own two endpoints)
        reserved_ports: set[Point] = {
            point for pair in endpoints.values() for point in pair
        }

        # place buildings and route each flow edge independently
        optimizer = LayoutOptimizer(width=width, height=height)
        buildings: list[Building] = []
        for group_id in order:
            group = groups[group_id]
            line = lines_by_group[group_id]
            rows = math.ceil(group.count / rules.machines_per_row)
            placed = 0
            for row in range(rows):
                row_count = min(rules.machines_per_row, group.count - placed)
                for index in range(row_count):
                    building = optimizer.add_building(
                        position=(
                            group.x0 + index * group.width,
                            group.y_top + row * group.height,
                        ),
                        width=group.width,
                        height=group.height,
                        name=line.machine,
                    )
                    buildings.append(building)
                placed += row_count

        routed: list[RoutedFlow] = []
        unrouted: list[str] = []
        capacity_violations: list[str] = []
        preferences = rules.preferences
        tier = self._data.belt_tiers.get(preferences.belt_tier)
        if tier is None:
            raise ValueError(
                f"belt tier {preferences.belt_tier!r} is not in the exported game data"
            )
        flow_labels = {
            index: (
                f"{flow.from_group} -> {flow.to_group} "
                f"({flow.item} {flow.rate_per_second}/s)"
            )
            for index, flow in enumerate(plan.flows)
        }

        def attempt_routing(order: list[int]) -> tuple[list[RoutedFlow], list[str]]:
            """Route the given edges sequentially; high-rate edges first get
            direct paths, later edges detour around them."""
            attempt_grid = Grid(
                width=width, height=height, obstacles=optimizer.grid.obstacles
            )
            base_occupied = set(optimizer.grid.occupied)
            routed_tiles: set[Point] = set()
            attempt_routed: list[RoutedFlow] = []
            attempt_unrouted: list[str] = []
            for index in order:
                source_point, target_point = endpoints[index]
                flow = plan.flows[index]
                attempt_grid.occupied = (
                    base_occupied
                    | routed_tiles
                    | (reserved_ports - {source_point, target_point})
                )
                print(
                    "DBG",
                    index,
                    flow_labels[index],
                    "start",
                    source_point,
                    "target",
                    target_point,
                    "blocked",
                    sorted(attempt_grid.occupied),
                )
                path_points = a_star(attempt_grid, source_point, target_point)
                print("DBG  ->", "FOUND" if path_points else "NO PATH")
                if path_points is None:
                    attempt_unrouted.append(flow_labels[index])
                    continue
                routed_tiles.update(path_points)
                attempt_routed.append(
                    RoutedFlow(
                        item=flow.item,
                        rate_per_second=flow.rate_per_second,
                        tier=preferences.belt_tier,
                        from_group=flow.from_group,
                        to_group=flow.to_group,
                        path=tuple(path_points),
                    )
                )
            return attempt_routed, attempt_unrouted

        # first pass: highest-rate edges claim direct paths first
        primary_order = sorted(
            range(len(plan.flows)),
            key=lambda index: -plan.flows[index].rate_per_second,
        )
        routed, unrouted = attempt_routing(primary_order)
        # retry pass: give failed edges the freshest grid, everything else detours
        if unrouted:
            failed_labels = set(unrouted)
            retry_order = [
                index
                for index in primary_order
                if flow_labels[index] in failed_labels
            ] + [
                index
                for index in primary_order
                if flow_labels[index] not in failed_labels
            ]
            retry_routed, retry_unrouted = attempt_routing(retry_order)
            if len(retry_unrouted) <= len(unrouted):
                routed, unrouted = retry_routed, retry_unrouted
        for index, flow in enumerate(plan.flows):
            if flow.rate_per_second > tier.throughput_items_per_second + 1e-9:
                capacity_violations.append(
                    f"{flow_labels[index]} needs {flow.rate_per_second}/s but one "
                    f"{preferences.belt_tier!r} belt provides "
                    f"{tier.throughput_items_per_second}/s"
                )

        assumptions.extend(
            [
                "machine-to-belt feed patterns (inserters) are not placed yet",
                "one belt per flow edge; no lane splitting or merging",
                "rates are checked against analytic belt capacity, not simulation",
            ]
        )
        if preferences.inserter is not None:
            assumptions.append(
                f"inserters will use {preferences.inserter!r} once feed "
                "patterns are placed"
            )
        name = "normal" if not mirrored else "mirrored"
        return LayoutSolution(
            name=name,
            width=width,
            height=height,
            buildings=tuple(buildings),
            routed_flows=tuple(routed),
            unrouted=tuple(unrouted),
            capacity_violations=tuple(capacity_violations),
            assumptions=tuple(assumptions),
        )

    def _mirror(self, solution: LayoutSolution) -> LayoutSolution:
        def flip(point: Point) -> Point:
            return (solution.width - 1 - point[0], point[1])

        return LayoutSolution(
            name="mirrored",
            width=solution.width,
            height=solution.height,
            buildings=tuple(
                Building(
                    name=building.name,
                    position=flip(building.position),
                    dimensions=building.dimensions,
                )
                for building in solution.buildings
            ),
            routed_flows=tuple(
                flow.model_copy(
                    update={"path": tuple(flip(point) for point in flow.path)}
                )
                for flow in solution.routed_flows
            ),
            unrouted=solution.unrouted,
            capacity_violations=solution.capacity_violations,
            assumptions=solution.assumptions,
        )

    def _transpose(self, solution: LayoutSolution) -> LayoutSolution:
        def swap(point: Point) -> Point:
            return (point[1], point[0])

        def swap_dimensions(dimensions: tuple[int, int]) -> tuple[int, int]:
            return (dimensions[1], dimensions[0])

        return LayoutSolution(
            name=solution.name,
            width=solution.height,
            height=solution.width,
            buildings=tuple(
                Building(
                    name=building.name,
                    position=swap(building.position),
                    dimensions=swap_dimensions(building.dimensions),
                )
                for building in solution.buildings
            ),
            routed_flows=tuple(
                flow.model_copy(
                    update={"path": tuple(swap(point) for point in flow.path)}
                )
                for flow in solution.routed_flows
            ),
            unrouted=solution.unrouted,
            capacity_violations=solution.capacity_violations,
            assumptions=solution.assumptions,
        )


class LayoutVerifier:
    """Deterministic QA over a generated layout (analytic level, no simulation)."""

    def __init__(self, data: PrototypeData) -> None:
        self._data = data

    def verify(
        self, solution: LayoutSolution, plan: ProductionPlan
    ) -> LayoutValidationResult:
        checks: dict[str, bool] = {}
        messages: list[str] = []

        def record(name: str, ok: bool, detail: str = "") -> None:
            checks[name] = ok
            if not ok:
                messages.append(f"{name}: {detail}" if detail else name)

        building_tiles: dict[Point, int] = {}
        bounds_ok = True
        for building in solution.buildings:
            for tile in building.footprint():
                if not (
                    0 <= tile[0] < solution.width and 0 <= tile[1] < solution.height
                ):
                    bounds_ok = False
                building_tiles[tile] = building_tiles.get(tile, 0) + 1
        record("buildings_within_bounds", bounds_ok)
        record(
            "no_building_overlap",
            all(count == 1 for count in building_tiles.values()),
        )

        route_tiles: dict[Point, set[str]] = {}
        routes_bounds_ok = True
        for flow in solution.routed_flows:
            for tile in flow.path:
                if not (
                    0 <= tile[0] < solution.width and 0 <= tile[1] < solution.height
                ):
                    routes_bounds_ok = False
                route_tiles.setdefault(tile, set()).add(
                    f"{flow.from_group}->{flow.to_group}"
                )
        record("routes_within_bounds", routes_bounds_ok)
        blocked = sorted(tile for tile in route_tiles if tile in building_tiles)
        record(
            "routes_avoid_buildings",
            not blocked,
            f"routes cross buildings at {blocked[:5]}",
        )
        crossings = sorted(
            tile for tile, labels in route_tiles.items() if len(labels) > 1
        )
        record(
            "routes_no_crossing",
            not crossings,
            f"routes cross each other at {crossings[:5]}",
        )

        plan_flow_keys = {
            (flow.from_group, flow.to_group, flow.item) for flow in plan.flows
        }
        routed_keys = {
            (flow.from_group, flow.to_group, flow.item)
            for flow in solution.routed_flows
        }
        record(
            "flows_fully_routed",
            not solution.unrouted and plan_flow_keys == routed_keys,
            f"unrouted edges: {len(solution.unrouted)}",
        )
        record("plan_valid", plan.valid)

        capacity_ok = True
        capacity_details: list[str] = []
        for flow in solution.routed_flows:
            spec = self._data.belt_tiers.get(flow.tier)
            if spec is None:
                capacity_ok = False
                capacity_details.append(f"unknown tier {flow.tier!r}")
                continue
            if flow.rate_per_second > spec.throughput_items_per_second + 1e-9:
                capacity_ok = False
                capacity_details.append(
                    f"{flow.from_group}->{flow.to_group} needs "
                    f"{flow.rate_per_second}/s but one {flow.tier!r} belt "
                    f"provides {spec.throughput_items_per_second}/s"
                )
        record("edge_capacity", capacity_ok, "; ".join(capacity_details))

        line_groups = {f"line:{line.item}" for line in plan.lines}
        supplied = {
            flow.to_group
            for flow in solution.routed_flows
            if flow.to_group.startswith("line:")
        }
        drained = {
            flow.from_group
            for flow in solution.routed_flows
            if flow.from_group.startswith("line:")
        }
        record(
            "groups_supplied",
            line_groups <= supplied,
            f"unsupplied groups: {sorted(line_groups - supplied)}",
        )
        record(
            "groups_drained",
            line_groups <= drained,
            f"undrained groups: {sorted(line_groups - drained)}",
        )

        adjacency: dict[str, set[str]] = {}
        for flow in solution.routed_flows:
            adjacency.setdefault(flow.from_group, set()).add(flow.to_group)
        starts = {
            flow.from_group
            for flow in solution.routed_flows
            if flow.from_group.startswith("input:")
        }
        visited: set[str] = set()
        stack = list(starts)
        while stack:
            node = stack.pop()
            if node in visited:
                continue
            visited.add(node)
            stack.extend(adjacency.get(node, ()))
        outputs = {
            flow.to_group for flow in plan.flows if flow.to_group.startswith("output:")
        }
        record(
            "outputs_reachable",
            outputs <= visited,
            f"unreached outputs: {sorted(outputs - visited)}",
        )

        return LayoutValidationResult(
            valid=all(checks.values()),
            checks=checks,
            messages=tuple(messages),
        )
