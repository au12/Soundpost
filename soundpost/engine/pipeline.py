"""The whole job, in two stages.

prepare()  read the file, repair it, make one solid, work out which way is up
analyze()  orient and scale, place the pockets, measure, cut, prove, report

analyze() can be run again and again on the same prepared model (a new
orientation, a new scale, new settings) without re-reading the file.
"""
from __future__ import annotations

import math
import time
from dataclasses import dataclass, field

import numpy as np
from manifold3d import Manifold, OpType

from . import __version__
from .cut import cut
from .export import preview_bytes
from .field import build_field, lower_part
from .frame import DOWN_WORDS, DOWNS, YAWS, flat_areas, pick_down, place
from .issues import issue, mm, plural, worst
from .loader import LoadError, load_mesh
from .measure import SIDES, Measurer, cylinder
from .placement import TOL, Placer, Pocket, smallest_fitting_scale
from .repair import clean
from .sections import make_sections
from .solid import SolidError, SolidInfo, build_solid, mesh_arrays
from .spec import WALL_CAP, Spec

MAX_TRIANGLES = 6_000_000
PREVIEW_TRIANGLES = 350_000
LIGHT_ABOVE = 20_000          # triangles; smaller meshes are searched as they are
LIGHT_TOLERANCE = 0.02        # mm
ASSUMED_UNITS = ("stl", "obj")


def _noop(stage: str, fraction: float) -> None:
    return None


@dataclass
class Prepared:
    name: str
    fmt: str = ""
    units: str = ""
    ok: bool = False
    issues: list[dict] = field(default_factory=list)
    solid: Manifold | None = None
    light: Manifold | None = None      # lightly simplified copy, for searching and the 3-D view
    info: SolidInfo | None = None
    areas: dict[str, float] = field(default_factory=dict)
    default_down: str = "-z"
    auto_down: bool = False
    file_size: tuple[float, float, float] = (0.0, 0.0, 0.0)
    source_triangles: int = 0
    preview: bytes = b""

    def summary(self) -> dict:
        return {
            "name": self.name, "format": self.fmt, "units": self.units, "ok": self.ok,
            "issues": self.issues, "file_size": [round(v, 3) for v in self.file_size],
            "source_triangles": self.source_triangles,
            "triangles": self.info.triangles if self.info else 0,
            "volume": round(self.info.volume, 2) if self.info else 0.0,
            "default_down": self.default_down, "auto_down": self.auto_down,
            "flat_areas": {k: round(v, 1) for k, v in self.areas.items()},
        }


# ---------------------------------------------------------------------------
# Stage 1
# ---------------------------------------------------------------------------
def prepare(data: bytes, filename: str, progress=_noop, max_triangles: int = MAX_TRIANGLES) -> Prepared:
    prep = Prepared(name=filename)
    progress("Reading the file", 0.02)
    try:
        raw = load_mesh(data, filename)
    except LoadError as e:
        prep.issues.append(issue(e.code, "error", "Couldn't read the file", e.message, e.fix))
        return prep
    prep.fmt, prep.units, prep.source_triangles = raw.fmt, raw.units, int(len(raw.faces))
    for note in raw.notes:
        prep.issues.append(issue("file_note", "info", "About this file", note))
    if len(raw.faces) > max_triangles:
        prep.issues.append(issue(
            "too_many_triangles", "error", "The mesh is too dense",
            f"It has {len(raw.faces):,} triangles; Soundpost reads up to {max_triangles:,}.",
            "Simplify (decimate) the mesh first. A figure this size keeps all its printable detail well "
            "under a million triangles.",
        ))
        return prep
    span = raw.vertices.max(axis=0) - raw.vertices.min(axis=0)
    prep.file_size = tuple(float(v) for v in span)

    progress("Checking the mesh", 0.10)
    cl = clean(raw.vertices, raw.faces)
    prep.issues += cl.issues
    if not cl.ok:
        prep.preview = preview_bytes(cl.vertices, cl.faces, cl.segments)
        return prep

    progress("Making one solid", 0.20)
    try:
        solid, info = build_solid(cl.vertices, cl.faces)
    except SolidError as e:
        prep.issues += e.issues
        prep.preview = preview_bytes(cl.vertices, cl.faces)
        return prep
    prep.issues += info.issues
    prep.solid, prep.info = solid, info

    V, F = mesh_arrays(solid)
    prep.areas = flat_areas(V, F)
    prep.default_down, prep.auto_down = pick_down(prep.areas)

    # A lightly simplified copy: the placement search measures against it
    # (final numbers always come from the real mesh) and the 3-D view shows it.
    if len(F) > LIGHT_ABOVE:
        progress("Making a light copy for searching", 0.26)
        prep.light = solid.simplify(LIGHT_TOLERANCE)
        view = prep.light
        tol = LIGHT_TOLERANCE * 2
        while view.num_tri() > PREVIEW_TRIANGLES and tol <= 0.2:
            view = solid.simplify(tol)
            tol *= 2
        V, F = mesh_arrays(view)
    prep.preview = preview_bytes(V, F)
    prep.ok = True
    return prep


