"""Turn a triangle soup into a closed, consistently wound mesh, or say
exactly why it can't be done.

Only repairs that can't change the shape are made: stitching duplicate
vertices, dropping collapsed and doubled faces, making the winding agree,
capping flat openings and closing small holes. Anything bigger is reported
with its size and position and left to the person who owns the model.
"""
from __future__ import annotations

from dataclasses import dataclass, field

import manifold3d
import numpy as np
from scipy.sparse import coo_matrix
from scipy.sparse.csgraph import connected_components
from scipy.spatial import cKDTree

from .issues import issue, mm, plural

# A non-flat hole is closed automatically only if it is no wider than this
# (mm), or this fraction of the model's size, whichever is larger.
SMALL_HOLE_MM = 2.0
SMALL_HOLE_FRACTION = 0.03
MAX_SEGMENTS = 4000


@dataclass
class Clean:
    vertices: np.ndarray
    faces: np.ndarray
    ok: bool
    issues: list[dict] = field(default_factory=list)
    segments: np.ndarray = field(default_factory=lambda: np.zeros((0, 2, 3)))
    stats: dict = field(default_factory=dict)


# ---------------------------------------------------------------------------
def _unique_rows(V: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    """np.unique(V, axis=0, return_inverse=True), several times faster."""
    if len(V) == 0:
        return V, np.zeros(0, dtype=np.int64)
    order = np.lexsort((V[:, 2], V[:, 1], V[:, 0]))
    Vs = V[order]
    new = np.r_[True, np.any(Vs[1:] != Vs[:-1], axis=1)]
    ids = np.cumsum(new) - 1
    inv = np.empty(len(V), dtype=np.int64)
    inv[order] = ids
    return Vs[new], inv


def _edge_table(F: np.ndarray, nv: int) -> dict:
    a = F.ravel()
    b = np.roll(F, -1, axis=1).ravel()
    lo = np.minimum(a, b)
    hi = np.maximum(a, b)
    key = lo * np.int64(nv) + hi
    sign = np.where(a < b, 1, -1).astype(np.int64)
    order = np.argsort(key, kind="stable")
    ks = key[order]
    start = np.flatnonzero(np.r_[True, ks[1:] != ks[:-1]]) if len(ks) else np.zeros(0, dtype=np.int64)
    count = np.diff(np.r_[start, len(ks)])
    balance = np.add.reduceat(sign[order], start) if len(start) else np.zeros(0, dtype=np.int64)
    return {"a": a, "b": b, "sign": sign, "order": order, "start": start, "count": count, "balance": balance}


def _drop_degenerate(F: np.ndarray) -> tuple[np.ndarray, int]:
    bad = (F[:, 0] == F[:, 1]) | (F[:, 1] == F[:, 2]) | (F[:, 0] == F[:, 2])
    return F[~bad], int(bad.sum())


def _drop_duplicates(F: np.ndarray, nv: int) -> tuple[np.ndarray, int]:
    """Faces on the same three vertices: a same-way pair is a doubled skin
    (keep one); an opposite pair is a zero-thickness fin (drop both)."""
    if len(F) == 0:
        return F, 0
    s = np.sort(F, axis=1)
    key = (s[:, 0] * np.int64(nv) + s[:, 1]) * np.int64(nv) + s[:, 2]
    uniq, inv, counts = np.unique(key, return_inverse=True, return_counts=True)
    if len(uniq) == len(F):
        return F, 0
    # Parity of each face relative to its sorted vertex order.
    i0 = np.argmin(F, axis=1)
    rolled = np.take_along_axis(F, (i0[:, None] + np.arange(3)) % 3, axis=1)
    parity = np.where(rolled[:, 1] < rolled[:, 2], 1, -1)
    net = np.bincount(inv, weights=parity, minlength=len(uniq))
    want = np.sign(net)[inv]
    candidate = (want != 0) & (parity == want)
    # Keep the first candidate in each group.
    idx = np.flatnonzero(candidate)
    _, first = np.unique(inv[idx], return_index=True)
    keep = np.zeros(len(F), dtype=bool)
    keep[idx[first]] = True
    return F[keep], int(len(F) - keep.sum())


def _fix_winding(F: np.ndarray, et: dict) -> tuple[np.ndarray, int, bool]:
    """Flip faces so neighbours agree. Returns (faces, flipped, orientable)."""
    two = et["count"] == 2
    if not np.any(two & (et["balance"] != 0)):
        return F, 0, True
    m = len(F)
    s = et["start"][two]
    h1 = et["order"][s]
    h2 = et["order"][s + 1]
    f1, f2 = h1 // 3, h2 // 3
    agree = et["sign"][h1] != et["sign"][h2]
    # Two nodes per face: "as is" (f) and "flipped" (f + m).
    r = np.concatenate([f1[agree], f1[agree] + m, f1[~agree], f1[~agree] + m])
    c = np.concatenate([f2[agree], f2[agree] + m, f2[~agree] + m, f2[~agree]])
    g = coo_matrix((np.ones(len(r), dtype=np.int8), (r, c)), shape=(2 * m, 2 * m))
    _, lab = connected_components(g, directed=False)
    keep_lab, flip_lab = lab[:m], lab[m:]
    orientable = not np.any(keep_lab == flip_lab)
    votes = np.bincount(keep_lab, minlength=lab.max() + 1)
    flip = votes[keep_lab] < votes[flip_lab]
    tie = votes[keep_lab] == votes[flip_lab]
    flip |= tie & (keep_lab > flip_lab)
    out = F.copy()
    out[flip] = out[flip][:, ::-1]
    return out, int(flip.sum()), orientable


def _weld_boundary(V: np.ndarray, F: np.ndarray, et: dict, eps: float) -> tuple[np.ndarray, int]:
    """Merge open-edge vertices that sit within eps of each other."""
    open_h = et["order"][et["start"][et["count"] == 1]]
    bverts = np.unique(np.r_[et["a"][open_h], et["b"][open_h]])
    if len(bverts) < 2:
        return F, 0
    pairs = cKDTree(V[bverts]).query_pairs(eps, output_type="ndarray")
    if len(pairs) == 0:
        return F, 0
    n = len(bverts)
    g = coo_matrix((np.ones(len(pairs), dtype=np.int8), (pairs[:, 0], pairs[:, 1])), shape=(n, n))
    nc, lab = connected_components(g, directed=False)
    _, first = np.unique(lab, return_index=True)
    remap = np.arange(len(V))
    remap[bverts] = bverts[first][lab]
    return remap[F], int(n - nc)


def _boundary_loops(a: np.ndarray, b: np.ndarray) -> tuple[list[list[int]], list[list[int]]]:
    """Walk open half-edges a->b into closed loops. Returns (loops, open chains)."""
    nxt: dict[int, list[int]] = {}
    for x, y in zip(a.tolist(), b.tolist()):
        nxt.setdefault(x, []).append(y)
    loops: list[list[int]] = []
    chains: list[list[int]] = []
    while nxt:
        start = next(iter(nxt))
        path = [start]
        pos = {start: 0}
        cur = start
        while True:
            outs = nxt.get(cur)
            if not outs:
                if len(path) > 1:
                    chains.append(path)
                break
            y = outs.pop()
            if not outs:
                del nxt[cur]
            if y in pos:
                k = pos[y]
                loops.append(path[k:])
                for v in path[k + 1:]:
                    del pos[v]
                path = path[: k + 1]
                cur = y
                if k == 0 and y not in nxt:
                    break
                continue
            pos[y] = len(path)
            path.append(y)
            cur = y
    return loops, chains


def _span(pts: np.ndarray) -> float:
    """How far across a ring of points is, along its longest direction."""
    if len(pts) < 2:
        return 0.0
    q = pts - pts.mean(axis=0)
    _, _, vt = np.linalg.svd(q, full_matrices=False)
    along = q @ vt[0]
    return float(along.max() - along.min())


def _area2d(p: np.ndarray) -> float:
    x, y = p[:, 0], p[:, 1]
    return 0.5 * float(np.sum(x * np.roll(y, -1) - np.roll(x, -1) * y))


def _fill_loop(V: np.ndarray, loop: list[int], diag: float, new_v: list, new_f: list, nv_now: int) -> str | None:
    """Close one hole. Returns 'cap' (flat), 'patch' (small), or None."""
    n = len(loop)
    if n < 3:
        return None
    idx = np.asarray(loop)
    pts = V[idx]
    if n == 3:
        new_f.append((idx[2], idx[1], idx[0]))
        return "patch"
    c = pts.mean(axis=0)
    span = _span(pts)
    _, _, vt = np.linalg.svd(pts - c, full_matrices=False)
    dev = float(np.abs((pts - c) @ vt[2]).max())
    small = span <= max(SMALL_HOLE_MM, SMALL_HOLE_FRACTION * diag) and n <= 400
    if dev <= max(0.02, 0.01 * span):
        poly = np.c_[(pts - c) @ vt[0], (pts - c) @ vt[1]][::-1].copy()
        ridx = idx[::-1]
        if _area2d(poly) < 0:
            poly[:, 1] *= -1
        try:
            tris = np.asarray(manifold3d.triangulate([np.ascontiguousarray(poly)]))
        except Exception:  # noqa: BLE001 - fall back to the fan below
            tris = np.zeros((0, 3), dtype=int)
        if len(tris) == n - 2:
            new_f.extend(map(tuple, ridx[tris]))
            return "cap"
    if small:
        ci = nv_now + len(new_v)
        new_v.append(c)
        for i in range(n):
            new_f.append((ci, idx[(i + 1) % n], idx[i]))
        return "patch"
    return None


# ---------------------------------------------------------------------------
def clean(V: np.ndarray, F: np.ndarray) -> Clean:
    issues: list[dict] = []
    stats: dict = {"source_triangles": int(len(F)), "source_vertices": int(len(V))}
    V = np.asarray(V, dtype=np.float64) + 0.0          # +0.0 turns -0.0 into 0.0
    F = np.asarray(F, dtype=np.int64)

    finite = np.isfinite(V).all(axis=1)
    if not finite.all():
        F = F[finite[F].all(axis=1)]
        issues.append(issue(
            "bad_numbers", "info", "Dropped triangles with invalid coordinates",
            f"{plural(int((~finite).sum()), 'vertex', 'vertices')} had coordinates that aren't numbers.",
        ))

    # 1. Stitch vertices that are exactly the same point (every STL needs this).
    V, inv = _unique_rows(V)
    F = inv[F]
    nv = len(V)
    F, n_degenerate = _drop_degenerate(F)
    F, n_dup = _drop_duplicates(F, nv)
    if len(F) == 0:
        return Clean(V, F, False, issues + [issue(
            "no_volume", "error", "The model has no surface left",
            "Every triangle in the file is collapsed to a line or a point.",
            "Export the model again; this file doesn't describe a solid.",
        )], stats=stats)
    lo, hi = V[F.ravel()].min(axis=0), V[F.ravel()].max(axis=0)
    diag = float(np.linalg.norm(hi - lo))

    et = _edge_table(F, nv)

    # 2. Seams that only just fail to meet: merge open-edge vertices within a
    #    hair of each other, as long as it actually closes edges.
    n_welded = 0
    for eps in (1e-6 * diag, 1e-5 * diag, min(1e-4 * diag, 0.02)):
        n_open = int((et["count"] == 1).sum())
        if n_open == 0:
            break
        F2, merged = _weld_boundary(V, F, et, eps)
        if not merged:
            continue
        F2, _ = _drop_degenerate(F2)
        F2, _ = _drop_duplicates(F2, nv)
        et2 = _edge_table(F2, nv)
        if int((et2["count"] == 1).sum()) < n_open and int((et2["count"] > 2).sum()) <= int((et["count"] > 2).sum()):
            F, et, n_welded = F2, et2, n_welded + merged

    # 3. Winding.
    F, n_flipped, orientable = _fix_winding(F, et)
    if n_flipped:
        et = _edge_table(F, nv)

    # 4. Holes.
    caps = patches = 0
    largest_filled = 0.0
    unfilled: list[dict] = []
    open_h = et["order"][et["start"][et["count"] == 1]]
    if len(open_h):
        loops, chains = _boundary_loops(et["a"][open_h], et["b"][open_h])
        new_v: list = []
        new_f: list = []
        for loop in loops:
            pts = V[np.asarray(loop)]
            span = _span(pts)
            kind = _fill_loop(V, loop, diag, new_v, new_f, nv)
            if kind == "cap":
                caps += 1
                largest_filled = max(largest_filled, span)
            elif kind == "patch":
                patches += 1
                largest_filled = max(largest_filled, span)
            else:
                unfilled.append({"center": pts.mean(axis=0), "span": span, "edges": len(loop)})
        for chain in chains:
            pts = V[np.asarray(chain)]
            unfilled.append({"center": pts.mean(axis=0), "span": _span(pts), "edges": len(chain)})
        if new_f:
            if new_v:
                V = np.vstack([V, np.asarray(new_v)])
                nv = len(V)
            F = np.vstack([F, np.asarray(new_f, dtype=np.int64)])
            F, _ = _drop_duplicates(F, nv)
            et = _edge_table(F, nv)

    n_open = int((et["count"] == 1).sum())
    n_nonmanifold = int((et["count"] > 2).sum())
    n_misoriented = int(((et["count"] == 2) & (et["balance"] != 0)).sum())

    # ---- report what was done -------------------------------------------
    if n_welded:
        issues.append(issue(
            "seams_stitched", "info", "Stitched seams that didn't quite meet",
            f"Merged {plural(n_welded, 'vertex', 'vertices')} along open edges that were within a hair of each other.",
        ))
    if n_degenerate or n_dup:
        bits = []
        if n_degenerate:
            bits.append(f"{plural(n_degenerate, 'collapsed triangle')}")
        if n_dup:
            bits.append(f"{plural(n_dup, 'doubled triangle')}")
        issues.append(issue("junk_removed", "info", "Removed junk triangles", "Dropped " + " and ".join(bits) + "."))
    if n_flipped:
        issues.append(issue(
            "winding_fixed", "info", "Turned inside-out faces the right way",
            f"{plural(n_flipped, 'triangle')} faced the wrong way compared with their neighbours.",
        ))
    if caps or patches:
        bits = []
        if caps:
            bits.append(f"capped {plural(caps, 'flat opening')}")
        if patches:
            bits.append(f"patched {plural(patches, 'small hole')}")
        big = largest_filled > max(SMALL_HOLE_MM, SMALL_HOLE_FRACTION * diag)
        issues.append(issue(
            "holes_closed", "warning" if big else "info", "Closed holes in the mesh",
            (" and ".join(bits)).capitalize() + f"; the largest was {mm(largest_filled, 1)} across."
            + (" Check that the closed-off area looks right." if big else ""),
            "If that opening was meant to be open, close it properly in your modelling tool instead." if big else "",
        ))

    # ---- what is still wrong ----------------------------------------------
    seg_h = []
    if n_open:
        seg_h.append(et["order"][et["start"][et["count"] == 1]])
        unfilled.sort(key=lambda u: -u["span"])
        worst = unfilled[0] if unfilled else None
        detail = f"{plural(len(unfilled) or 1, 'opening')} left, {plural(n_open, 'open edge')} in total."
        if worst:
            c = worst["center"]
            detail += (
                f" The largest is {mm(worst['span'], 1)} across, around "
                f"X {c[0]:.1f}, Y {c[1]:.1f}, Z {c[2]:.1f} (file coordinates)."
            )
        issues.append(issue(
            "open_edges", "error", "The mesh isn't closed",
            detail,
            "A pocket can only be sealed inside a watertight solid. Close the opening in your modelling "
            "tool, or run the file through a mesh repair (PrusaSlicer or Bambu Studio: right-click the "
            "model, Fix model; Meshmixer: Make Solid), then upload it again.",
            where=list(worst["center"]) if worst else None,
            data={"open_edges": n_open, "openings": len(unfilled)},
        ))
    if n_nonmanifold:
        h = et["order"][et["start"][et["count"] > 2]]
        seg_h.append(h)
        mid = (V[et["a"][h]] + V[et["b"][h]]).mean(axis=0) / 2
        issues.append(issue(
            "non_manifold_edges", "error", "Surfaces meet along shared edges",
            f"{plural(n_nonmanifold, 'edge')} {'is' if n_nonmanifold == 1 else 'are'} shared by three or more "
            "faces, so the file doesn't say which side is inside.",
            "This usually means two parts touch along an edge, or there are internal faces. Union the parts "
            "in your modelling tool, or run a mesh repair (Fix model in PrusaSlicer or Bambu Studio), then upload again.",
            where=list(mid),
            data={"edges": n_nonmanifold},
        ))
    if not orientable or (n_misoriented and not n_nonmanifold):
        issues.append(issue(
            "not_orientable", "error", "The surface has no consistent inside",
            "Part of the mesh is twisted so that its inside and outside swap along the way.",
            "Rebuild or repair that part in your modelling tool, then upload again.",
        ))

    segments = np.zeros((0, 2, 3))
    if seg_h:
        h = np.concatenate(seg_h)[:MAX_SEGMENTS]
        segments = np.stack([V[et["a"][h]], V[et["b"][h]]], axis=1)

    # Compact away vertices nothing uses.
    used, inv = np.unique(F.ravel(), return_inverse=True)
    V = V[used]
    F = inv.reshape(-1, 3)

    ok = n_open == 0 and n_nonmanifold == 0 and orientable and n_misoriented == 0
    stats.update(
        triangles=int(len(F)), vertices=int(len(V)), welded=n_welded, flipped=n_flipped,
        caps=caps, patches=patches, open_edges=n_open, non_manifold_edges=n_nonmanifold,
    )
    return Clean(V, F, ok, issues, segments, stats)
