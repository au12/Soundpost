"""The plain-text report: what Adam's original prompt asked to be told.

"Report the center coordinates of each void, the actual chip-to-magnet gap,
and the minimum wall thickness around each void", plus what was changed,
what to check, and when to pause the print.
"""
from __future__ import annotations

_MARK = {"error": "PROBLEM", "warning": "CHECK", "info": "note", "good": "ok"}


def _wall(row: dict, cap: float) -> str:
    if row["wall_capped"]:
        return f"{cap:.0f}+"
    return f"{row['wall']:.2f}"


def text_report(result: dict, version: str) -> str:
    m = result["model"]
    cap = result.get("wall_cap", 5.0)
    out: list[str] = []
    w = out.append
    w(f"Soundpost {version} report")
    w(f"Model:   {m['name']}")
    setup = result.get("setup")
    if setup:
        size = " x ".join(f"{v:.1f}" for v in m["size"])
        w(f"Size:    {size} mm (X x Y x Z), {setup['scale'] * 100:.0f}% of the file")
    w(f"Result:  {result['headline']}")
    w("")

    rows = [r for r in result.get("pockets", [])]
    if rows:
        frame = "the file's own coordinates" if result.get("keep_position") else \
            "X across the width, Y front to back, Z up from the bed; origin at the centre of the base"
        w(f"Pockets (mm; {frame})")
        w(f"  {'':<18}{'centre X':>9}{'Y':>9}{'Z':>9}   {'dia x height':<14}{'min wall':>9}  thinnest at")
        for r in rows:
            c = r["center"]
            name = r["label"] + ("" if r["placed"] else " (best try)")
            w(
                f"  {name:<18}{c[0]:>9.2f}{c[1]:>9.2f}{c[2]:>9.2f}   "
                f"{r['diameter']:g} x {r['height']:g}".ljust(60)
                + f"{_wall(r, cap):>9}  {r['thin_side'] or '-'}"
            )
        w("")
        if result.get("gap") is not None:
            mag = next(r for r in rows if r["kind"] == "magnet")
            chip = next(r for r in rows if r["kind"] == "chip")
            w(
                f"Chip-to-magnet gap: {result['gap']:.2f} mm "
                f"(magnet tops at Z {mag['z1']:.2f}, chip bottom at Z {chip['z0']:.2f}, above the bed)"
            )
            w("")
        w("Walls by side (mm; front is -Y, left is -X seen from the front)")
        for r in rows:
            sides = "  ".join(
                f"{k} {cap:.0f}+" if v >= cap - 1e-6 else f"{k} {v:.2f}" for k, v in r["walls"].items()
            )
            w(f"  {r['label']:<18}{sides}")
        w("")

    if result.get("pauses"):
        w(f"Pauses, for {result['layer_height']:g} mm layers (first layer {result['first_layer_height']:g} mm)")
        for p in result["pauses"]:
            w(
                f"  {p['label']:<8} pause after layer {p['after_layer']} (Z {p['z']:.2f} mm), before layer "
                f"{p['roof_layer']} roofs the pocket. It is {p['open_depth']:.2f} mm deep at that point."
            )
        w("  Check in the slicer preview that the pockets are still open at the pause.")
        w("")

    if not result.get("keep_position") and setup and any(abs(v) > 1e-6 for v in result.get("moved", [])):
        mv = result["moved"]
        w(f"The figure was set on the bed and centred: moved by X {mv[0]:.2f}, Y {mv[1]:.2f}, Z {mv[2]:.2f} mm")
        w("after turning and scaling.")
        w("")

    issues = result.get("issues", [])
    if issues:
        w("Findings")
        for i in issues:
            w(f"  [{_MARK[i['severity']]}] {i['title']}")
            if i.get("detail"):
                w(f"      {i['detail']}")
            if i.get("fix"):
                w(f"      What to do: {i['fix']}")
    return "\n".join(out) + "\n"
