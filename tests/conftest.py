"""Shared builders. Every model used in tests is made here from primitives,
so the suite needs no fixture files and nothing borrowed from anyone."""
from __future__ import annotations

import io
import sys
import zipfile
from pathlib import Path

import numpy as np
import pytest
from manifold3d import Manifold

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from soundpost.engine.export import stl_bytes  # noqa: E402
from soundpost.engine.solid import mesh_arrays  # noqa: E402


def stl_of(m: Manifold) -> bytes:
    return stl_bytes(*mesh_arrays(m))


def soup_of(m: Manifold):
    """Unshared vertices and float32 coordinates, the way an STL stores them."""
    V, F = mesh_arrays(m)
    return V[F.ravel()].astype(np.float32).astype(np.float64), np.arange(len(F) * 3).reshape(-1, 3)


def base(height: float = 9.0, radius: float = 16.0) -> Manifold:
    return Manifold.cylinder(height, radius, quality=128)


def good_figure() -> Manifold:
    """A plain, chunky figure everything fits in."""
    return (
        base()
        + Manifold.cylinder(40, 11, quality=96).translate([0, 0, 9])
        + Manifold.sphere(13, 64).translate([0, 0, 56])
    )


def slab_figure(thickness: float = 5.9, y0: float = -2.7) -> Manifold:
    """A base with a thin upright slab, like a guitar standing on a stone."""
    return base() + Manifold.cube([24, thickness, 60]).translate([-12, y0, 8.5])


def feet_figure() -> Manifold:
    return (
        Manifold.cylinder(30, 5, quality=64).translate([-9, 0, 0])
        + Manifold.cylinder(30, 5, quality=64).translate([9, 0, 0])
        + Manifold.sphere(16, 64).translate([0, 0, 42])
    )


def model_xml(objects: str, build: str, unit: str = "millimeter") -> str:
    return (
        '<?xml version="1.0" encoding="UTF-8"?>\n'
        f'<model unit="{unit}" xmlns="http://schemas.microsoft.com/3dmanufacturing/core/2015/02" '
        'xmlns:p="http://schemas.microsoft.com/3dmanufacturing/production/2015/06">'
        f"<resources>{objects}</resources><build>{build}</build></model>"
    )


def mesh_xml(m: Manifold) -> str:
    V, F = mesh_arrays(m)
    v = "".join(f'<vertex x="{a:.6f}" y="{b:.6f}" z="{c:.6f}"/>' for a, b, c in V)
    t = "".join(f'<triangle v1="{a}" v2="{b}" v3="{c}"/>' for a, b, c in F)
    return f"<mesh><vertices>{v}</vertices><triangles>{t}</triangles></mesh>"


def threemf(files: dict[str, str], root: str = "3D/3dmodel.model") -> bytes:
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w") as z:
        z.writestr("[Content_Types].xml", "<Types/>")
        z.writestr(
            "_rels/.rels",
            '<Relationships><Relationship Target="/' + root + '" Id="rel0" '
            'Type="http://schemas.microsoft.com/3dmanufacturing/2013/01/3dmodel"/></Relationships>',
        )
        for name, text in files.items():
            z.writestr(name, text)
    return out.getvalue()


@pytest.fixture(scope="session")
def good_prepared():
    from soundpost.engine.pipeline import prepare

    return prepare(stl_of(good_figure()), "good.stl")
