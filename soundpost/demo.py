"""Two made-up demo figures, built from primitives so nothing in the repo is
borrowed: a chunky robot that takes the pockets, and a flat pine tree that is
too thin for the chip. They power the "Try a demo figure" button, the
screenshots and the UI tests."""
from __future__ import annotations

import numpy as np
from manifold3d import CrossSection, Manifold

from .engine.export import stl_bytes
from .engine.solid import mesh_arrays


def robot() -> Manifold:
    q = 96
    base = Manifold.cylinder(1.0, 16.2, 17.0, q) + Manifold.cylinder(5.0, 17.0, 17.0, q).translate([0, 0, 1.0])
    body = Manifold.cylinder(32.0, 12.5, 10.5, q).translate([0, 0, 6.0])
    belt = Manifold.cylinder(2.4, 13.1, 13.1, q).translate([0, 0, 15.0])
    head = Manifold.sphere(11.5, q).scale([1.0, 1.0, 0.86]).translate([0, 0, 46.5])
    eye = Manifold.cylinder(4.0, 2.3, 2.3, 48).rotate([90, 0, 0])
    eyes = eye.translate([-4.4, -7.0, 48.0]) + eye.translate([4.4, -7.0, 48.0])
    antenna = Manifold.cylinder(9.0, 1.3, 1.1, 32).translate([0, 0, 55.5]) + Manifold.sphere(2.4, 48).translate([0, 0, 65.5])
    arm = Manifold.cylinder(8.0, 3.0, 2.6, 48).rotate([0, 90, 0])
    arms = (
        arm.translate([10.5, 0, 28.0]) + Manifold.sphere(3.6, 48).translate([19.5, 0, 28.0])
        + arm.mirror([1, 0, 0]).translate([-10.5, 0, 28.0]) + Manifold.sphere(3.6, 48).translate([-19.5, 0, 28.0])
    )
    ears = Manifold.cylinder(3.0, 2.6, 2.6, 48).rotate([0, 90, 0])
    bolts = ears.translate([10.2, 0, 46.5]) + ears.mirror([1, 0, 0]).translate([-10.2, 0, 46.5])
    return base + body + belt + head + eyes + antenna + arms + bolts


def pine(thickness: float = 5.6) -> Manifold:
    """A cut-out pine tree standing on a round base: only `thickness` mm
    front to back, so the chip pocket can't have its walls."""
    outline = np.array([
        [-3.0, 0.0], [3.0, 0.0], [3.0, 9.0], [15.0, 9.0], [7.5, 24.0], [12.0, 24.0],
        [5.5, 38.0], [9.0, 38.0], [0.0, 56.0], [-9.0, 38.0], [-5.5, 38.0], [-12.0, 24.0],
        [-7.5, 24.0], [-15.0, 9.0], [-3.0, 9.0],
    ])
    tree = Manifold.extrude(CrossSection([outline]), thickness).rotate([90, 0, 0]).translate([0, thickness / 2, 8.5])
    base = Manifold.cylinder(9.0, 16.0, 16.0, 96)
    return base + tree


DEMOS = {
    "robot": ("demo-robot.stl", robot),
    "pine": ("demo-pine.stl", pine),
}


def demo_bytes(kind: str) -> tuple[str, bytes]:
    name, build = DEMOS[kind]
    return name, stl_bytes(*mesh_arrays(build()), title="Soundpost demo")
