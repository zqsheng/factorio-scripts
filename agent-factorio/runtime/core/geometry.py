"""Grid geometry: the atomic 2D rigid transforms.

Data definitions only. Operations on these values — composing transforms,
applying them to points — live with the code that uses them, not here.
"""

from __future__ import annotations

from typing import Literal

from ..models import FrozenModel

Point = tuple[int, int]

# Only quarter turns map the integer lattice onto itself, so a grid rigid
# transform cannot rotate by an arbitrary angle.
QuarterTurn = Literal[0, 90, 180, 270]

# The four mirror lines of the square grid — the reflections in D4.
Axis = Literal["x", "y", "diagonal", "antidiagonal"]


# The four atomic 2D rigid transforms. A glide reflection is a fourth isometry
# *type* but is deliberately absent: it is a reflection composed with a
# translation along its own axis, so it is built from two of these rather than
# being atomic itself.
#
# Reflection is the deepest atom. Identity needs none, two reflections across
# parallel lines give a translation, two across intersecting lines give a
# rotation, and three give a glide reflection.


class Identity(FrozenModel):
    """Leave every point where it is — the trivial rigid transform.

    The neutral element of the isometry group: composing it with any transform
    yields that transform unchanged, and it is its own inverse.
    """


class Translation(FrozenModel):
    """Slide every point by a fixed vector, preserving orientation."""

    offset: Point


class Rotation(FrozenModel):
    """Turn about the origin, preserving orientation.

    Degrees are counter-clockwise; a y-down rendering does not change the
    value, only how it looks.
    """

    degrees: QuarterTurn = 0


class Reflection(FrozenModel):
    """Flip across a line through the origin, reversing orientation.

    `"x"` and `"y"` are the coordinate axes, `"diagonal"` is y = x (a
    transpose, swapping the two coordinates) and `"antidiagonal"` is y = -x.
    """

    axis: Axis


# One atomic step. A composition of atoms is a sequence of these, which a
# recursive structure expresses by nesting rather than by a composite type.
# Named for what it is — an atom of *what* is not obvious at a use site, and
# `Transform` is left free for the general concept, a composition of atoms.
AtomicTransform = Identity | Translation | Rotation | Reflection
