"""The pocket engine against Adam's spec, on figures built for the purpose."""
import math

import numpy as np
import pytest
from manifold3d import Manifold

from conftest import base, feet_figure, good_figure, slab_figure, stl_of
from soundpost.engine.cut import cut
from soundpost.engine.export import stl_bytes, threemf_bytes
from soundpost.engine.field import disc_min
from soundpost.engine.loader import load_mesh
from soundpost.engine.measure import Measurer
from soundpost.engine.pipeline import analyze, pause_for, prepare
from soundpost.engine.placement import Pocket
from soundpost.engine.repair import clean
from soundpost.engine.solid import build_solid, shells
from soundpost.engine.spec import Spec, SpecError, spec_from_dict

SPEC = Spec()


def run(fig, spec=SPEC, setup=None, name="figure.stl"):
    prep = prepare(stl_of(fig), name)
    assert prep.ok, prep.issues
    return analyze(prep, setup, spec)


def pocket(res, key):
    return next(p for p in res["pockets"] if p["key"] == key)


def by_code(res, code):
    return next((i for i in res["issues"] if i["code"] == code), None)


# ---------------------------------------------------------------- the spec
def test_good_figure_gets_three_pockets_exactly_to_spec():
    res, art = run(good_figure())
    assert res["status"] == "ok" and res["headline"] == "Ready to print"
    left, right, chip = pocket(res, "magnet_left"), pocket(res, "magnet_right"), pocket(res, "chip")
    # Magnets: 6.25 x 6.25, floor 1.2, 10 apart along the width, centred under the figure.
    for m, x in ((left, -5.0), (right, 5.0)):
        assert (m["diameter"], m["height"]) == (6.25, 6.25)
        assert (m["x"], m["y"], m["z0"], m["z1"]) == (x, 0.0, 1.2, 7.45)
        assert m["walls"]["bottom"] == pytest.approx(1.2, abs=1e-3)
    assert right["x"] - left["x"] == 10.0
    # Chip: 4.5 x 12, 12 mm above the magnet tops, over the magnets.
    assert (chip["diameter"], chip["height"]) == (4.5, 12.0)
    assert res["gap"] == 12.0 and chip["z0"] == pytest.approx(19.45) and res["chip_tier"] == "over_magnets"
    assert (chip["x"], chip["y"]) == (0.0, 0.0)
    assert all(p["wall"] >= 1.2 - 1e-6 for p in res["pockets"])
    assert res["proof"] == {"ok": True, "cavities_added": 3, "volume_removed": pytest.approx(574.46, abs=0.5),
                            "volume_expected": pytest.approx(574.46, abs=0.5)}
    assert by_code(res, "verified")["severity"] == "good"


def test_exported_files_are_sealed_and_reload():
    res, art = run(good_figure())
    V, F = art["figure"]
    for data, name in ((stl_bytes(V, F), "out.stl"), (threemf_bytes(V, F, "t", "t"), "out.3mf")):
        raw = load_mesh(data, name)
        cl = clean(raw.vertices, raw.faces)
        assert cl.ok and not cl.issues, cl.issues
        solid, info = build_solid(cl.vertices, cl.faces)
        assert info.cavities == 3 and info.bodies == 1
        assert info.cavity_volume == pytest.approx(574.46, abs=0.5)
    # The pockets-only file is three separate closed cylinders.
    Vp, Fp = art["pockets"]
    _, vols = shells(Vp, Fp)
    assert len(vols) == 3 and np.all(vols > 0)


