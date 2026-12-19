"""The thickness field: for every point inside the lower part of the figure,
how far it is to the nearest outside surface (or existing cavity).

Built once per analysis by slicing the solid into a voxel grid and running a
distance transform. It answers "how thick would the walls be if a pocket sat
here?" for every position at once, which is what lets the placement search
be exhaustive instead of guessing.

Grid values are estimates good to about half a voxel. Decisions near a
threshold are always re-measured exactly (see measure.py).
"""
from __future__ import annotations

from dataclasses import dataclass

import numpy as np
from manifold3d import Manifold
from PIL import Image, ImageDraw
from scipy import ndimage

from .spec import WALL_CAP, Spec

BASE_PITCH = 0.2
MAX_VOXELS = 22_000_000
OUTSIDE = -1.0


def _poly_area(p: np.ndarray) -> float:
    x, y = p[:, 0], p[:, 1]
    return 0.5 * float(np.sum(x * np.roll(y, -1) - np.roll(x, -1) * y))


def disc_min(a: np.ndarray, r_px: float, k: int = 9) -> np.ndarray:
    """Minimum of `a` over a disc of radius r_px around each pixel.

    The disc is covered by k axis-aligned rectangles with corners on the
    circle, each a pair of fast 1-D filters. Sizes round up, so the result
    errs on the side of thinner walls.
    """
    out = None
    for th in np.linspace(0.0, np.pi / 2, k):
        hx = int(np.ceil(r_px * np.cos(th) - 1e-9))
        hy = int(np.ceil(r_px * np.sin(th) - 1e-9))
        t = a
        if hx > 0:
            t = ndimage.minimum_filter1d(t, 2 * hx + 1, axis=1, mode="constant", cval=OUTSIDE)
        if hy > 0:
            t = ndimage.minimum_filter1d(t, 2 * hy + 1, axis=0, mode="constant", cval=OUTSIDE)
        out = t if out is None else np.minimum(out, t)
    return out


