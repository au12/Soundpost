"""Exact wall measurement.

A wall is the true 3-D distance from a pocket to the nearest point that is
not solid figure: the outside surface, the bed side, or a cavity the model
already had. Two independent methods are used and must agree:

  * `wall()`  - exact minimum distance between the pocket and the "air"
                (everything around and inside the figure that isn't solid),
                from the geometry kernel.
  * `sides()` - exact point-to-triangle distances from a dense sampling of
                the pocket surface, which also says which side is thinnest
                and where.

Cost matters here: the kernel's distance query slows down sharply with mesh
density and with how far it is asked to look. So searching is done against a
lightly simplified copy of the surface ("fast"), measurements only ever look
at the air near the pocket, and the exact query is told to look no further
than it needs to.
"""
from __future__ import annotations

from dataclasses import dataclass

import numpy as np
from manifold3d import Manifold
from scipy.spatial import cKDTree

from .solid import mesh_arrays
from .spec import WALL_CAP

SEGMENTS = 128
FAST_SEGMENTS = 32
SIDES = ("front", "back", "left", "right", "top", "bottom")

# Walls at least this thick are far from any threshold; for them the reading
# from the lightly simplified surface (good to a few hundredths of a
# millimetre) is reported as is. Anything thinner is measured on the real one.
EXACT_BELOW = 2.5


def cylinder(x: float, y: float, z0: float, radius: float, height: float, segments: int = SEGMENTS) -> Manifold:
    """A vertical pocket. The polygon is drawn around the circle, not inside
    it, so the pocket is never smaller than its nominal diameter."""
    r = radius / np.cos(np.pi / segments)
    return Manifold.cylinder(height, r, quality=segments).translate([float(x), float(y), float(z0)])


def closest_on_triangles(p: np.ndarray, a: np.ndarray, b: np.ndarray, c: np.ndarray) -> np.ndarray:
    """Closest point on triangle (a, b, c) to p, row by row (Ericson,
    Real-Time Collision Detection, 5.1.5)."""
    ab, ac, ap = b - a, c - a, p - a
    d1 = np.einsum("ij,ij->i", ab, ap)
    d2 = np.einsum("ij,ij->i", ac, ap)
    bp = p - b
    d3 = np.einsum("ij,ij->i", ab, bp)
    d4 = np.einsum("ij,ij->i", ac, bp)
    cp = p - c
    d5 = np.einsum("ij,ij->i", ab, cp)
    d6 = np.einsum("ij,ij->i", ac, cp)
    vc = d1 * d4 - d3 * d2
    vb = d5 * d2 - d1 * d6
    va = d3 * d6 - d5 * d4

    out = np.empty_like(p)
    done = np.zeros(len(p), dtype=bool)

    def put(mask, value):
        m = mask & ~done
        out[m] = value[m] if value.ndim == 2 else value
        done[m] = True

    with np.errstate(divide="ignore", invalid="ignore"):
        put((d1 <= 0) & (d2 <= 0), a)
        put((d3 >= 0) & (d4 <= d3), b)
        put((vc <= 0) & (d1 >= 0) & (d3 <= 0), a + (d1 / (d1 - d3))[:, None] * ab)
        put((d6 >= 0) & (d5 <= d6), c)
        put((vb <= 0) & (d2 >= 0) & (d6 <= 0), a + (d2 / (d2 - d6))[:, None] * ac)
        w = (d4 - d3) / ((d4 - d3) + (d5 - d6))
        put((va <= 0) & ((d4 - d3) >= 0) & ((d5 - d6) >= 0), b + w[:, None] * (c - b))
        denom = va + vb + vc
        v = vb / denom
        w2 = vc / denom
        put(np.ones(len(p), dtype=bool), a + v[:, None] * ab + w2[:, None] * ac)
    return out