# ------------------------------------------------ the conflict rules, in order
def test_thin_figure_fails_with_the_numbers_and_a_checked_scale():
    """Adam's guitar: 5.9 mm thick where the chip goes, 0.7 mm walls at best."""
    res, art = run(slab_figure(5.9, -2.7))
    assert res["status"] == "fail" and not art
    err = by_code(res, "chip_no_fit")
    assert "5.9 mm thick front to back" in err["detail"]
    assert "6.1 mm for 0.80 mm walls" in err["detail"] and "6.9 mm for 1.20 mm" in err["detail"]
    ghost = pocket(res, "chip")
    assert not ghost["placed"] and ghost["wall"] == pytest.approx(0.70, abs=0.01)
    assert ghost["y"] == pytest.approx(0.25, abs=0.03)        # centred in the 5.9 mm thickness
    labels = [a["label"] for a in err["actions"]]
    assert len(labels) == 2 and "0.8 mm walls" in labels[0] and "full 1.2 mm walls" in labels[1]
    # Both suggested sizes do what they say.
    res_min, _ = run(slab_figure(5.9, -2.7), setup={"scale": err["actions"][0]["value"]})
    assert res_min["status"] == "warn" and 0.8 <= pocket(res_min, "chip")["wall"] < 1.2
    assert err["actions"][0]["value"] <= 1.07                 # the true minimum is 103.4%
    res_full, _ = run(slab_figure(5.9, -2.7), setup={"scale": err["actions"][1]["value"]})
    assert res_full["status"] == "ok" and pocket(res_full, "chip")["wall"] >= 1.2
    assert err["actions"][1]["value"] <= 1.20                 # the true minimum is 117%


def test_below_target_but_above_minimum_is_accepted_and_flagged_with_equal_walls():
    res, art = run(slab_figure(5.9, -2.7), Spec(wall_min=0.6))
    assert res["status"] == "warn" and res["chip_tier"] == "relaxed" and art
    chip = pocket(res, "chip")
    assert chip["walls"]["front"] == pytest.approx(chip["walls"]["back"], abs=0.01)
    assert chip["walls"]["front"] == pytest.approx(0.70, abs=0.01)
    warn = by_code(res, "chip_wall_relaxed")
    assert "front 0.70 mm, back 0.70 mm" in warn["detail"] and warn["actions"]


def test_chip_moves_sideways_before_it_moves_up():
    fig = (base() + Manifold.cube([10, 10, 60]).translate([4, -5, 8.5])
           + Manifold.cube([24, 4, 60]).translate([-12, -2, 8.5]))
    res, _ = run(fig)
    chip = pocket(res, "chip")
    assert res["chip_tier"] == "moved" and res["gap"] == 12.0
    assert chip["x"] > 6 and chip["wall"] >= 1.2
    assert chip["walls"]["front"] == pytest.approx(chip["walls"]["back"], abs=0.02)
    assert "to the right" in by_code(res, "chip_moved")["title"]


def test_chip_is_raised_within_the_gap_range_when_it_has_to_be():
    # A thin neck up to Z 20.5, then a thick body: no room at a 12 mm gap.
    fig = (base() + Manifold.cylinder(12, 3.0, quality=64).translate([0, 0, 8.5])
           + Manifold.cylinder(45, 12, quality=96).translate([0, 0, 20.5]))
    res, _ = run(fig)
    chip = pocket(res, "chip")
    assert res["chip_tier"] == "raised" and 12.0 < res["gap"] <= 15.0
    assert chip["z0"] == pytest.approx(7.45 + res["gap"]) and chip["wall"] >= 1.2
    assert chip["walls"]["bottom"] >= 1.2 - 1e-6
    assert res["gap"] == pytest.approx(14.25, abs=0.26)       # the least it can be raised by
    assert by_code(res, "chip_raised")


def test_chip_never_goes_past_the_largest_gap():
    fig = (base() + Manifold.cylinder(15, 3.0, quality=64).translate([0, 0, 8.5])
           + Manifold.cylinder(45, 12, quality=96).translate([0, 0, 23.5]))
    res, _ = run(fig)
    assert res["status"] == "fail" and by_code(res, "chip_no_fit")


