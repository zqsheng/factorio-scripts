"""The recursive layout node."""

from __future__ import annotations

from pydantic import Field

from ..models import FrozenModel
from .cell import Cell
from .geometry import AtomicTransform, Identity


class Node(FrozenModel):
    """A recursive composition: one atomic transform over children.

    A node carries one atomic transform and nests zero or more child nodes, so
    a composition of transforms is expressed by depth: what applies to a leaf
    is the chain of its ancestors' atoms, innermost last. No composite
    transform type is needed, and none of the four atoms is privileged.

    `cell` is what this node itself places, and is set on leaves. `children`
    is what it contains. A node with neither is empty; a node with both places
    a cell and groups children around it.

    A node owns no tiles — the region it covers is derived from its children,
    which is an operation and so lives with the code that needs it.
    """

    transform: AtomicTransform = Field(default_factory=Identity)
    children: tuple[Node, ...] = ()
    cell: Cell | None = None


Node.model_rebuild()
