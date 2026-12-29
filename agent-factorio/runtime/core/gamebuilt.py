"""Game built-in types: the graded prototype interface."""

from __future__ import annotations

from typing import Annotated

from pydantic import Field

from ..models import FrozenModel

# Factorio's eight-way `defines.direction`, shared by every spec that carries
# one. It has to be a single definition: pydantic resolves a field-name
# collision between two bases by silently keeping one and discarding the
# other's constraints, so two independently declared `direction` fields would
# lose one set of bounds with no error.
Direction = Annotated[int, Field(ge=0, le=7)]


class TierSpec(FrozenModel):
    """One level of a graded type — e.g. one of the four belt tiers.

    `ordinal` is the position in the family's ladder, `prototype` the exported
    name it resolved from. Both come from game data, never hardcoded.
    """

    ordinal: int = Field(ge=0)
    prototype: str = Field(min_length=1)


class FacingSpec(FrozenModel):
    """An entity facing on the tile grid — Factorio's `defines.direction`.

    Eight facings numbered 0 to 7, stepping clockwise by 45° from north, so
    the four cardinal facings are the even values.

    The name-to-value mapping is deliberately not encoded here. It is not part
    of the exported prototype data, so asserting it would mean trusting memory
    over game data; settle it against a live game before adding any names.

    The field is `direction`, not `value`, because Factorio's own prototypes
    call it that and because this spec gets inherited — a bare `value` is
    ambiguous once it sits alongside a tier ordinal and a flow rate.
    """

    direction: Direction


class ItemSpec(FrozenModel):
    """An item or fluid prototype, identified by its exported name.

    Whether it moves on a belt or in a pipe follows from the prototype, so it
    is not stored here.
    """

    name: str = Field(min_length=1)


class FlowSpec(FrozenModel):
    """A substance moving at a rate — the atom of a production netlist.

    `item` names the item or fluid prototype that flows, taken from game data.
    Whether it needs a belt or a pipe follows from that prototype, so it is
    not stored here. The unit is in the field name: rates expressed without
    one are how a per-tick value gets read as per-second.

    `direction` is which way the substance moves on the grid, and is the same
    `Direction` type `FacingSpec` uses rather than a second declaration of it.
    On a transport the two denote one fact — a belt carries things the way it
    points — so sharing the type keeps `TransportSpec`'s multiple inheritance
    from silently dropping one of them.
    """

    item: str = Field(min_length=1)
    direction: Direction
    rate_per_second: float = Field(gt=0)
