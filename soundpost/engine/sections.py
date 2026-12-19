"""Flat section drawings through the pockets, for the report.

Three cuts, all in the print frame:

  front  the X-Z plane through the chip, seen from the front
  side   the Y-Z plane through the chip, seen from the right (front is left)
  plan   the X-Y plane at chip mid-height, seen from above (front is down)

Each is a list of outline polygons (even-odd fill) plus the pockets as
simple shapes, ready to draw as SVG.
"""
from __future__ import annotations

import numpy as np
from manifold3d import Manifold

MAX_POINTS = 12_000


def _polys(cs, tol: float = 0.02) -> list[np.ndarray]:
    out = [np.asarray(p) for p in cs.simplify(tol).to_polygons()]
    total = sum(len(p) for p in out)
    while total > MAX_POINTS and tol < 0.5:
        tol *= 2
        out = [np.asarray(p) for p in cs.simplify(tol).to_polygons()]
        total = sum(len(p) for p in out)
    return [p for p in out if len(p) >= 3]


def _pack(polys: list[np.ndarray]) -> list[list[list[float]]]:
    return [np.round(p, 3).tolist() for p in polys]


def make_sections(shape: Manifold, pockets: list[dict], z_view_top: float) -> list[dict]:
    """`shape` is the figure in the print frame (with the pockets cut if they
    were). `pockets` are dicts with x, y, z0, z1, radius, kind, key, ok."""
    chip = next((p for p in pockets if p["kind"] == "chip"), None)
    cx = chip["x"] if chip else 0.0
    cy = chip["y"] if chip else 0.0
    bx0, by0, _, bx1, by1, bz1 = shape.bounding_box()
    top = min(bz1, z_view_top)
    out: list[dict] = []

    # Elevations only need the part near the pockets.
    low = shape if bz1 <= z_view_top else shape.trim_by_plane([0.0, 0.0, -1.0], -float(z_view_top))

    # Front: slice the plane y = cy. Rotating +90 deg about X sends y to z.
    cs = low.rotate([90.0, 0.0, 0.0]).slice(float(cy))
    polys = [np.c_[p[:, 0], -p[:, 1]] for p in _polys(cs)]      # (x, z)
    out.append({
        "id": "front", "title": "Front section", "note": f"through the chip, Y = {cy:.2f}",
        "h_axis": "X", "v_axis": "Z", "left": "left", "right": "right",
        "polygons": _pack(polys),
        "view": [round(bx0 - 2, 2), -1.5, round(bx1 + 2, 2), round(top + 1, 2)],
        "bed": True,
        "pockets": [{
            "key": p["key"], "kind": p["kind"], "ok": p["ok"], "shape": "rect",
            "u0": round(p["x"] - p["radius"], 3), "u1": round(p["x"] + p["radius"], 3),
            "v0": round(p["z0"], 3), "v1": round(p["z1"], 3),
            "cut": abs(p["y"] - cy) < p["radius"],
        } for p in pockets],
    })

    # Side: slice the plane x = cx. Rotating -90 deg about Y sends x to z.
    cs = low.rotate([0.0, -90.0, 0.0]).slice(float(cx))
    polys = [np.c_[p[:, 1], -p[:, 0]] for p in _polys(cs)]      # (y, z)
    out.append({
        "id": "side", "title": "Side section", "note": f"through the chip, X = {cx:.2f}",
        "h_axis": "Y", "v_axis": "Z", "left": "front", "right": "back",
        "polygons": _pack(polys),
        "view": [round(by0 - 2, 2), -1.5, round(by1 + 2, 2), round(top + 1, 2)],
        "bed": True,
        "pockets": [{
            "key": p["key"], "kind": p["kind"], "ok": p["ok"], "shape": "rect",
            "u0": round(p["y"] - p["radius"], 3), "u1": round(p["y"] + p["radius"], 3),
            "v0": round(p["z0"], 3), "v1": round(p["z1"], 3),
            "cut": abs(p["x"] - cx) < p["radius"],
        } for p in pockets],
    })

    # Plan at chip mid-height (or magnet mid-height if there is no chip).
    ref = chip or (pockets[0] if pockets else None)
    if ref is not None:
        z = (ref["z0"] + ref["z1"]) / 2
        if z < bz1:
            polys = _polys(shape.slice(float(z)))
            out.append({
                "id": "plan", "title": "Plan", "note": f"from above, Z = {z:.2f}",
                "h_axis": "X", "v_axis": "Y", "left": "left", "right": "right", "bottom": "front", "top": "back",
                "polygons": _pack(polys),
                "view": [round(bx0 - 2, 2), round(by0 - 2, 2), round(bx1 + 2, 2), round(by1 + 2, 2)],
                "bed": False,
                "pockets": [{
                    "key": p["key"], "kind": p["kind"], "ok": p["ok"], "shape": "circle",
                    "cu": round(p["x"], 3), "cv": round(p["y"], 3), "r": round(p["radius"], 3),
                    "cut": p["z0"] <= z <= p["z1"],
                } for p in pockets],
            })
    return out
