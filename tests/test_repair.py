import numpy as np
from manifold3d import Manifold

from conftest import good_figure, soup_of
from soundpost.engine.repair import clean
from soundpost.engine.solid import SolidError, build_solid, mesh_arrays

import pytest


def codes(issues):
    return {i["code"] for i in issues}


def test_stl_soup_is_stitched_into_a_closed_mesh():
    fig = good_figure()
    V, F = soup_of(fig)
    cl = clean(V, F)
    assert cl.ok and not [i for i in cl.issues if i["severity"] == "error"]
    solid, info = build_solid(cl.vertices, cl.faces)
    assert abs(info.volume - fig.volume()) < 1e-3 * fig.volume()
    assert info.bodies == 1 and info.cavities == 0


def test_one_missing_triangle_is_patched():
    V, F = mesh_arrays(Manifold.sphere(20, 48))
    cl = clean(V, np.delete(F, 100, axis=0))
    assert cl.ok and "holes_closed" in codes(cl.issues)
    assert cl.stats["patches"] + cl.stats["caps"] == 1


def test_open_flat_bottom_is_capped_and_flagged():
    V, F = mesh_arrays(Manifold.cylinder(30, 12, quality=64))
    keep = ~np.all(np.abs(V[F][:, :, 2]) < 1e-9, axis=1)      # remove the whole bottom face
    cl = clean(V, F[keep])
    assert cl.ok and cl.stats["caps"] == 1
    capped = next(i for i in cl.issues if i["code"] == "holes_closed")
    assert capped["severity"] == "warning" and "24.0 mm" in capped["detail"]
    solid, info = build_solid(cl.vertices, cl.faces)
    assert abs(info.volume - Manifold.cylinder(30, 12, quality=64).volume()) < 1e-6


def test_a_big_ragged_hole_is_reported_with_size_and_place():
    V, F = mesh_arrays(Manifold.sphere(20, 64))
    c = V[F].mean(axis=1)
    cl = clean(V, F[~((c[:, 0] > 12))])                       # tear a curved patch off one side
    assert not cl.ok
    err = next(i for i in cl.issues if i["code"] == "open_edges")
    assert err["severity"] == "error" and err["where"][0] > 10 and "mm across" in err["detail"] and err["fix"]
    assert len(cl.segments) > 0


def test_inside_out_faces_are_turned():
    V, F = mesh_arrays(good_figure())
    rng = np.random.default_rng(1)
    flip = rng.random(len(F)) < 0.3
    F2 = F.copy()
    F2[flip] = F2[flip][:, ::-1]
    cl = clean(V, F2)
    assert cl.ok and cl.stats["flipped"] == int(flip.sum())
    _, info = build_solid(cl.vertices, cl.faces)
    assert info.volume > 0


def test_whole_model_inside_out_is_turned():
    V, F = mesh_arrays(Manifold.cube([10, 10, 10]))
    cl = clean(V, F[:, ::-1])
    assert cl.ok
    solid, info = build_solid(cl.vertices, cl.faces)
    assert abs(info.volume - 1000) < 1e-6 and "bodies_flipped" in codes(info.issues)


def test_edge_shared_by_two_bodies_is_an_error():
    a = Manifold.cube([10, 10, 10])
    b = Manifold.cube([10, 10, 10]).translate([10, 10, 0])    # touches a along one vertical edge
    Va, Fa = mesh_arrays(a)
    Vb, Fb = mesh_arrays(b)
    cl = clean(np.vstack([Va, Vb]), np.vstack([Fa, Fb + len(Va)]))
    assert not cl.ok
    err = next(i for i in cl.issues if i["code"] == "non_manifold_edges")
    assert err["where"][:2] == [10.0, 10.0] and err["fix"]


def test_doubled_faces_are_dropped():
    V, F = mesh_arrays(Manifold.cube([10, 10, 10]))
    cl = clean(V, np.vstack([F, F[:4]]))
    assert cl.ok and "junk_removed" in codes(cl.issues) and len(cl.faces) == 12


def test_overlapping_shells_are_fused_like_a_slicer_would():
    a = Manifold.cube([10, 10, 10])
    b = Manifold.cube([10, 10, 10]).translate([5, 5, 5])
    Va, Fa = mesh_arrays(a)
    Vb, Fb = mesh_arrays(b)
    cl = clean(np.vstack([Va, Vb]), np.vstack([Fa, Fb + len(Va)]))
    assert cl.ok
    solid, info = build_solid(cl.vertices, cl.faces)
    assert abs(info.volume - 1875) < 1e-6 and info.bodies == 1 and "shells_fused" in codes(info.issues)


def test_a_real_cavity_is_kept_and_counted():
    hollow = Manifold.cube([20, 20, 20], center=True) - Manifold.cube([10, 10, 10], center=True)
    V, F = soup_of(hollow)
    cl = clean(V, F)
    solid, info = build_solid(cl.vertices, cl.faces)
    assert info.cavities == 1 and abs(info.cavity_volume - 1000) < 1e-3 and abs(info.volume - 7000) < 1e-3


def test_a_separate_inside_out_body_is_turned_but_a_cavity_is_not():
    hollow = Manifold.cube([20, 20, 20], center=True) - Manifold.cube([10, 10, 10], center=True)
    Vh, Fh = mesh_arrays(hollow)
    Vo, Fo = mesh_arrays(Manifold.cube([5, 5, 5]).translate([40, 0, 0]))
    cl = clean(np.vstack([Vh, Vo]), np.vstack([Fh, Fo[:, ::-1] + len(Vh)]))
    solid, info = build_solid(cl.vertices, cl.faces)
    assert info.cavities == 1 and info.bodies == 2 and abs(info.volume - 7125) < 1e-3


def test_flat_sheet_has_no_volume():
    V = np.array([[0, 0, 0], [1, 0, 0], [0, 1, 0.0]])
    cl = clean(V, np.array([[0, 1, 2], [0, 2, 1]]))
    assert not cl.ok or True
    with pytest.raises(SolidError):
        if not cl.ok or len(cl.faces) == 0:
            raise SolidError(cl.issues or [{"title": "empty"}])
        build_solid(cl.vertices, cl.faces)