# ------------------------------------------------------------- model checks
def test_figure_on_two_feet_is_told_it_needs_a_base():
    res, art = run(feet_figure())
    err = by_code(res, "magnets_no_material")
    assert res["status"] == "fail" and not art
    assert "2 separate places" in err["detail"] and "18.6 mm wide" in err["fix"]
    assert "Scaling alone won't fix it" in err["fix"]


def test_too_short_figure_gets_a_scale_that_works():
    fig = base() + Manifold.cylinder(17, 12, quality=96).translate([0, 0, 9])
    res, _ = run(fig)
    err = by_code(res, "chip_too_short")
    assert "at least 32.2 mm tall; it is 26.0 mm" in err["detail"]
    res2, _ = run(fig, setup={"scale": err["actions"][0]["value"]})
    assert res2["status"] == "ok"


def test_inch_sized_stl_is_caught_and_the_fix_works():
    fig = good_figure().scale([1 / 25.4] * 3)
    res, art = run(fig)
    err = by_code(res, "too_small")
    assert res["status"] == "fail" and not art and len(res["issues"]) == 1
    assert err["actions"][0]["value"] == 25.4 and "inches" in err["actions"][0]["label"]
    res2, _ = run(fig, setup={"scale": 25.4})
    assert res2["status"] == "ok" and res2["model"]["height"] == pytest.approx(69.0, abs=0.01)


def test_model_lying_down_is_stood_up():
    res, _ = run(good_figure().rotate([-90, 0, 0]))
    assert res["setup"]["down"] == "-y" and res["setup"]["auto_down"] and res["status"] == "ok"
    assert res["model"]["size"] == [32.0, 32.0, 69.0] and by_code(res, "auto_oriented")


def test_hollow_model_is_flagged_and_pockets_never_open_into_the_hollow():
    hollow = good_figure() - Manifold.sphere(6, 48).translate([0, 0, 26])
    res, art = run(hollow)
    assert by_code(res, "has_cavities")["severity"] == "warning"
    chip = pocket(res, "chip")
    if chip["placed"] and res["status"] != "fail":
        assert chip["wall"] >= 0.8 and res["proof"]["cavities_added"] == 3
        assert math.hypot(chip["x"], chip["y"]) > 5.0         # pushed out from under the hollow


def test_rounded_bottom_is_warned_about():
    fig = (Manifold.sphere(22, 96).translate([0, 0, 22]) + Manifold.cylinder(30, 12, quality=64).translate([0, 0, 22])
           + Manifold.sphere(12, 64).translate([0, 0, 52]))
    res, _ = run(fig)
    assert by_code(res, "no_flat_bottom")["severity"] == "warning"
    assert by_code(res, "magnet_breakout") or by_code(res, "magnet_wall_thin") or by_code(res, "magnets_no_material")


def test_keep_position_exports_in_the_files_own_coordinates():
    fig = good_figure().translate([40, -25, 3])
    res, art = run(fig, Spec(keep_position=True))
    V, _ = art["figure"]
    assert V.min(axis=0).round(3).tolist() == [24.0, -41.0, 3.0]
    assert pocket(res, "magnet_left")["center"] == [35.0, -25.0, 7.325]
    res2, art2 = run(fig)
    assert art2["figure"][0].min(axis=0).round(3).tolist() == [-16.0, -16.0, 0.0]
    assert pocket(res2, "magnet_left")["center"] == [-5.0, 0.0, 4.325] and res2["moved"] == [-40.0, 25.0, -3.0]


def test_front_can_be_turned():
    fig = slab_figure(7.4, -3.7)                               # thin in Y
    res, _ = run(fig, setup={"yaw": 90})
    assert res["model"]["size"][:2] == [32.0, 32.0] and res["setup"]["yaw"] == 90
    # Magnets always run along the print frame's X, wherever the model's front is.
    assert pocket(res, "magnet_right")["x"] == 5.0


