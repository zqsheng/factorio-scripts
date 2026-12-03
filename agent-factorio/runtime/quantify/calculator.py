"""Helmod-style backward production solver: outputs → machine counts and flows."""

from __future__ import annotations

import math

from .data import PrototypeData
from .models import (
    FlowEdge,
    MachineSpec,
    PlayerPreferences,
    ProductionLine,
    ProductionPlan,
    ProductionRequest,
    RecipeResolution,
    RecipeSpec,
    TransportSizing,
    UnresolvedItem,
)

_BAD_STATUSES = frozenset({"no_recipe", "cycle", "blocked"})


class ProductionCalculator:
    """Solve a production request deterministically, or report what cannot be solved."""

    def __init__(self, data: PrototypeData) -> None:
        self._data = data

    def solve(self, request: ProductionRequest) -> ProductionPlan:
        unresolved: list[UnresolvedItem] = []
        status: dict[str, str] = {}
        chosen: dict[str, RecipeSpec] = {}
        resolutions: dict[str, RecipeResolution] = {}
        order: list[str] = []

        def resolve(item: str, stack: frozenset[str]) -> str:
            if item in status:
                return status[item]
            if item in request.available_inputs:
                status[item] = "external"
                return "external"
            candidates = self._data.producing(item)
            explicit = request.recipe_choices.get(item)
            if explicit is not None and explicit not in candidates:
                raise ValueError(
                    f"recipe {explicit!r} does not produce item {item!r}"
                )
            if not candidates:
                status[item] = "no_recipe"
                unresolved.append(
                    UnresolvedItem(
                        item=item,
                        reason="no_recipe",
                        detail=f"no exported recipe produces {item!r}",
                    )
                )
                return "no_recipe"
            if item in stack:
                status[item] = "cycle"
                unresolved.append(
                    UnresolvedItem(
                        item=item,
                        reason="cycle",
                        detail=f"recipe cycle through {item!r}",
                    )
                )
                return "cycle"

            recipe_name = explicit if explicit is not None else candidates[0]
            recipe = self._data.recipes[recipe_name]
            alternatives = tuple(name for name in candidates if name != recipe_name)
            if explicit is not None:
                resolutions[item] = RecipeResolution(
                    item=item, recipe=recipe_name, reason="explicit",
                    alternatives=alternatives,
                )
            elif alternatives:
                resolutions[item] = RecipeResolution(
                    item=item, recipe=recipe_name, reason="default",
                    alternatives=alternatives,
                )

            child_stack = stack | {item}
            bad: list[tuple[str, str]] = []
            for ingredient in sorted(recipe.ingredients):
                reason = resolve(ingredient, child_stack)
                if reason in _BAD_STATUSES:
                    bad.append((ingredient, reason))
            if bad:
                # An in-progress item was already marked "cycle" deeper in the
                # recursion; keep that more precise reason instead of overwriting.
                if item not in status:
                    status[item] = "blocked"
                    detail = ", ".join(f"{name} ({reason})" for name, reason in bad)
                    unresolved.append(
                        UnresolvedItem(
                            item=item,
                            reason="blocked",
                            detail=f"unresolved ingredients of {item!r}: {detail}",
                        )
                    )
                return status[item]
            status[item] = "resolved"
            chosen[item] = recipe
            order.append(item)
            return "resolved"

        for output_item in request.outputs:
            resolve(output_item, frozenset())

        # Aggregate demand from outputs down the resolved recipe graph. Reverse
        # post-order processes every consumer before its ingredients, so each
        # item's demand is final when it is visited.
        demand: dict[str, float] = {
            item: float(rate) for item, rate in request.outputs.items()
        }
        for item in reversed(order):
            recipe = chosen[item]
            crafts_per_second = demand[item] / recipe.products[item]
            for ingredient, amount in sorted(recipe.ingredients.items()):
                if status.get(ingredient) == "resolved":
                    demand[ingredient] = demand.get(ingredient, 0.0) + (
                        crafts_per_second * amount
                    )

        raw_inputs: dict[str, float] = {}
        lines: list[ProductionLine] = []
        flows: list[FlowEdge] = []
        for item in sorted(order):
            recipe = chosen[item]
            machine = self._select_machine(recipe, request)
            crafts_per_second = demand[item] / recipe.products[item]
            exact = crafts_per_second * recipe.time_seconds / machine.crafting_speed
            inputs: dict[str, float] = {}
            outputs: dict[str, float] = {}
            for ingredient, amount in sorted(recipe.ingredients.items()):
                rate = crafts_per_second * amount
                inputs[ingredient] = rate
                if status.get(ingredient) == "external":
                    raw_inputs[ingredient] = raw_inputs.get(ingredient, 0.0) + rate
                    flows.append(
                        FlowEdge(
                            item=ingredient,
                            rate_per_second=rate,
                            from_group=f"input:{ingredient}",
                            to_group=f"line:{item}",
                        )
                    )
                else:
                    flows.append(
                        FlowEdge(
                            item=ingredient,
                            rate_per_second=rate,
                            from_group=f"line:{ingredient}",
                            to_group=f"line:{item}",
                        )
                    )
            for product, amount in sorted(recipe.products.items()):
                outputs[product] = crafts_per_second * amount
            lines.append(
                ProductionLine(
                    item=item,
                    recipe=recipe.name,
                    machine=machine.name,
                    machine_count=math.ceil(exact),
                    exact_machine_count=exact,
                    target_rate=demand[item],
                    inputs=inputs,
                    outputs=outputs,
                    resolution=resolutions.get(item),
                )
            )
        for output_item, rate in request.outputs.items():
            if status.get(output_item) == "resolved":
                flows.append(
                    FlowEdge(
                        item=output_item,
                        rate_per_second=rate,
                        from_group=f"line:{output_item}",
                        to_group=f"output:{output_item}",
                    )
                )

        for ingredient, needed in sorted(raw_inputs.items()):
            declared = request.available_inputs.get(ingredient)
            if declared is not None and declared < needed - 1e-9:
                unresolved.append(
                    UnresolvedItem(
                        item=ingredient,
                        reason="supply_shortfall",
                        detail=(
                            f"requires {needed}/s but only "
                            f"{declared}/s is declared for {ingredient!r}"
                        ),
                    )
                )

        produced: dict[str, float] = {}
        consumed: dict[str, float] = {}
        for line in lines:
            for product, rate in line.outputs.items():
                produced[product] = produced.get(product, 0.0) + rate
            for ingredient, rate in line.inputs.items():
                consumed[ingredient] = consumed.get(ingredient, 0.0) + rate
        net_outputs = {
            item: produced[item] - consumed.get(item, 0.0)
            for item in sorted(produced)
            if produced[item] - consumed.get(item, 0.0) > 1e-9
        }

        total_energy_kw = sum(
            self._data.machines[line.machine].energy_kw * line.machine_count
            for line in lines
        )
        outputs_status = {
            item: ("guaranteed" if status.get(item) == "resolved" else "unresolved")
            for item in request.outputs
        }
        assumptions = [
            "modules and beacons are not modeled (machine crafting_speed only)",
            "machine counts use exact rates; ceiling surplus is not rebalanced across lines",
            "byproducts are exported as surplus and not consumed by other lines",
        ]
        if raw_inputs:
            assumptions.append("external input supply is assumed as declared")

        return ProductionPlan(
            lines=tuple(lines),
            flows=tuple(flows),
            raw_inputs=raw_inputs,
            net_outputs=net_outputs,
            total_energy_kw=total_energy_kw,
            unresolved=tuple(unresolved),
            outputs_status=outputs_status,
            assumptions=tuple(assumptions),
        )

    def size_transport(
        self,
        plan: ProductionPlan,
        preferences: PlayerPreferences | None = None,
    ) -> tuple[TransportSizing, ...]:
        """Quantify belts (lanes per tier) and inserter counts on demand.

        Solved only when the caller needs it — the plan carries rates and
        flows; the derived belt/inserter quantities are computed here.
        """
        preferences = preferences or PlayerPreferences()
        tier_name = preferences.belt_tier
        tier_spec = self._data.belt_tiers.get(tier_name)
        if tier_spec is None:
            raise ValueError(
                f"belt tier {tier_name!r} is not in the exported game data"
            )
        lines_by_item = {line.item: line for line in plan.lines}
        inserter_name = preferences.inserter
        inserter_throughput = preferences.inserter_throughput_items_per_second

        transport: list[TransportSizing] = []
        for flow in plan.flows:
            throughput = tier_spec.throughput_items_per_second
            lanes = max(1, math.ceil(flow.rate_per_second / throughput - 1e-9))
            alternatives = {
                name: max(
                    1,
                    math.ceil(
                        flow.rate_per_second
                        / spec.throughput_items_per_second
                        - 1e-9
                    ),
                )
                for name, spec in sorted(self._data.belt_tiers.items())
            }
            inserter_count: int | None = None
            inserters_per_machine: int | None = None
            if (
                inserter_name is not None
                and inserter_throughput is not None
                and flow.to_group.startswith("line:")
            ):
                line = lines_by_item[flow.to_group.removeprefix("line:")]
                per_machine_rate = flow.rate_per_second / line.machine_count
                inserters_per_machine = max(
                    1,
                    math.ceil(per_machine_rate / inserter_throughput - 1e-9),
                )
                inserter_count = inserters_per_machine * line.machine_count
            transport.append(
                TransportSizing(
                    item=flow.item,
                    rate_per_second=flow.rate_per_second,
                    from_group=flow.from_group,
                    to_group=flow.to_group,
                    belt_tier=tier_name,
                    belt_lanes=lanes,
                    belt_utilization=flow.rate_per_second / throughput,
                    belt_alternatives=alternatives,
                    inserter_name=inserter_name,
                    inserters_per_machine=inserters_per_machine,
                    inserter_count=inserter_count,
                )
            )
        return transport

    def _select_machine(
        self, recipe: RecipeSpec, request: ProductionRequest
    ) -> MachineSpec:
        eligible = self._data.machines_for(recipe.category)
        explicit = request.machine_choices.get(recipe.name)
        if explicit is not None:
            machine = self._data.machines.get(explicit)
            if machine is None or recipe.category not in machine.categories:
                raise ValueError(
                    f"machine {explicit!r} is not eligible for recipe "
                    f"{recipe.name!r} (category {recipe.category!r})"
                )
            return machine
        preferred = request.preferences.machine
        if preferred is not None:
            machine = self._data.machines.get(preferred)
            if machine is None or recipe.category not in machine.categories:
                raise ValueError(
                    f"preferred machine {preferred!r} cannot craft category "
                    f"{recipe.category!r} required by recipe {recipe.name!r}"
                )
            return machine
        if not eligible:
            raise ValueError(
                f"no exported machine matches category {recipe.category!r} "
                f"required by recipe {recipe.name!r}"
            )
        return eligible[0]