def _pocket_samples(x: float, y: float, z0: float, radius: float, height: float, step: float = 0.2):
    """Points on the pocket surface with the side each belongs to."""
    n_th = max(48, int(np.ceil(2 * np.pi * radius / step)))
    th = np.linspace(0, 2 * np.pi, n_th, endpoint=False)
    n_z = max(2, int(np.ceil(height / step)) + 1)
    zs = np.linspace(z0, z0 + height, n_z)
    tt, zz = np.meshgrid(th, zs)
    side_pts = np.c_[x + radius * np.cos(tt).ravel(), y + radius * np.sin(tt).ravel(), zz.ravel()]
    # Front is -Y, back +Y, left -X, right +X (seen from the front).
    cx, sy = np.cos(tt).ravel(), np.sin(tt).ravel()
    side_lab = np.where(
        np.abs(cx) >= np.abs(sy), np.where(cx > 0, 3, 2), np.where(sy > 0, 1, 0)
    )

    rings = np.linspace(0, radius, max(2, int(np.ceil(radius / step)) + 1))
    cap = [np.array([[0.0, 0.0]])]
    for r in rings[1:]:
        n = max(8, int(np.ceil(2 * np.pi * r / step)))
        a = np.linspace(0, 2 * np.pi, n, endpoint=False)
        cap.append(np.c_[r * np.cos(a), r * np.sin(a)])
    cap_xy = np.vstack(cap)
    top = np.c_[x + cap_xy[:, 0], y + cap_xy[:, 1], np.full(len(cap_xy), z0 + height)]
    bot = np.c_[x + cap_xy[:, 0], y + cap_xy[:, 1], np.full(len(cap_xy), z0)]
    pts = np.vstack([side_pts, top, bot])
    lab = np.r_[side_lab, np.full(len(top), 4), np.full(len(bot), 5)]
    return pts, lab


@dataclass
class SideWalls:
    minimum: float                     # thinnest wall anywhere (capped at WALL_CAP)
    by_side: dict[str, float]          # thinnest wall per side (capped)
    thin_side: str
    thin_point: np.ndarray             # on the pocket
    thin_surface: np.ndarray           # the outside point nearest to it
    capped: bool                       # True if every wall is at least WALL_CAP
    outside: float = 0.0               # share of the pocket surface that is outside the figure
    breakout_side: str | None = None   # which way it sticks out, if it does


def _air_around(solid: Manifold, bounds) -> Manifold:
    x0, y0, z0, x1, y1, z1 = bounds
    return Manifold.cube([x1 - x0, y1 - y0, z1 - z0]).translate([x0, y0, z0]) - solid


