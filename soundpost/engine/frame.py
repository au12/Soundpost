"""Orientation, scale and the print frame.

The print frame is where everything is measured: Z up with the bed at Z = 0,
X across the figure's width, the figure's front facing -Y, and the origin at
the centre of the base footprint.
"""
from __future__ import annotations

from dataclasses import dataclass

import numpy as np
from manifold3d import Manifold

DOWNS = ("-z", "+z", "-y", "+y", "-x", "+x")
YAWS = (0, 90, 180, 270)

# Height above the bed at which the base footprint is taken. High enough to
# clear a chamfer or elephant-foot bevel, low enough to still be the base.
FOOTPRINT_Z = 0.6
CONTACT_Z = 0.02

# Rotation that brings the named file direction to "down" (-Z).
_DOWN_ROT = {
    "-z": np.array([[1, 0, 0], [0, 1, 0], [0, 0, 1]], dtype=float),
    "+z": np.array([[1, 0, 0], [0, -1, 0], [0, 0, -1]], dtype=float),
    "-y": np.array([[1, 0, 0], [0, 0, -1], [0, 1, 0]], dtype=float),
    "+y": np.array([[1, 0, 0], [0, 0, 1], [0, -1, 0]], dtype=float),
    "-x": np.array([[0, 0, -1], [0, 1, 0], [1, 0, 0]], dtype=float),
    "+x": np.array([[0, 0, 1], [0, 1, 0], [-1, 0, 0]], dtype=float),
}
_DOWN_VEC = {
    "-z": (0, 0, -1), "+z": (0, 0, 1), "-y": (0, -1, 0),
    "+y": (0, 1, 0), "-x": (-1, 0, 0), "+x": (1, 0, 0),
}
DOWN_WORDS = {
    "-z": "Z up (as in the file)", "+z": "upside down", "-y": "Y up",
    "+y": "Y down", "-x": "X up", "+x": "X down",
}


def rotation(down: str, yaw: int) -> np.ndarray:
    a = np.deg2rad(yaw)
    c, s = round(np.cos(a)), round(np.sin(a))
    rz = np.array([[c, -s, 0], [s, c, 0], [0, 0, 1]], dtype=float)
    return rz @ _DOWN_ROT[down]


def flat_areas(V: np.ndarray, F: np.ndarray) -> dict[str, float]:
    """How much flat surface the model would rest on for each choice of
    'down'. Used to notice a figure that is lying on its side in the file."""
    a, b, c = V[F[:, 0]], V[F[:, 1]], V[F[:, 2]]
    tri_area = 0.5 * np.linalg.norm(np.cross(b - a, c - a), axis=1)
    diag = float(np.linalg.norm(V.max(axis=0) - V.min(axis=0)))
    tol = 0.02 + 2e-4 * diag
    out: dict[str, float] = {}
    for name, d in _DOWN_VEC.items():
        h = V @ np.asarray(d, dtype=float)
        near = h >= h.max() - tol
        on_plane = near[F].all(axis=1)
        out[name] = float(tri_area[on_plane].sum())
    return out


def pick_down(areas: dict[str, float]) -> tuple[str, bool]:
    """Keep the file's Z-up unless another side is clearly the flat base.
    Returns (down, changed)."""
    best = max(areas, key=areas.get)
    if areas[best] <= 1e-6 or areas["-z"] >= 0.5 * areas[best]:
        return "-z", False
    return best, True


def _area_centroid(polys: list[np.ndarray]) -> tuple[float, np.ndarray]:
    total = 0.0
    acc = np.zeros(2)
    for p in polys:
        p = np.asarray(p)
        x, y = p[:, 0], p[:, 1]
        xn, yn = np.roll(x, -1), np.roll(y, -1)
        cross = x * yn - xn * y
        a = 0.5 * cross.sum()
        if abs(a) < 1e-12:
            continue
        cx = ((x + xn) * cross).sum() / (6 * a)
        cy = ((y + yn) * cross).sum() / (6 * a)
        total += a
        acc += a * np.array([cx, cy])
    if abs(total) < 1e-9:
        return 0.0, np.zeros(2)
    return float(total), acc / total


def _inside(polys: list[np.ndarray], x: float, y: float) -> bool:
    """Even-odd point-in-polygon over a set of contours."""
    hits = 0
    for p in polys:
        px, py = p[:, 0], p[:, 1]
        qx, qy = np.roll(px, -1), np.roll(py, -1)
        cross = (py > y) != (qy > y)
        with np.errstate(divide="ignore", invalid="ignore"):
            xi = px + (y - py) * (qx - px) / (qy - py)
        hits += int(np.count_nonzero(cross & (x < xi)))
    return hits % 2 == 1


@dataclass
class Placed:
    solid: Manifold               # in the print frame
    matrix: np.ndarray            # 4x4, file frame -> print frame
    size: tuple[float, float, float]
    height: float
    footprint_area: float
    contact_area: float
    footprint: list               # outline polygons at FOOTPRINT_Z, print frame
    moved: np.ndarray             # translation applied after rotate + scale
    islands: int = 1              # separate patches the figure stands on
    center_on_figure: bool = True # is the footprint centre itself solid


def place(solid: Manifold, down: str, yaw: int, scale: float) -> Placed:
    r = rotation(down, yaw) * scale
    m34 = np.hstack([r, np.zeros((3, 1))])
    turned = solid.transform(m34)
    x0, y0, z0, x1, y1, z1 = turned.bounding_box()
    height = z1 - z0

    foot_z = z0 + min(FOOTPRINT_Z, 0.25 * height)
    section = turned.slice(foot_z)
    area, c = _area_centroid([np.asarray(p) for p in section.to_polygons()])
    polys = [np.asarray(p) for p in section.simplify(0.02).to_polygons()]
    if area <= 1e-6:
        c = np.array([(x0 + x1) / 2, (y0 + y1) / 2])
    contact = turned.slice(z0 + min(CONTACT_Z, 0.01 * height)).area()

    t = np.array([-c[0], -c[1], -z0])
    placed = turned.translate(t.tolist())
    m = np.eye(4)
    m[:3, :3] = r
    m[:3, 3] = t
    return Placed(
        solid=placed,
        matrix=m,
        size=(x1 - x0, y1 - y0, height),
        height=height,
        footprint_area=float(area),
        contact_area=float(contact),
        footprint=[p - c for p in polys],
        moved=t,
        islands=max(1, sum(1 for p in polys if _area_centroid([p])[0] > 0)),
        center_on_figure=_inside([p - c for p in polys], 0.0, 0.0) if polys else False,
    )
