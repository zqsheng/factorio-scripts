"""Transport entities: what moves a flow across the grid."""

from __future__ import annotations

from .gamebuilt import FacingSpec, FlowSpec, TierSpec


class TransportSpec(TierSpec, FacingSpec, FlowSpec):
    """A placed transport: a tier of entity, facing a direction, carrying a flow.

    Inherits all three specs, so the merged description is `ordinal` and
    `prototype` from the tier ladder, `direction` from the facing, and `item`
    and `rate_per_second` from the flow. The field names have to stay
    unambiguous under merging, which is why the facing field is `direction`
    rather than `value`.

    `rate_per_second` is the load this transport carries, not the capacity its
    tier allows — a tier-1 belt rated for 15/s may be carrying 3/s. Capacity
    follows from `ordinal` through the tier's game data.
    """


class Belt(TransportSpec):
    """A continuous transport: items move along it unaided, once placed."""


class Inserter(TransportSpec):
    """A swinging transport: picks up at one tile and drops at another."""