# ---------------------------------------------------------------------------
# Stage 2
# ---------------------------------------------------------------------------
def _where(dx: float, dy: float) -> str:
    """'3.2 mm to the right and 1.0 mm toward the back'."""
    bits = []
    if abs(dx) >= 0.05:
        bits.append(f"{abs(dx):.1f} mm to the {'right' if dx > 0 else 'left'}")
    if abs(dy) >= 0.05:
        bits.append(f"{abs(dy):.1f} mm toward the {'back' if dy > 0 else 'front'}")
    return " and ".join(bits) if bits else "directly"


def _wall_text(w: float) -> str:
    return f"at least {WALL_CAP:.0f} mm" if w >= WALL_CAP - 1e-6 else mm(w)


def pause_for(z_top: float, z_bottom: float, layer: float, first: float) -> dict:
    """When to stop and drop the part in: after the last layer that leaves
    the pocket open, before the first layer that roofs it over. A slicer
    samples each layer at its mid-height, so the roof is the first layer
    whose middle is at or above the pocket top."""
    n = 1 if first / 2 >= z_top - 1e-9 else int(math.ceil((z_top - first) / layer + 1.5 - 1e-9))
    after = n - 1
    z = 0.0 if after <= 0 else first + (after - 1) * layer
    return {"after_layer": after, "roof_layer": n, "z": round(z, 3), "open_depth": round(z - z_bottom, 3)}


