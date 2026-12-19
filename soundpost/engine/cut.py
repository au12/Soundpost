"""Cut the pockets and prove the result.

The proof does not trust the placement code. After the cut it checks, on
the finished mesh alone, that:

  * the solid is still watertight,
  * it has exactly as many new sealed cavities as there are pockets,
  * each cavity has the volume of its pocket, and
  * the total volume removed equals the pockets' volume.

A pocket that touched any surface, or ran into a cavity the model already
had, cannot pass all four.
"""
from __future__ import annotations

from dataclasses import dataclass

import numpy as np
from manifold3d import Error, Manifold, OpType

from .measure import cylinder
from .placement import Pocket
from .solid import mesh_arrays, shells


@dataclass
class Proof:
    ok: bool
    watertight: bool
    cavities_before: int
    cavities_after: int
    volume_removed: float
    volume_expected: float
    detail: str = ""


def cut(solid: Manifold, pockets: list[Pocket]) -> tuple[Manifold, Proof]:
    tools = [cylinder(p.x, p.y, p.z0, p.radius, p.height) for p in pockets]
    result = solid - Manifold.batch_boolean(tools, OpType.Add)

    v0, f0 = mesh_arrays(solid)
    _, vols0 = shells(v0, f0)
    before = int((vols0 < 0).sum())

    watertight = (not result.is_empty()) and result.status() == Error.NoError
    v1, f1 = mesh_arrays(result)
    _, vols1 = shells(v1, f1)
    after = int((vols1 < 0).sum())

    expected = float(sum(t.volume() for t in tools))
    removed = float(solid.volume() - result.volume())
    tol = 1e-6 * max(solid.volume(), 1.0) + 1e-4

    problems = []
    if not watertight:
        problems.append("the result is not a closed solid")
    if after - before != len(tools):
        problems.append(f"expected {len(tools)} new sealed cavities, found {after - before}")
    if abs(removed - expected) > tol:
        problems.append(f"removed {removed:.3f} mm3 where the pockets hold {expected:.3f} mm3")
    else:
        # Each pocket should appear as its own cavity of the right size.
        cav = np.sort(-vols1[vols1 < 0])
        want = np.sort([t.volume() for t in tools])
        for w in want:
            if not np.any(np.abs(cav - w) <= 1e-3 * w + 1e-4):
                problems.append("a pocket did not come out as its own sealed cavity")
                break
    return result, Proof(
        ok=not problems,
        watertight=watertight,
        cavities_before=before,
        cavities_after=after,
        volume_removed=removed,
        volume_expected=expected,
        detail="; ".join(problems),
    )