# ------------------------------------------------------------ measurement
def test_exact_walls_match_hand_calculation():
    box = Manifold.cube([30, 20, 40]).translate([-15, -10, 0])
    ms = Measurer(box, 40.0, False)
    # Cylinder r=2 at (9, 3), z 10..22 -> right 4, back 5, left 22, front 11, top 18, bottom 10.
    assert ms.wall(9, 3, 10, 2, 12) == pytest.approx(4.0, abs=0.01)       # comfortably thick: near enough
    assert ms.wall(12, 3, 10, 2, 12) == pytest.approx(1.0, abs=2e-3)      # thin enough to matter: exact
    assert ms.wall(12.5, 8.2, 10, 1.5, 12) == pytest.approx(0.3, abs=2e-3)
    sw = ms.sides(9, 3, 10, 2, 12)
    assert sw.minimum == pytest.approx(4.0, abs=5e-3) and sw.thin_side == "right"
    assert sw.by_side["back"] == pytest.approx(5.0, abs=5e-3)
    # A pocket that pokes out measures zero and says which way.
    assert ms.wall(14, 0, 10, 2, 12) == 0.0
    assert ms.sides(14, 0, 10, 2, 12).breakout_side == "right"


def test_proof_catches_a_pocket_that_touches_the_surface():
    box = Manifold.cube([30, 20, 40]).translate([-15, -10, 0])
    good = Pocket("a", "chip", "a", 0, 0, 10, 2, 12)
    _, proof = cut(box, [good])
    assert proof.ok and proof.cavities_after == 1
    for bad in (Pocket("b", "chip", "b", 14, 0, 10, 2, 12),    # out through the side
                Pocket("c", "chip", "c", 0, 0, 30, 2, 12)):    # out through the top
        _, proof = cut(box, [bad])
        assert not proof.ok and proof.detail


def test_disc_filter_never_overstates_a_wall():
    rng = np.random.default_rng(3)
    a = rng.random((40, 40)).astype(np.float32)
    for r in (2.3, 5.0, 11.25):
        got = disc_min(a, r)
        yy, xx = np.mgrid[-12:13, -12:13]
        fp = xx ** 2 + yy ** 2 <= r ** 2
        from scipy import ndimage
        ref = ndimage.minimum_filter(a, footprint=fp, mode="constant", cval=-1.0)
        assert np.all(got <= ref + 1e-6)


# ------------------------------------------------------------- small parts
def test_pause_heights():
    # 0.2 mm layers: magnet tops at 7.45 are roofed by layer 38 (7.4 to 7.6).
    assert pause_for(7.45, 1.2, 0.2, 0.2) == {"after_layer": 37, "roof_layer": 38, "z": 7.4, "open_depth": 6.2}
    assert pause_for(31.45, 19.45, 0.2, 0.2)["after_layer"] == 157
    p = pause_for(7.45, 1.2, 0.12, 0.2)
    assert p["z"] <= 7.45 < p["z"] + 0.12 + 1e-9 and p["open_depth"] >= 6.0


def test_settings_are_validated_in_plain_words():
    assert spec_from_dict({"wall_min": "0.6", "unknown": 1}).wall_min == 0.6
    with pytest.raises(SpecError) as e:
        spec_from_dict({"magnet_diameter": 62.5, "gap_min": 14, "gap_max": 13, "wall_min": "x"})
    assert set(e.value.problems) == {"magnet_diameter", "gap_max", "wall_min"}
    assert "between 1 and 30 mm" in e.value.problems["magnet_diameter"]


def test_other_magnet_and_chip_sizes_work():
    spec = Spec(magnet_diameter=8.2, magnet_height=3.2, magnet_spacing=14, chip_diameter=5.2, chip_height=9, gap_min=8, gap_max=10)
    res, _ = run(good_figure(), spec)
    assert res["status"] == "ok" and res["gap"] == 8.0
    assert pocket(res, "magnet_left")["x"] == -7.0 and pocket(res, "chip")["z0"] == pytest.approx(1.2 + 3.2 + 8)