class Measurer:
    """Wall measurements against one figure (in the print frame).

    `low` is the real figure below `z_cut`; `light` is a lightly simplified
    copy of the same thing used for searching (pass None to search on the
    real one, which is fine for small meshes)."""

    def __init__(self, low: Manifold, z_cut: float, was_cut: bool, light: Manifold | None = None):
        x0, y0, z0, x1, y1, z1 = low.bounding_box()
        pad = WALL_CAP + 1.5
        # Where the figure was cut off above the pockets' reach, stop the air
        # box just short of the cut so the cut face isn't taken for a surface.
        top = z_cut - 0.01 if was_cut else z1 + pad
        self._bounds = (x0 - pad, y0 - pad, z0 - pad, x1 + pad, y1 + pad, top)
        self.air = _air_around(low, self._bounds)
        self.air_fast = self.air if light is None else _air_around(light, self._bounds)
        self.calls = 0

    def inside_box(self, x: float, y: float, z0: float, radius: float, height: float) -> bool:
        """False if the pocket pokes out of the region that was examined, in
        which case it is certainly not sealed inside the figure."""
        bx0, by0, bz0, bx1, by1, bz1 = self._bounds
        return (
            bx0 < x - radius and x + radius < bx1
            and by0 < y - radius and y + radius < by1
            and bz0 < z0 and z0 + height < bz1
        )

    def local(self, x: float, y: float, z0: float, radius: float, height: float, travel: float = 1.5) -> "LocalWall":
        """Measurements for pocket positions within `travel` of (x, y) at
        this height, against only the air near the pocket. That gives the
        same answer for any wall under WALL_CAP, far faster on dense meshes."""
        return LocalWall(self, x, y, z0, radius, height, travel)

    def wall(self, x: float, y: float, z0: float, radius: float, height: float) -> float:
        """Thinnest wall around a pocket: 0 if it breaks out, WALL_CAP if it
        is at least that thick everywhere."""
        return self.local(x, y, z0, radius, height, travel=0.0).wall(x, y)

    def sides(self, x: float, y: float, z0: float, radius: float, height: float) -> SideWalls:
        reach = WALL_CAP + 1.0
        lo = np.array([x - radius - reach, y - radius - reach, z0 - reach])
        hi = np.array([x + radius + reach, y + radius + reach, z0 + height + reach])
        # The per-side breakdown is read off the lightly simplified surface
        # (the headline wall comes from wall(), on the real one).
        local = self.air_fast ^ Manifold.cube((hi - lo).tolist()).translate(lo.tolist())
        pts, lab = _pocket_samples(x, y, z0, radius, height)
        dist = np.full(len(pts), WALL_CAP)
        near = pts.copy()

        if not local.is_empty():
            V, F = mesh_arrays(local.refine_to_length(0.75))
            tri = V[F]
            # Drop the faces of the clipping box itself (they lie exactly on
            # its planes and are not surfaces of the figure), and slivers.
            drop = np.zeros(len(F), dtype=bool)
            for ax in range(3):
                for bound in (lo[ax], hi[ax]):
                    drop |= np.all(np.abs(tri[:, :, ax] - bound) < 1e-7, axis=1)
            area2 = np.linalg.norm(np.cross(tri[:, 1] - tri[:, 0], tri[:, 2] - tri[:, 0]), axis=1)
            drop |= area2 < 1e-12
            F = F[~drop]
            if len(F):
                a, b, c = V[F[:, 0]], V[F[:, 1]], V[F[:, 2]]
                cen = (a + b + c) / 3
                rho = float(np.sqrt(np.max(np.maximum.reduce([
                    ((a - cen) ** 2).sum(1), ((b - cen) ** 2).sum(1), ((c - cen) ** 2).sum(1)
                ]))))
                tree = cKDTree(cen)
                _, i0 = tree.query(pts)
                q0 = closest_on_triangles(pts, a[i0], b[i0], c[i0])
                ub = np.linalg.norm(q0 - pts, axis=1)
                dist = np.minimum(ub, WALL_CAP)
                near = q0
                # Only points that could be nearer than the cap need the
                # exact search; do it in chunks to bound memory.
                todo = np.flatnonzero(ub < WALL_CAP + rho)
                for s0 in range(0, len(todo), 400):
                    sel = todo[s0:s0 + 400]
                    lists = tree.query_ball_point(pts[sel], ub[sel] + rho + 1e-9)
                    counts = np.fromiter((len(q) for q in lists), dtype=np.int64, count=len(lists))
                    if not counts.sum():
                        continue
                    pi = np.repeat(sel, counts)
                    ti = np.fromiter((t for q in lists for t in q), dtype=np.int64, count=int(counts.sum()))
                    q = closest_on_triangles(pts[pi], a[ti], b[ti], c[ti])
                    dd = np.linalg.norm(q - pts[pi], axis=1)
                    order = np.lexsort((dd, pi))
                    first = order[np.r_[True, pi[order][1:] != pi[order][:-1]]]
                    better = dd[first] < dist[pi[first]]
                    win = first[better]
                    dist[pi[win]] = dd[win]
                    near[pi[win]] = q[win]

        dist = np.minimum(dist, WALL_CAP)
        # A wall belongs to the side its nearest outside point lies on, as
        # seen from the pocket: straight up or down counts as top or bottom,
        # otherwise it is front (-Y), back (+Y), left (-X) or right (+X).
        v = near - pts
        ax, ay, az = np.abs(v[:, 0]), np.abs(v[:, 1]), np.abs(v[:, 2])
        way = np.where(
            (az >= ax) & (az >= ay), np.where(v[:, 2] > 0, 4, 5),
            np.where(ax >= ay, np.where(v[:, 0] > 0, 3, 2), np.where(v[:, 1] > 0, 1, 0)),
        )
        way = np.where(dist >= WALL_CAP - 1e-9, -1, way)
        by_side = {
            name: float(dist[way == k].min()) if np.any(way == k) else WALL_CAP
            for k, name in enumerate(SIDES)
        }
        k = int(np.argmin(dist))
        # Does any of the pocket stick out of the figure, and which way?
        in_air = np.asarray(self.air.winding_number(np.ascontiguousarray(pts))) != 0
        breakout = None
        if in_air.any():
            d = pts[in_air].mean(axis=0) - np.array([x, y, z0 + height / 2])
            d[2] /= max(height / (2 * radius), 1.0)       # judge a tall pocket by shape, not length
            a = np.abs(d)
            if a[2] >= a[0] and a[2] >= a[1]:
                breakout = "top" if d[2] > 0 else "bottom"
            elif a[0] >= a[1]:
                breakout = "right" if d[0] > 0 else "left"
            else:
                breakout = "back" if d[1] > 0 else "front"
        return SideWalls(
            minimum=float(dist[k]),
            by_side=by_side,
            thin_side=SIDES[int(way[k])] if way[k] >= 0 else "front",
            thin_point=pts[k],
            thin_surface=near[k],
            capped=bool(dist[k] >= WALL_CAP - 1e-9),
            outside=float(in_air.mean()),
            breakout_side=breakout,
        )