@dataclass
class Field:
    pitch: float
    x0: float
    y0: float
    z0: float
    d: np.ndarray        # (nz, ny, nx) float32; distance to surface, OUTSIDE where not solid
    z_cut: float         # the solid was only looked at below this height

    @property
    def shape(self):
        return self.d.shape

    @property
    def xs(self) -> np.ndarray:
        return self.x0 + (np.arange(self.d.shape[2]) + 0.5) * self.pitch

    @property
    def ys(self) -> np.ndarray:
        return self.y0 + (np.arange(self.d.shape[1]) + 0.5) * self.pitch

    @property
    def z_top(self) -> float:
        return self.z0 + self.d.shape[0] * self.pitch

    def column(self, z_bottom: float, height: float) -> np.ndarray | None:
        """Thinnest distance through a vertical span, per XY position; None
        if the span sticks out above the part of the figure that was looked at."""
        p = self.pitch
        ks = int(np.floor((z_bottom - self.z0) / p - 0.5))
        ke = int(np.ceil((z_bottom + height - self.z0) / p - 0.5))
        if z_bottom + height > self.z_top or ke >= self.d.shape[0]:
            return None
        ks = max(ks, 0)
        return self.d[ks:ke + 1].min(axis=0)

    def wall_map(self, radius: float, z_bottom: float, height: float) -> np.ndarray:
        """Estimated minimum wall for a vertical cylinder pocket whose axis is
        at each XY pixel centre. OUTSIDE where it would break out."""
        col = self.column(z_bottom, height)
        if col is None:
            return np.full(self.d.shape[1:], OUTSIDE, dtype=np.float32)
        return disc_min(col, radius / self.pitch)

    def solid_fraction(self, x: float, y: float, z_bottom: float, height: float, radius: float) -> float:
        """How much of a pocket's volume is actually inside solid figure."""
        p = self.pitch
        ks = max(int(np.floor((z_bottom - self.z0) / p)), 0)
        ke = min(int(np.ceil((z_bottom + height - self.z0) / p)), self.d.shape[0])
        if ke <= ks:
            return 0.0
        disc = (self.xs[None, :] - x) ** 2 + (self.ys[:, None] - y) ** 2 <= radius ** 2
        if not disc.any():
            return 0.0
        return float((self.d[ks:ke][:, disc] > 0).mean())

    def index(self, x: float, y: float) -> tuple[int, int]:
        i = int(np.clip(np.floor((x - self.x0) / self.pitch), 0, self.d.shape[2] - 1))
        j = int(np.clip(np.floor((y - self.y0) / self.pitch), 0, self.d.shape[1] - 1))
        return j, i

    def coarse(self) -> "Field":
        """Half-resolution copy (min-pooled, so still errs thin). Used for the
        quick first pass of the scale search."""
        nz, ny, nx = (s - s % 2 for s in self.d.shape)
        d = self.d[:nz, :ny, :nx].reshape(nz // 2, 2, ny // 2, 2, nx // 2, 2).min(axis=(1, 3, 5))
        return Field(self.pitch * 2, self.x0, self.y0, self.z0, d, self.z_cut)


def lower_part(solid: Manifold, spec: Spec) -> tuple[Manifold, float, bool]:
    """The part of the figure the pockets can reach, plus a margin.
    Returns (solid below the cut, cut height, was it actually cut)."""
    z1 = solid.bounding_box()[5]
    z_need = spec.chip_top_max + WALL_CAP + 1.0
    if z1 <= z_need:
        return solid, z1, False
    return solid.trim_by_plane([0.0, 0.0, -1.0], -z_need), z_need, True


def build_field(low: Manifold, z_cut: float, was_cut: bool, reach: float, pitch: float = BASE_PITCH) -> Field:
    """`reach` is how far from the base centre any pocket surface can be; the
    grid covers that plus the wall cap, clipped to the figure."""
    bx0, by0, _, bx1, by1, _ = low.bounding_box()
    edge = 2 * pitch                     # a little air so the outside is seen
    span = reach + WALL_CAP + 1.0
    # Above an uncut figure there is air, and the field must know it.
    z_hi = z_cut if was_cut else z_cut + WALL_CAP + 1.0
    z_lo = -edge
    x_lo, x_hi = max(bx0 - edge, -span), min(bx1 + edge, span)
    y_lo, y_hi = max(by0 - edge, -span), min(by1 + edge, span)
    if x_hi <= x_lo or y_hi <= y_lo:     # figure nowhere near its own base centre
        x_lo, x_hi, y_lo, y_hi = -span, span, -span, span

    p = pitch
    while True:
        nx = int(np.ceil((x_hi - x_lo) / p))
        ny = int(np.ceil((y_hi - y_lo) / p))
        kb = int(np.ceil(-z_lo / p))                 # empty layers below the bed
        nz = kb + int(np.ceil(z_hi / p))
        if nx * ny * nz <= MAX_VOXELS:
            break
        p *= 1.15
    z_origin = -kb * p

    occ = np.zeros((nz, ny, nx), dtype=bool)
    origin = np.array([x_lo, y_lo])
    for k in range(kb, nz):
        zc = z_origin + (k + 0.5) * p
        if zc >= z_cut:
            # Above a cut the figure carries on; treat it as solid so the cut
            # plane isn't mistaken for a surface. Above an uncut top it's air.
            if was_cut:
                occ[k] = occ[k - 1]
            continue
        polys = [np.asarray(q) for q in low.slice(float(zc)).to_polygons()]
        if not polys:
            continue
        polys = [q for q in polys if len(q) >= 3]
        areas = [_poly_area(q) for q in polys]
        # Rasterise at twice the resolution and call a voxel solid only if all
        # four of its quarters are. Pillow's fill leans outward by up to half
        # a sub-pixel; this leans the result the safe way (thinner walls).
        img = Image.new("L", (2 * nx, 2 * ny), 0)
        draw = ImageDraw.Draw(img)
        for i in sorted(range(len(polys)), key=lambda i: -abs(areas[i])):
            pts = ((polys[i] - origin) / (p / 2) - 0.5).ravel().tolist()
            draw.polygon(pts, fill=255 if areas[i] > 0 else 0)
        fine = np.asarray(img) > 0
        occ[k] = fine.reshape(ny, 2, nx, 2).all(axis=(1, 3))

    edt = ndimage.distance_transform_edt(occ, sampling=p)
    d = np.minimum(edt - 0.5 * p, WALL_CAP).astype(np.float32)
    d[~occ] = OUTSIDE
    return Field(p, x_lo, y_lo, z_origin, d, z_cut)