def analyze(prep: Prepared, setup: dict | None, spec: Spec, progress=_noop) -> tuple[dict, dict]:
    """Returns (result, artifacts). `result` is plain JSON-able data;
    `artifacts` holds the meshes to export: {"figure": (V, F), "pockets": (V, F)}."""
    assert prep.ok and prep.solid is not None and prep.info is not None
    t_start = time.time()
    setup = dict(setup or {})
    down = setup.get("down") or prep.default_down
    if down not in DOWNS:
        down = prep.default_down
    yaw = int(setup.get("yaw") or 0) % 360
    if yaw not in YAWS:
        yaw = 0
    scale = float(setup.get("scale") or 1.0)
    scale = min(max(scale, 0.01), 1000.0)
    auto_used = prep.auto_down and not setup.get("down")

    issues: list[dict] = []
    s = spec
    progress("Standing the figure on the bed", 0.30)
    placed = place(prep.solid, down, yaw, scale)
    height = placed.height

    # ---- the model itself ------------------------------------------------
    if auto_used:
        issues.append(issue(
            "auto_oriented", "info", "Stood the model up",
            f"Its flat base was facing {down[0]}{down[1].upper()} in the file, so that side was put down. "
            "Change it under Setup if that's wrong.",
        ))
    need_height = s.magnet_top + s.gap_min + s.chip_height + s.wall_min
    if height < 0.5 * need_height:
        # Far too small for anything to fit: say so and stop, instead of
        # burying it under a pile of knock-on errors.
        actions = []
        unitless = prep.fmt in ASSUMED_UNITS and abs(scale - 1.0) < 1e-9
        if unitless:
            for factor, unit in ((25.4, "inches"), (10.0, "centimetres"), (1000.0, "metres")):
                if 1.2 * need_height <= height * factor <= 400.0:
                    actions.append({
                        "type": "scale", "value": round(factor, 4),
                        "label": f"It's in {unit}: make it {height * factor:.0f} mm tall",
                    })
        issues.append(issue(
            "too_small", "error", "The model is far too small",
            f"It is {height:.1f} mm tall as it stands; the pockets alone need {need_height:.1f} mm."
            + (f" {prep.fmt.upper()} files don't say what their units are, so Soundpost assumed millimetres."
               if unitless else ""),
            "Pick the unit it was drawn in." if actions else "Set the height you want under Setup.",
            actions=actions,
        ))
        result = _result(prep, placed, s, issues, [], None, "none", [], [], down, yaw, scale, auto_used,
                         np.zeros(3), None, t_start, 0)
        progress("Done", 1.0)
        return result, {}
    if height > 400.0:
        issues.append(issue(
            "very_large", "warning", "The model is very large",
            f"It is {height:.0f} mm tall. If that isn't what you meant, set the height you want under Setup.",
        ))
    if placed.contact_area < max(15.0, 0.5 * placed.footprint_area):
        issues.append(issue(
            "no_flat_bottom", "warning", "The figure doesn't sit flat",
            f"Only {placed.contact_area:.0f} mm² touches the bed; just above it the figure is "
            f"{placed.footprint_area:.0f} mm² across.",
            "Trim the bottom flat (most slicers have a Cut tool) or add a flat base, so the first layer "
            "holds and the magnets end up close to the box.",
        ))
    if prep.info.cavities:
        n = prep.info.cavities
        issues.append(issue(
            "has_cavities", "warning",
            "The model is hollow inside" if n == 1 else f"The model has {n} sealed cavities inside",
            f"{prep.info.cavity_volume * scale ** 3 / 1000:.2f} cm³ of empty space is already sealed inside it. "
            "Walls are measured to that space too, so a pocket never opens into it.",
            "If the cavity isn't meant to be there, fill it in your modelling tool and upload again.",
        ))
    if prep.info.bodies > 1:
        issues.append(issue(
            "separate_bodies", "warning", f"The file holds {prep.info.bodies} separate pieces",
            "The pockets go into whatever is over the centre of the base. Every piece is exported.",
            "If these should be one figure, join them in your modelling tool. If they are separate parts "
            "on a plate, upload just the figure.",
        ))

    # ---- field and exact measurer ---------------------------------------
    progress("Measuring how thick the figure is", 0.40)
    low, z_cut, was_cut = lower_part(placed.solid, s)
    reach = max(s.chip_max_offset + s.chip_radius, 12.0 + s.magnet_spacing / 2 + s.magnet_radius)
    fld = build_field(low, z_cut, was_cut, reach)
    light_low = None
    if prep.light is not None:
        light_placed = prep.light.transform(placed.matrix[:3, :])
        light_low = light_placed.trim_by_plane([0.0, 0.0, -1.0], -z_cut) if was_cut else light_placed
    measurer = Measurer(low, z_cut, was_cut, light_low)
    placer = Placer(fld, measurer, s)

    progress("Placing the magnet pockets", 0.62)
    mag = placer.magnets()
    progress("Finding the best spot for the chip", 0.68)
    chip = placer.chip()

    # ---- judge the magnets ------------------------------------------------
    fit_errors: list[dict] = []
    base_need = (
        f"at least {s.magnet_spacing + s.magnet_diameter + 2 * s.wall_target:.1f} mm wide, "
        f"{s.magnet_diameter + 2 * s.wall_target:.1f} mm deep and "
        f"{s.magnet_top + s.wall_target:.1f} mm tall"
    )
    thin = min(mag.pockets, key=lambda p: p.wall)
    for p in mag.pockets:
        p.sides = measurer.sides(p.x, p.y, p.z0, p.radius, p.height)
    room = ""
    if mag.better:
        room = (
            f" There is room for them {_where(mag.better['dx'], mag.better['dy'])} of centre "
            f"({mm(mag.better['wall'])} walls there), which means the solid part of the base is off-centre."
        )
    if mag.wall <= 1e-6:
        if mag.solid_fraction < 0.5 or not placed.center_on_figure:
            if not placed.center_on_figure and placed.islands > 1:
                why = (f"The figure touches the bed in {placed.islands} separate places, and the centre "
                       "between them is open air.")
            elif not placed.center_on_figure:
                why = "The centre of the base is open underneath: it is a ring, or hollow."
            else:
                why = "That usually means the figure stands on separate feet, or its base is hollow underneath."
            fit_errors.append(issue(
                "magnets_no_material", "error", "Nothing solid at the centre of the base",
                f"The magnet pockets belong at the centre of the base footprint, but only "
                f"{mag.solid_fraction:.0%} of that spot is solid. {why}{room}",
                f"Give the figure a solid base under its middle, {base_need}, then upload it again.",
                where=[0.0, 0.0, s.magnet_floor + s.magnet_height / 2],
            ))
        else:
            fit_errors.append(issue(
                "magnet_breakout", "error", "A magnet pocket would break through the surface",
                f"{thin.label} sticks out of the figure on its {thin.sides.breakout_side or thin.sides.thin_side} "
                f"side; {1 - mag.solid_fraction:.0%} of the pocket space is outside the figure.{room}",
                f"The base needs to be solid over {base_need}. Thicken it there, or scale the figure up.",
                where=list(thin.sides.thin_point),
            ))
    elif mag.wall < min(s.wall_min, s.magnet_floor) - TOL:
        fit_errors.append(issue(
            "magnet_wall_thin", "error", "Walls around the magnets are too thin",
            f"The thinnest is {mm(mag.wall)}, at the {thin.sides.thin_side} of {thin.label.lower()}; "
            f"the minimum is {mm(s.wall_min)}.{room}",
            f"The base needs to be solid over {base_need}. Thicken it there, or scale the figure up.",
            where=list(thin.sides.thin_surface),
        ))
    elif mag.wall < min(s.wall_target, s.magnet_floor) - TOL:
        issues.append(issue(
            "magnet_wall_relaxed", "warning", "Thin walls around the magnets",
            f"The thinnest is {mm(mag.wall)}, at the {thin.sides.thin_side} of {thin.label.lower()}: "
            f"under the {mm(s.wall_target)} aim, above the {mm(s.wall_min)} minimum.",
            "Printable on a well-tuned printer. For full walls, thicken the base there or scale up.",
            where=list(thin.sides.thin_surface),
        ))

    # ---- judge the chip ----------------------------------------------------
    chip_z0_lowest = s.magnet_top + s.gap_min
    ghost_chip: Pocket | None = None
    if chip.pocket is None:
        if chip.best_effort is None:
            if height < chip_z0_lowest + s.chip_height + s.wall_min:
                need_h = chip_z0_lowest + s.chip_height + s.wall_min
                fit_errors.append(issue(
                    "chip_too_short", "error", "The figure is too short for the chip pocket",
                    f"At its lowest the chip pocket sits between Z {chip_z0_lowest:.2f} and "
                    f"{chip_z0_lowest + s.chip_height:.2f} mm. With a {mm(s.wall_min)} wall above it the "
                    f"figure has to be at least {need_h:.1f} mm tall; it is {height:.1f} mm.",
                    "Scale the figure up, or make it taller.",
                    where=[0.0, 0.0, min(height, chip_z0_lowest)],
                ))
            else:
                fit_errors.append(issue(
                    "chip_no_material", "error", "No solid material where the chip has to go",
                    f"Between Z {chip_z0_lowest:.1f} and {s.chip_top_max:.1f} mm there is nothing solid "
                    f"within {s.chip_max_offset:.0f} mm of the magnets that could hold a "
                    f"Ø{s.chip_diameter:g} mm pocket.",
                    "The figure needs a solid section at that height, above the base.",
                    where=[0.0, 0.0, chip_z0_lowest + s.chip_height / 2],
                ))
        else:
            be = chip.best_effort
            z0 = s.magnet_top + be["gap"]
            ghost_chip = Pocket("chip", "chip", "Chip", round(be["x"], 3), round(be["y"], 3), z0,
                                s.chip_radius, s.chip_height, wall=be["wall"])
            ghost_chip.sides = sw = measurer.sides(ghost_chip.x, ghost_chip.y, z0, s.chip_radius, s.chip_height)
            f_, b_ = sw.by_side["front"], sw.by_side["back"]
            l_, r_ = sw.by_side["left"], sw.by_side["right"]
            d = s.chip_diameter
            lo_need, hi_need = d + 2 * s.wall_min, d + 2 * s.wall_target
            span = f"Z {z0:.1f} to {z0 + s.chip_height:.1f} mm"
            if f_ < s.wall_target and b_ < s.wall_target and f_ + b_ <= l_ + r_:
                why = (
                    f"Where the chip has to go ({span}) the figure is only {f_ + b_ + d:.1f} mm thick front "
                    f"to back. The pocket needs {lo_need:.1f} mm for {mm(s.wall_min)} walls, or "
                    f"{hi_need:.1f} mm for {mm(s.wall_target)}."
                )
            elif l_ < s.wall_target and r_ < s.wall_target:
                why = (
                    f"Where the chip has to go ({span}) the figure is only {l_ + r_ + d:.1f} mm wide. "
                    f"The pocket needs {lo_need:.1f} mm for {mm(s.wall_min)} walls, or "
                    f"{hi_need:.1f} mm for {mm(s.wall_target)}."
                )
            elif sw.thin_side == "top":
                why = (
                    f"There is only {mm(sw.by_side['top'])} of material above the chip pocket ({span}); "
                    f"it needs {mm(s.wall_min)}."
                )
            else:
                why = (
                    f"The best spot ({span}) still leaves only {mm(sw.minimum)} at the {sw.thin_side}; "
                    f"the minimum is {mm(s.wall_min)}."
                )
            fit_errors.append(issue(
                "chip_no_fit", "error", "The chip pocket doesn't fit",
                why + f" Every position within {s.chip_max_offset:.0f} mm of the magnets and every gap from "
                f"{s.gap_min:g} to {s.gap_max:g} mm was tried; the best leaves {mm(be['wall'])} walls.",
                "Thicken the figure at that height, or scale it up.",
                where=list(sw.thin_surface),
            ))
    else:
        cp = chip.pocket
        cp.sides = sw = measurer.sides(cp.x, cp.y, cp.z0, cp.radius, cp.height)
        if chip.tier == "relaxed":
            pairs = []
            if sw.by_side["front"] < WALL_CAP or sw.by_side["back"] < WALL_CAP:
                pairs.append(f"front {_wall_text(sw.by_side['front'])}, back {_wall_text(sw.by_side['back'])}")
            if sw.by_side["left"] < WALL_CAP or sw.by_side["right"] < WALL_CAP:
                pairs.append(f"left {_wall_text(sw.by_side['left'])}, right {_wall_text(sw.by_side['right'])}")
            issues.append(issue(
                "chip_wall_relaxed", "warning", "Thin walls around the chip",
                f"Full {mm(s.wall_target)} walls aren't possible anywhere in range. The thickest spot leaves "
                f"{mm(chip.wall)}, above the {mm(s.wall_min)} minimum"
                + (f" ({'; '.join(pairs)})." if pairs else "."),
                f"Printable on a well-tuned printer. For full walls, thicken the figure between "
                f"Z {cp.z0:.1f} and {cp.z1:.1f} mm, or scale it up.",
                where=list(sw.thin_surface),
            ))
        if chip.tier in ("moved", "raised_moved"):
            issues.append(issue(
                "chip_moved", "info", f"Chip sits {_where(cp.x, cp.y)} of the magnets",
                f"Directly over the magnets the walls would be under {mm(s.wall_target)}; here they are "
                f"{_wall_text(cp.wall)}.",
            ))
        if chip.tier in ("raised", "raised_moved"):
            issues.append(issue(
                "chip_raised", "info", f"Chip raised to a {chip.gap:g} mm gap",
                f"At {s.gap_min:g} mm above the magnets there was no spot with {mm(s.wall_target)} walls; "
                f"at {chip.gap:g} mm there is.",
            ))
        if chip.thicker_elsewhere:
            te = chip.thicker_elsewhere
            issues.append(issue(
                "chip_thicker_elsewhere", "info", "Thicker material is nearby",
                f"About {_wall_text(te['wall'])} walls are available {_where(te['x'], te['y'])} of the magnets, "
                f"against {_wall_text(cp.wall)} here. The chip stays over the magnets because that already "
                f"clears {mm(s.wall_target)}.",
            ))

    # ---- would a bigger model fit? ----------------------------------------
    relaxed = any(i["code"] in ("chip_wall_relaxed", "magnet_wall_relaxed") for i in issues)
    if fit_errors or relaxed:
        progress("Working out what size would fit", 0.80)

        s_full = smallest_fitting_scale(fld, measurer, s, s.wall_target)
        s_min = smallest_fitting_scale(fld, measurer, s, s.wall_min) if fit_errors else None
        actions = []
        if s_min and (not s_full or s_min <= s_full - 0.03):
            actions.append({
                "type": "scale", "value": round(scale * s_min, 4), "factor": round(s_min, 4),
                "label": f"Scale to {scale * s_min * 100:.0f}% ({s.wall_min:g} mm walls)",
            })
        if s_full:
            actions.append({
                "type": "scale", "value": round(scale * s_full, 4), "factor": round(s_full, 4),
                "label": f"Scale to {scale * s_full * 100:.0f}% (full {s.wall_target:g} mm walls)",
            })
        target = fit_errors[0] if fit_errors else next(
            i for i in issues if i["code"] in ("chip_wall_relaxed", "magnet_wall_relaxed")
        )
        if actions:
            target["actions"] = actions
            first = actions[0]
            target["fix"] += (
                f" At {first['value'] * 100:.0f}% of the file's size ({height * first['factor']:.0f} mm tall) "
                "everything fits; that size was checked."
            )
        elif fit_errors:
            target["fix"] += " Scaling alone won't fix it (checked up to 250%): the shape needs changing."
    issues += fit_errors

    # ---- cut, prove, measure ----------------------------------------------
    pockets: list[Pocket] = list(mag.pockets) + ([chip.pocket] if chip.pocket else [])
    shape = placed.solid
    artifacts: dict = {}
    proof = None
    if not fit_errors:
        progress("Cutting and checking the pockets", 0.86)
        shape, proof = cut(placed.solid, pockets)
        if proof.ok:
            issues.append(issue(
                "verified", "good", "Pockets verified",
                f"Checked on the finished mesh: watertight, {plural(len(pockets), 'sealed pocket')}, "
                f"{proof.volume_removed:.0f} mm³ removed, nothing touches a surface.",
            ))
        else:
            issues.append(issue(
                "verify_failed", "error", "The finished mesh failed its own check",
                f"After cutting, {proof.detail}. Nothing was exported.",
                "This is a bug in Soundpost, not your model. Please report it with the file.",
            ))
            shape = placed.solid

    status = worst(issues)
    offset = -placed.moved if s.keep_position else np.zeros(3)
    if status != "fail":
        tools = Manifold.batch_boolean([cylinder(p.x, p.y, p.z0, p.radius, p.height) for p in pockets], OpType.Add)
        shift = offset.tolist()
        artifacts["figure"] = mesh_arrays(shape.translate(shift))
        artifacts["pockets"] = mesh_arrays(tools.translate(shift))

    # ---- describe the pockets ----------------------------------------------
    shown = pockets + ([ghost_chip] if ghost_chip else [])
    rows = []
    for p in shown:
        sw = p.sides
        floor = min(s.wall_min, s.magnet_floor) if p.kind == "magnet" else s.wall_min
        ok = (p is not ghost_chip) and p.wall >= floor - TOL
        by_side = dict(sw.by_side) if sw else {}
        wall = min(p.wall, sw.minimum) if sw else p.wall
        if sw and not sw.capped:
            by_side[sw.thin_side] = min(by_side[sw.thin_side], wall)
        c = np.array(p.center) + offset
        rows.append({
            "key": p.key, "kind": p.kind, "label": p.label, "placed": p is not ghost_chip, "ok": bool(ok),
            "diameter": round(p.radius * 2, 4), "height": round(p.height, 4),
            "center": [round(float(v), 3) for v in c],
            "x": round(p.x, 4), "y": round(p.y, 4), "z0": round(p.z0, 4), "z1": round(p.z1, 4),
            "radius": round(p.radius, 4),
            "wall": round(wall, 3), "wall_capped": bool(wall >= WALL_CAP - 1e-6),
            "walls": {k: round(v, 3) for k, v in by_side.items()},
            "thin_side": sw.thin_side if sw and not sw.capped else None,
            "thin_at": [round(float(v), 3) for v in sw.thin_point] if sw and not sw.capped else None,
            "thin_surface": [round(float(v), 3) for v in sw.thin_surface] if sw and not sw.capped else None,
        })

    pauses = []
    if status != "fail":
        m0 = mag.pockets[0]
        pauses.append({"what": "magnets", "label": "Magnets", **pause_for(m0.z1, m0.z0, s.layer_height, s.first_layer_height)})
        pauses.append({"what": "chip", "label": "Chip", **pause_for(chip.pocket.z1, chip.pocket.z0, s.layer_height, s.first_layer_height)})

    progress("Drawing the sections", 0.93)
    try:
        secs = make_sections(shape, [
            {"key": r["key"], "kind": r["kind"], "ok": r["ok"], "x": r["x"], "y": r["y"],
             "z0": r["z0"], "z1": r["z1"], "radius": r["radius"]} for r in rows
        ], z_view_top=s.chip_top_max + 8.0)
    except Exception:  # noqa: BLE001 - drawings are a nicety; never fail the job for them
        secs = []

    result = _result(prep, placed, s, issues, rows, chip.gap if chip.pocket else None, chip.tier, pauses, secs,
                     down, yaw, scale, auto_used, offset, proof, t_start, measurer.calls)
    progress("Done", 1.0)
    return result, artifacts


