"""From a clean mesh to one solid: fix inside-out bodies, fuse overlapping
shells, and describe what the solid is made of."""
from __future__ import annotations

from dataclasses import dataclass, field

import numpy as np
from manifold3d import Manifold, Mesh64, OpType
from scipy.sparse import coo_matrix
from scipy.sparse.csgraph import connected_components

from .issues import issue, plural


class SolidError(Exception):
    def __init__(self, issues: list[dict]):
        super().__init__(issues[0]["title"] if issues else "not a solid")
        self.issues = issues


@dataclass
class SolidInfo:
    volume: float = 0.0
    area: float = 0.0
    triangles: int = 0
    bodies: int = 1
    cavities: int = 0
    cavity_volume: float = 0.0
    fused_shells: int = 0
    issues: list[dict] = field(default_factory=list)


def to_manifold(V: np.ndarray, F: np.ndarray) -> Manifold:
    return Manifold(Mesh64(
        vert_properties=np.ascontiguousarray(V, dtype=np.float64),
        tri_verts=np.ascontiguousarray(F, dtype=np.uint64),
    ))


def mesh_arrays(m: Manifold) -> tuple[np.ndarray, np.ndarray]:
    me = m.to_mesh64()
    V = np.asarray(me.vert_properties)[:, :3]
    F = np.asarray(me.tri_verts).astype(np.int64)
    return V, F


def shells(V: np.ndarray, F: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    """Connected surface pieces: (label per face, signed volume per piece).
    A negative volume is an inward-facing shell, i.e. a cavity wall."""
    n = len(V)
    g = coo_matrix(
        (np.ones(len(F) * 3, dtype=np.int8), (F.ravel(), np.roll(F, -1, axis=1).ravel())), shape=(n, n)
    )
    _, vlab = connected_components(g, directed=False)
    flab = vlab[F[:, 0]]
    _, flab = np.unique(flab, return_inverse=True)
    a, b, c = V[F[:, 0]], V[F[:, 1]], V[F[:, 2]]
    six_vol = np.einsum("ij,ij->i", a, np.cross(b, c))
    vols = np.bincount(flab, weights=six_vol) / 6.0
    return flab, vols


def build_solid(V: np.ndarray, F: np.ndarray) -> tuple[Manifold, SolidInfo]:
    info = SolidInfo()
    flab, vols = shells(V, F)

    # Inside-out bodies. A negative shell wrapped by a positive one is a real
    # cavity and stays; a negative shell on its own is a body exported inside
    # out, so turn it round.
    neg = np.flatnonzero(vols < 0)
    if len(neg):
        F = F.copy()
        pos_faces = ~np.isin(flab, neg)
        flipped = 0
        if not pos_faces.any():
            F = F[:, ::-1]
            flipped = len(neg)
        else:
            try:
                outer = to_manifold(V, F[pos_faces])
                probes = np.array([V[F[np.flatnonzero(flab == k)[0], 0]] for k in neg])
                inside = np.asarray(outer.winding_number(np.ascontiguousarray(probes))) != 0
            except Exception:  # noqa: BLE001 - if it can't be tested, leave shells as they are
                inside = np.ones(len(neg), dtype=bool)
            for k, is_cavity in zip(neg, inside):
                if not is_cavity:
                    sel = flab == k
                    F[sel] = F[sel][:, ::-1]
                    flipped += 1
        if flipped:
            info.issues.append(issue(
                "bodies_flipped", "info", "Turned inside-out bodies right side out",
                f"{plural(flipped, 'body', 'bodies')} in the file had {'its' if flipped == 1 else 'their'} "
                "surface facing inward.",
            ))

    try:
        m = to_manifold(V, F)
    except Exception as e:  # noqa: BLE001
        raise SolidError([issue(
            "not_solid", "error", "The mesh can't be treated as a solid",
            f"The geometry kernel rejected it ({e}).",
            "Run the file through a mesh repair (PrusaSlicer or Bambu Studio: right-click, Fix model; "
            "Meshmixer: Make Solid) and upload the result.",
        )]) from e

    parts = m.decompose()
    if len(parts) > 1:
        before = sum(p.volume() for p in parts)
        fused = Manifold.batch_boolean(parts, OpType.Add)
        after = fused.volume()
        bodies = fused.decompose()
        if before - after > 1e-6 * max(before, 1.0) or len(bodies) < len(parts):
            info.fused_shells = len(parts)
            info.issues.append(issue(
                "shells_fused", "info", "Fused overlapping shells into one solid",
                f"The file was built from {plural(len(parts), 'separate shell')} that pass through each other. "
                f"They are now {plural(len(bodies), 'solid body', 'solid bodies')}, the way a slicer would print them.",
            ))
            m = fused
    else:
        bodies = parts

    if m.is_empty() or m.volume() <= 1e-9:
        raise SolidError([issue(
            "no_volume", "error", "The model has no volume",
            "The surface closes on itself without enclosing any space.",
            "Check the export: this is usually a flat sheet or a mesh with reversed faces.",
        )])

    Vs, Fs = mesh_arrays(m)
    _, vols = shells(Vs, Fs)
    info.volume = float(m.volume())
    info.area = float(m.surface_area())
    info.triangles = int(m.num_tri())
    info.bodies = len(bodies)
    info.cavities = int((vols < 0).sum())
    info.cavity_volume = float(-vols[vols < 0].sum())
    return m, info
