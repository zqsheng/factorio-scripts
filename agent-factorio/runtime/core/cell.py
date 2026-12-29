"""The minimal layout unit."""

from __future__ import annotations

from pydantic import Field

from ..models import FrozenModel
from .building import Building
from .gamebuilt import FacingSpec, FlowSpec
from .geometry import Point


class Cell(FrozenModel):
    """The smallest unit of layout — a leaf that does not decompose further.

    `buildings` are the entities this cell places. A cell owns no tiles of its
    own: its footprint is the union of its buildings', derived rather than
    stored — the same rule `Node` follows for its children.

    `anchor` is the reference tile, in the cell's own local frame, that the
    buildings' tiles are expressed against. It is required rather than
    defaulted to the origin because a rotation has to turn about something:
    rotating a cell whose tiles start at (5,5) about (0,0) swings it somewhere
    else entirely. An abutting array likewise measures its step from the
    anchor, so without one neither placement is determined.

    `flow` and `facing` say what moves through the cell and which way it
    points; both are absent when the cell is inert structure rather than a
    machine or a transport.
    """

    anchor: Point
    buildings: tuple[Building, ...] = Field(min_length=1)
    flow: FlowSpec | None = None
    facing: FacingSpec | None = None