def _result(prep, placed, s, issues, rows, gap, tier, pauses, secs, down, yaw, scale, auto_used, offset, proof,
            t_start, calls) -> dict:
    status = worst(issues)
    errors = [i for i in issues if i["severity"] == "error"]
    warnings = [i for i in issues if i["severity"] == "warning"]
    if errors:
        headline = errors[0]["title"]
    elif warnings:
        headline = f"Ready, with {plural(len(warnings), 'thing')} to check"
    else:
        headline = "Ready to print"
    return {
        "status": status,
        "headline": headline,
        "issues": prep.issues + issues,
        "setup": {"down": down, "yaw": yaw, "scale": round(scale, 6), "auto_down": bool(auto_used)},
        "model": {
            "name": prep.name, "format": prep.fmt, "units": prep.units,
            "size": [round(float(v), 2) for v in placed.size],
            "height": round(placed.height, 2),
            "triangles": prep.info.triangles, "source_triangles": prep.source_triangles,
            "volume_cm3": round(prep.info.volume * scale ** 3 / 1000, 2),
            "flat_areas": {k: round(v * scale ** 2, 1) for k, v in prep.areas.items()},
            "contact_area": round(placed.contact_area, 1),
        },
        "pockets": rows,
        "gap": round(gap, 3) if gap is not None else None,
        "chip_tier": tier,
        "pauses": pauses,
        "layer_height": s.layer_height,
        "first_layer_height": s.first_layer_height,
        "matrix": [round(float(v), 9) for v in placed.matrix.ravel()],
        "moved": [round(float(v), 3) for v in placed.moved],
        "export_offset": [round(float(v), 3) for v in offset],
        "keep_position": s.keep_position,
        "footprint": [np.round(p, 3).tolist() for p in placed.footprint],
        "sections": secs,
        "spec": s.to_dict(),
        "wall_cap": WALL_CAP,
        "proof": None if proof is None else {
            "ok": proof.ok, "cavities_added": proof.cavities_after - proof.cavities_before,
            "volume_removed": round(proof.volume_removed, 3), "volume_expected": round(proof.volume_expected, 3),
        },
        "engine": __version__,
        "seconds": round(time.time() - t_start, 2),
        "measurements": calls,
    }