class LocalWall:
    def __init__(self, parent: Measurer, x, y, z0, radius, height, travel):
        self.parent = parent
        self.x, self.y, self.z0, self.radius, self.height, self.travel = x, y, z0, radius, height, travel
        reach = radius + WALL_CAP + 1.0 + travel
        self._box = Manifold.cube([2 * reach, 2 * reach, height + 2 * WALL_CAP + 2.0]).translate(
            [x - reach, y - reach, z0 - WALL_CAP - 1.0]
        )
        self._exact_air: Manifold | None = None
        self._fast_air: Manifold | None = None

    def _in_range(self, x: float, y: float) -> bool:
        return abs(x - self.x) <= self.travel + 1e-9 and abs(y - self.y) <= self.travel + 1e-9

    def _measure(self, air: Manifold, x: float, y: float, segments: int, limit: float) -> float:
        self.parent.calls += 1
        if not self.parent.inside_box(x, y, self.z0, self.radius, self.height):
            return 0.0
        if air.is_empty():
            return limit
        tool = cylinder(x, y, self.z0, self.radius, self.height, segments)
        return float(min(air.min_gap(tool, limit), limit))

    def fast(self, x: float, y: float, limit: float = WALL_CAP) -> float:
        """Search-speed reading, at most `limit`. Within a few hundredths of
        a millimetre of the truth; used to compare neighbouring positions."""
        if not self._in_range(x, y):
            return self.parent.local(x, y, self.z0, self.radius, self.height, 0.0).fast(x, y, limit)
        if self._fast_air is None:
            self._fast_air = self.parent.air_fast ^ self._box
        return self._measure(self._fast_air, x, y, FAST_SEGMENTS, limit)

    def exact(self, x: float, y: float, limit: float = WALL_CAP) -> float:
        """Reading on the real surface, at most `limit`."""
        if not self._in_range(x, y):
            return self.parent.local(x, y, self.z0, self.radius, self.height, 0.0).exact(x, y, limit)
        if self._exact_air is None:
            self._exact_air = self.parent.air ^ self._box
        return self._measure(self._exact_air, x, y, SEGMENTS, limit)

    def wall(self, x: float, y: float, limit: float = WALL_CAP) -> float:
        """The wall to report and judge by: exact whenever it is thin enough
        to matter, the fast reading when it is comfortably thick."""
        rough = self.fast(x, y, limit)
        if rough >= min(EXACT_BELOW, limit) or rough <= 0.0:
            if rough <= 0.0:
                return self.exact(x, y, 0.2)        # confirm a breakout on the real surface
            # The search cylinder is a coarse polygon drawn around the circle,
            # so it reads up to r * (1/cos(pi/n) - 1) thin; split the difference.
            return min(limit, rough + 0.5 * self.radius * (1.0 / np.cos(np.pi / FAST_SEGMENTS) - 1.0))
        w = self.exact(x, y, min(limit, rough + 0.1))
        # If the real surface is further than the simplified one suggested,
        # look a little further rather than report a clipped number.
        if w >= rough + 0.1 - 1e-9 and w < limit:
            w = self.exact(x, y, min(limit, rough + 0.4))
        return w
