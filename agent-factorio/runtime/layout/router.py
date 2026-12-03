"""Belt layout routing engine ported from the layout-optimizer project."""

from __future__ import annotations

from collections.abc import Iterable

from .grid import Grid, Point, a_star, manhattan
from .models import BeltKind, BeltNetwork, BeltPath, Lab, LabKind, Link


class LayoutPlanningError(ValueError):
    """Raised when a belt layout cannot be routed or placed."""


class LayoutOptimizer:
    """Route belt links across a fixed grid, one shortest path at a time."""

    def __init__(
        self, width: int, height: int, obstacles: Iterable[Point] | None = None
    ):
        self.grid = Grid(width, height, obstacles)
        self.links: list[Link] = []
        self.labs: list[Lab] = []

    def _is_footprint_free(self, footprint: Iterable[Point]) -> bool:
        for point in footprint:
            if not self.grid.contains(point):
                return False
            if point in self.grid.obstacles or point in self.grid.occupied:
                return False
        return True

    def find_free_position_for_lab(
        self,
        desired_pos: Point,
        lab_kind: LabKind = LabKind.STANDARD,
        dimensions: tuple[int, int] | None = None,
        max_search_radius: int = 10,
    ) -> Point | None:
        """Search outward for a free top-left placement for a lab footprint."""
        x0, y0 = desired_pos
        for radius in range(max_search_radius + 1):
            for dx in range(-radius, radius + 1):
                for dy in range(-radius, radius + 1):
                    candidate = (x0 + dx, y0 + dy)
                    lab = Lab(
                        position=candidate, lab_kind=lab_kind, dimensions=dimensions
                    )
                    if self._is_footprint_free(lab.footprint()):
                        return candidate
        return None

    def add_link(
        self,
        source: Point,
        target: Point,
        name: str = "",
        belt_kind: BeltKind = BeltKind.YELLOW,
    ) -> None:
        self.links.append(
            Link(source=source, target=target, name=name or f"{source}->{target}", belt_kind=belt_kind)
        )

    def add_lab(self, position: Point, lab_kind: LabKind = LabKind.STANDARD) -> None:
        """Place a lab and reserve its footprint so routing avoids it."""
        lab = Lab(position=position, lab_kind=lab_kind)
        if not self._is_footprint_free(lab.footprint()):
            raise LayoutPlanningError(
                f"Lab footprint at {position} overlaps reserved tiles"
            )
        self.labs.append(lab)
        self.grid.obstacles.update(lab.footprint())

    def add_lab_obj(
        self, lab: Lab, auto_place: bool = False, max_search_radius: int = 10
    ) -> None:
        if not self._is_footprint_free(lab.footprint()):
            if auto_place:
                new_pos = self.find_free_position_for_lab(
                    lab.position, lab.lab_kind, lab.dimensions, max_search_radius
                )
                if new_pos is None:
                    raise LayoutPlanningError("No free position found to place lab")
                lab = lab.model_copy(update={"position": new_pos})
            else:
                raise LayoutPlanningError("Lab footprint overlaps reserved tiles")
        self.labs.append(lab)
        self.grid.obstacles.update(lab.footprint())

    def optimize(self) -> BeltNetwork:
        ordered_links = sorted(
            self.links, key=lambda link: manhattan(link.source, link.target)
        )
        paths: list[BeltPath] = []

        for link in ordered_links:
            temp_grid = Grid(self.grid.width, self.grid.height, self.grid.obstacles)
            temp_grid.occupied = set(self.grid.occupied)
            path_points = a_star(temp_grid, link.source, link.target)
            if path_points is None:
                raise LayoutPlanningError(
                    f"No path found for link {link.name} from {link.source} to {link.target}"
                )

            self.grid.reserve(path_points)
            paths.append(
                BeltPath.from_path(
                    link.source, link.target, path_points, belt_kind=link.belt_kind
                )
            )

        return BeltNetwork(paths=paths)

    def render(self, belt_network: BeltNetwork) -> str:
        paths = {
            f"{path.source}->{path.target}": list(path.full_path)
            for path in belt_network.paths
        }
        return self.grid.render(self.links, paths, labs=self.labs)
