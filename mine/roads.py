"""Undirected haul-road network with endpoint snapping and Dijkstra routing."""
from __future__ import annotations

import heapq
import math
from numbers import Integral
from typing import Sequence

from .route import Route


def _project_point_to_segment(
    px: float, py: float, ax: float, ay: float, bx: float, by: float
) -> tuple[float, float, float, float]:
    """Return (proj_x, proj_y, dist, t) for projection of (px, py) onto segment (a, b)."""
    dx = bx - ax
    dy = by - ay
    seg_len2 = dx * dx + dy * dy
    if seg_len2 <= 1e-18:
        return ax, ay, math.hypot(px - ax, py - ay), 0.0
    t = ((px - ax) * dx + (py - ay) * dy) / seg_len2
    t = min(max(t, 0.0), 1.0)
    qx = ax + t * dx
    qy = ay + t * dy
    return qx, qy, math.hypot(px - qx, py - qy), t


class RoadNetwork:
    """Graph of 2-D road nodes (x, y) and undirected edges weighted by length."""

    def __init__(self, snap_m: float = 15.0):
        if snap_m < 0:
            raise ValueError("snap_m must be non-negative")
        self.snap_m = float(snap_m)
        self.nodes: dict[int, tuple[float, float]] = {}
        self.adj: dict[int, dict[int, float]] = {}
        self.roads: dict[int, list[int]] = {}
        self._next_node_id = 0
        self._next_road_id = 1
        self._path_cache: dict[tuple[int, int], Route | None] = {}
        self._version: int = 0

    @classmethod
    def from_config(cls, cfg: dict) -> "RoadNetwork":
        return cls(cfg["roads"]["snap_m"])

    def _add_node(self, x: float, y: float) -> int:
        nid = self._next_node_id
        self._next_node_id += 1
        self.nodes[nid] = (float(x), float(y))
        self.adj[nid] = {}
        self._path_cache.clear()
        self._version += 1
        return nid

    def _add_edge(self, u: int, v: int) -> None:
        if u == v:
            return
        ux, uy = self.nodes[u]
        vx, vy = self.nodes[v]
        w = math.hypot(vx - ux, vy - uy)
        self.adj[u][v] = w
        self.adj[v][u] = w
        self._path_cache.clear()
        self._version += 1

    def nearest_node(self, x: float, y: float, max_dist: float | None = None) -> int | None:
        """Return the id of the closest node within max_dist (or any distance if None)."""
        x, y = float(x), float(y)
        best_id: int | None = None
        best_d = math.inf
        for nid, (nx, ny) in self.nodes.items():
            d = math.hypot(nx - x, ny - y)
            if (max_dist is None or d <= max_dist + 1e-9) and d < best_d:
                best_d = d
                best_id = nid
        return best_id

    def split_at(self, x: float, y: float, max_dist: float | None = None) -> int | None:
        """Split the nearest existing road segment within max_dist at its closest point to (x, y).

        Returns the junction node id (reusing an existing endpoint if the closest
        point coincides with a vertex), or None if no segment is within max_dist.
        """
        x, y = float(x), float(y)
        limit = self.snap_m if max_dist is None else float(max_dist)

        best: tuple[float, int, int, float, float] | None = None
        seen_edges: set[tuple[int, int]] = set()
        for u, nbrs in self.adj.items():
            ux, uy = self.nodes[u]
            for v in nbrs:
                edge = (u, v) if u < v else (v, u)
                if edge in seen_edges:
                    continue
                seen_edges.add(edge)
                vx, vy = self.nodes[v]
                qx, qy, dist, _ = _project_point_to_segment(x, y, ux, uy, vx, vy)
                if dist <= limit + 1e-9 and (best is None or dist < best[0]):
                    best = (dist, u, v, qx, qy)

        if best is None:
            return None

        _, u, v, qx, qy = best
        ux, uy = self.nodes[u]
        vx, vy = self.nodes[v]
        if math.hypot(qx - ux, qy - uy) <= 1e-6:
            return u
        if math.hypot(qx - vx, qy - vy) <= 1e-6:
            return v

        w = self._add_node(qx, qy)
        self.adj[u].pop(v, None)
        self.adj[v].pop(u, None)
        self._add_edge(u, w)
        self._add_edge(w, v)

        for rid, rnodes in self.roads.items():
            updated: list[int] = [rnodes[0]]
            for a, b in zip(rnodes, rnodes[1:]):
                if (a == u and b == v) or (a == v and b == u):
                    updated.append(w)
                updated.append(b)
            self.roads[rid] = updated

        return w

    def add_road(self, points: Sequence[Sequence[float]]) -> int:
        """Add a polyline road and return its road_id.

        End points within snap_m of an existing node or road vertex join that
        node instead of creating a new one; if not near a vertex but within
        snap_m of an existing road segment, that segment is split at the
        nearest point to form a T-junction.
        """
        pts = [(float(x), float(y)) for x, y in points]
        if len(pts) < 2:
            raise ValueError("a road needs at least two (x, y) points")

        # Check snapping against existing vertices first, then segment splits,
        # before inserting any new vertices so a short road cannot collapse onto itself.
        snap_start = self.nearest_node(pts[0][0], pts[0][1], self.snap_m)
        snap_end = self.nearest_node(pts[-1][0], pts[-1][1], self.snap_m)
        if snap_start is None:
            snap_start = self.split_at(pts[0][0], pts[0][1], self.snap_m)
        if snap_end is None:
            snap_end = self.split_at(pts[-1][0], pts[-1][1], self.snap_m)

        road_nodes: list[int] = []
        last = len(pts) - 1
        for idx, (x, y) in enumerate(pts):
            if idx == 0 and snap_start is not None:
                nid = snap_start
            elif idx == last and snap_end is not None:
                nid = snap_end
            else:
                nid = self._add_node(x, y)
            road_nodes.append(nid)

        for u, v in zip(road_nodes, road_nodes[1:]):
            self._add_edge(u, v)

        road_id = self._next_road_id
        self._next_road_id += 1
        self.roads[road_id] = road_nodes
        return road_id

    def remove_road(self, road_id: int) -> bool:
        """Remove a road by id and rebuild the remaining graph cleanly."""
        rid = int(road_id)
        if rid not in self.roads:
            return False
        kept = [
            (k, [self.nodes[nid] for nid in rnodes])
            for k, rnodes in sorted(self.roads.items())
            if k != rid
        ]
        saved_next_id = self._next_road_id
        self.nodes.clear()
        self.adj.clear()
        self.roads.clear()
        self._path_cache.clear()
        self._version += 1
        self._next_node_id = 0
        for k, pts in kept:
            self._next_road_id = k
            self.add_road(pts)
        self._next_road_id = saved_next_id
        return True

    def replace_road(self, road_id: int, points: Sequence[Sequence[float]]) -> bool:
        """Replace a road's waypoints in-place, preserving every existing road_id."""
        rid = int(road_id)
        if rid not in self.roads:
            return False
        new_pts = [(float(x), float(y)) for x, y in points]
        if len(new_pts) < 2:
            raise ValueError("a road needs at least two (x, y) points")
        kept = [
            (k, new_pts if k == rid else [self.nodes[nid] for nid in rnodes])
            for k, rnodes in sorted(self.roads.items())
        ]
        saved_next_id = self._next_road_id
        self.nodes.clear()
        self.adj.clear()
        self.roads.clear()
        self._path_cache.clear()
        self._version += 1
        self._next_node_id = 0
        for k, pts in kept:
            self._next_road_id = k
            self.add_road(pts)
        self._next_road_id = saved_next_id
        return True

    def _resolve_node(self, target: int | Sequence[float], max_dist: float | None) -> int | None:
        if isinstance(target, Integral) and not isinstance(target, bool):
            nid = int(target)
            return nid if nid in self.nodes else None
        x, y = target
        limit = self.snap_m if max_dist is None else max_dist
        return self.nearest_node(x, y, limit)

    def shortest_path(
        self,
        a: int | Sequence[float],
        b: int | Sequence[float],
        max_dist: float | None = None,
    ) -> Route | None:
        """Return the shortest Route between nodes or (x, y) points a and b, or None."""
        start = self._resolve_node(a, max_dist)
        goal = self._resolve_node(b, max_dist)
        if start is None or goal is None:
            return None

        cache_key = (start, goal)
        if cache_key in self._path_cache:
            return self._path_cache[cache_key]

        dist: dict[int, float] = {start: 0.0}
        prev: dict[int, int] = {}
        heap: list[tuple[float, int]] = [(0.0, start)]
        while heap:
            d, u = heapq.heappop(heap)
            if u == goal:
                path = [goal]
                while path[-1] != start:
                    path.append(prev[path[-1]])
                path.reverse()
                coords = [self.nodes[n] for n in path]
                if len(coords) == 1:
                    coords.append(coords[0])
                route = Route(coords)
                self._path_cache[cache_key] = route
                return route
            if d > dist[u]:
                continue
            for v, w in self.adj[u].items():
                nd = d + w
                if nd < dist.get(v, math.inf):
                    dist[v] = nd
                    prev[v] = u
                    heapq.heappush(heap, (nd, v))
        self._path_cache[cache_key] = None
        return None

    def to_list(self) -> list[list[list[float]]]:
        """List of polylines for the browser: [[[x, y], ...], ...]."""
        return [
            [[round(self.nodes[nid][0], 3), round(self.nodes[nid][1], 3)] for nid in road_nodes]
            for road_nodes in self.roads.values()
        ]
