"""Belt layout routing engine ported from the layout-optimizer project."""

from __future__ import annotations

from collections.abc import Iterable

from .grid import Grid, Point, a_star, manhattan
from .models import Building, FlowJunction, FlowNetwork, FlowPath, Inserter, Link


class LayoutPlanningError(ValueError):
    """Raised when a belt layout cannot be routed or placed."""


class LayoutOptimizer:
    """Route belt links across a fixed grid, one shortest path at a time."""

    def __init__(
        self, width: int, height: int, obstacles: Iterable[Point] | None = None
    ):
        self.grid = Grid(width, height, obstacles)
        self.links: list[Link] = []
        self.buildings: list[Building] = []
        self.inserters: list[Inserter] = []
        self.junctions: list[FlowJunction] = []

    def _is_footprint_free(self, footprint: Iterable[Point]) -> bool:
        for point in footprint:
            if not self.grid.contains(point):
                return False
            if point in self.grid.obstacles or point in self.grid.occupied:
                return False
        return True

    def find_free_position(
        self,
        desired_pos: Point,
        width: int,
        height: int,
        max_search_radius: int = 10,
    ) -> Point | None:
        """Search outward for a free top-left placement for a footprint."""
        x0, y0 = desired_pos
        for radius in range(max_search_radius + 1):
            for dx in range(-radius, radius + 1):
                for dy in range(-radius, radius + 1):
                    candidate = (x0 + dx, y0 + dy)
                    building = Building(position=candidate, dimensions=(width, height))
                    if self._is_footprint_free(building.footprint()):
                        return candidate
        return None

    def add_link(
        self,
        source: Point,
        target: Point,
        name: str = "",
        tier: str = "yellow",
    ) -> None:
        self.links.append(
            Link(
                source=source,
                target=target,
                name=name or f"{source}->{target}",
                tier=tier,
            )
        )

    def add_building(
        self,
        *,
        position: Point,
        width: int,
        height: int,
        name: str = "",
    ) -> Building:
        """Place a building footprint and reserve it so routing avoids it."""
        building = Building(name=name, position=position, dimensions=(width, height))
        if not self._is_footprint_free(building.footprint()):
            raise LayoutPlanningError(
                f"building footprint at {position} overlaps reserved tiles"
            )
        self.buildings.append(building)
        self.grid.obstacles.update(building.footprint())
        return building

    def add_inserter(self, inserter: Inserter) -> None:
        self.inserters.append(inserter)

    def add_junction(self, junction: FlowJunction) -> None:
        """Place a splitter/merger and reserve its footprint."""
        building = Building(
            name=junction.name,
            position=junction.position,
            dimensions=junction.dimensions,
        )
        if not self._is_footprint_free(building.footprint()):
            raise LayoutPlanningError(
                f"junction footprint at {junction.position} overlaps reserved tiles"
            )
        self.junctions.append(junction)
        self.grid.obstacles.update(building.footprint())

    def optimize(self) -> FlowNetwork:
        ordered_links = sorted(
            self.links, key=lambda link: manhattan(link.source, link.target)
        )
        paths: list[FlowPath] = []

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
                FlowPath.from_path(
                    link.source, link.target, path_points, tier=link.tier
                )
            )

        return FlowNetwork(
            paths=paths,
            inserters=tuple(self.inserters),
            junctions=tuple(self.junctions),
        )

    def render(self, flow_network: FlowNetwork) -> str:
        paths = {
            f"{path.source}->{path.target}": list(path.full_path)
            for path in flow_network.paths
        }
        return self.grid.render(self.links, paths, buildings=self.buildings)
