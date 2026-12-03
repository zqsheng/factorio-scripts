"""Prototype data store loaded from the bridge mod's game-data export."""

from __future__ import annotations

import json
from collections.abc import Mapping
from pathlib import Path

from pydantic import Field

from ..models import FrozenModel
from .models import MachineSpec, RecipeSpec


class PrototypeData(FrozenModel):
    machines: dict[str, MachineSpec] = Field(default_factory=dict)
    recipes: dict[str, RecipeSpec] = Field(default_factory=dict)

    @classmethod
    def from_payload(cls, payload: Mapping[str, object]) -> "PrototypeData":
        machines_section = payload.get("machines", {})
        recipes_section = payload.get("recipes", {})
        if not isinstance(machines_section, Mapping) or not isinstance(
            recipes_section, Mapping
        ):
            raise ValueError("game data machines/recipes must be JSON objects")
        machines = {
            name: MachineSpec.model_validate({**spec, "name": name})
            for name, spec in machines_section.items()
        }
        recipes = {
            name: RecipeSpec.model_validate({**spec, "name": name})
            for name, spec in recipes_section.items()
        }
        return cls(machines=machines, recipes=recipes)

    @classmethod
    def load(cls, path: Path) -> "PrototypeData":
        try:
            raw = path.read_text(encoding="utf-8")
        except FileNotFoundError as exc:
            raise ValueError(f"game data file not found: {path}") from exc
        try:
            payload = json.loads(raw)
        except json.JSONDecodeError as exc:
            raise ValueError(f"game data is not valid JSON: {path}") from exc
        return cls.from_payload(payload)

    def producing(self, item: str) -> tuple[str, ...]:
        """Sorted recipe names whose products include `item` with a positive yield."""
        return tuple(
            sorted(
                name
                for name, recipe in self.recipes.items()
                if recipe.products.get(item, 0) > 0
            )
        )

    def machines_for(self, category: str) -> tuple[MachineSpec, ...]:
        """Sorted machines whose categories include `category`."""
        return tuple(
            sorted(
                (machine for machine in self.machines.values() if category in machine.categories),
                key=lambda machine: machine.name,
            )
        )
