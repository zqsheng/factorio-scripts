"""A placed entity."""

from __future__ import annotations

from pydantic import Field

from ..models import FrozenModel
from .geometry import Point


class Building(FrozenModel):
    """An entity placed on the grid.

    Placement is what makes it an obstacle: the tiles it occupies cannot be
    built on or routed through again, so no separate obstruction type is
    needed. In Factorio everything that blocks is an entity — rocks, trees,
    water, and machines alike.

    `tiles` lists the occupied squares directly instead of bounding them,
    because footprints are not always contiguous. An underground belt occupies
    only its two endpoints and the buried run between them stays buildable, so
    bounding the pair would block every tile in the gap. The same holds for a
    cluster of rocks or an L-shaped belt run.

    `prototype` names the entity in the exported game data.
    """

    tiles: tuple[Point, ...] = Field(min_length=1)
    prototype: str | None = None
