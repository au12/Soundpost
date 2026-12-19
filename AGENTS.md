# AGENTS.md — working on Soundpost

Read this before changing anything. It records what Soundpost is for, what has been decided, and
what to leave alone. General rules for Adam's apps live in the app playbook; this file is only
what is particular to Soundpost, and wins over the playbook here. Update it in the same commit as
the change that prompted it.

## 1. The one goal

> **Drop in any figure model and get back a printable Tonie: the three pockets exactly to spec,
> proven sealed, or a plain account of what is wrong with the model and what to change.**

- **The spec is the product.** The pocket rules came from Adam's own prompt (kept verbatim at the
  end of this file). The engine implements them literally; `tests/test_engine.py` states them.
- **Never export something unproven.** If a wall is under the minimum, or the proof fails, there
  is no download. There is no "export anyway" and there shouldn't be: the minimum wall is a setting.
- **Every failure says what to change in the model**, with real numbers, in words a non-engineer
  can act on. "Doesn't fit" alone is a bug.
- **Family and strangers use it.** Obvious without a manual, phone and desktop both first-class.

**Out of scope:** writing or cloning tags (TeddyCloud does that), slicing, sculpting or general
mesh editing, accounts.

## 2. Decisions from the brief (19 Dec 2026)

- **Name:** Soundpost. Nothing with "Tonie" in the name: it is tonies GmbH's trademark and the
  repo is public. Say "custom Tonie" descriptively, with the disclaimer in the README.
- **v1 scope:** diagnose, place, verify, export. One-click fixes are the next phase.
- **Formats:** STL, 3MF, OBJ now. STEP in and out is the phase after.
- **Access:** home network only, no sign-in. Don't add auth without being asked.
- **Stack:** Python (FastAPI), manifold3d, NumPy/SciPy, plain JavaScript with three.js, no build
  step. No database: `/data` holds `settings.json` and a folder per model.
- **Port:** 8440, inside and out (A440). Chosen because none of the other `au12` templates use it.

## 3. Settled behaviour — don't regress

### Placement (see docs/how-it-works.md)

- **Magnets are never moved.** Midpoint at the centre of the base footprint (centre of area of
  the outline 0.6 mm above the bed), along X. If they don't fit, it is an error with advice.
- **Chip order:** over the magnets at the smallest gap → anywhere at that height → one gap step
  up, same two tries → thickest spot anywhere if full walls are impossible (accepted above the
  minimum, with a warning) → doesn't fit. Horizontal before vertical, always.
- **"Over the magnets"** = the chip's whole footprint inside the magnets' combined footprint.
- **Within a try:** maximise the thinnest wall; ties to the spot nearest the magnets; then centre
  front to back and snap to tidy coordinates only if that costs nothing.
- **The magnet floor is not judged against the wall settings.** It is the spec's own number and
  equals the default wall target exactly; judging it makes every result marginal.
- **Tolerance:** a measured wall within 0.005 mm of a threshold meets it (`TOL` in placement.py).
- **Print frame:** Z up, bed at 0, X across the width, front toward -Y, origin at the base centre.
  The export is in this frame unless *Keep the file's own coordinates* is on.

### Measuring

- **The grid proposes, exact measurement decides.** The thickness field is good to half a voxel
  and errs thin on purpose. Nothing from it is ever reported or compared with a threshold.
- **Search on the light copy, report from the real mesh.** Walls under 2.5 mm are always read
  from the real mesh (`EXACT_BELOW` in measure.py). The per-side breakdown comes from the light
  copy; the headline wall does not.
- **Keep the exact query's reach short.** The kernel's `min_gap` slows down sharply with mesh
  density and search length: a full 5 mm search on a dense local mesh took 2.5 s per call. Always
  crop to the air near the pocket and pass the smallest limit that answers the question.
- **Scale suggestions are measured, not estimated.** Scaling the model by s equals shrinking the
  pockets by s, so the real placement runs on the existing field. One percent of headroom is
  added. Fit is not monotonic in scale (a bigger figure can put its ankles at chip height), so
  the search scans upward for the first window that fits.

### Checks and words

- Severities: error (no export), warning (exported, look first), info, good.
- Issue codes are stable and documented in docs/checks.md. Add a row there with any new code.
- A model under half the needed height stops at one "far too small" error, instead of a pile of
  knock-on errors.
- Per-side walls are by the direction of the nearest outside point, not by which face of the
  pocket was sampled. So a low side wall can read as "top" when the nearest surface is a ledge
  diagonally above. That is correct, if odd; don't "fix" it without a better definition.

### Repair

- Only repairs that can't change the shape: stitch, drop junk, fix winding, cap flat openings,
  patch small holes, fuse overlapping shells. Anything bigger is reported with size and place.
- Trust a consistent file's orientation. A negative shell wrapped by a positive one is a cavity
  and stays; a negative shell on its own is an inside-out body and is turned.

### Server

- The engine runs in its own process (`worker.py`). The server kills it on a timeout or crash,
  fails that job in plain words, and starts a new one. Keep it that way.
- Container variables are only what is needed before the app starts. Everything about the
  pockets is a setting in the app, stored in `/data`.
- Strict CSP (`script-src 'self'`, `style-src 'self'`): no inline scripts, no inline `style`
  attributes in markup, no import map. Browser tests fail on any console error, which catches
  violations. Playwright's `wait_for_function` is itself blocked by this policy; wait on
  selectors instead.

### Look

- Drafting-table look: cool paper, ink, brass for magnets, verdigris for the chip, red only for
  trouble. System font, flat surfaces, hairlines. No glass, no gradients, no card grid.
- The side panel is three tabs (Checks, Pockets, Setup) on both desktop and phone, so the phone
  layout is never one long page.
- Icon: an outlined, hatched figure in section on the slate background, with the chip and magnet
  pockets drawn in their colours (Adam's choice of style and background, 19 Dec 2026). The figure
  must read as a toy at a glance: the first one, a bulb on a flared base, looked like something
  else entirely. The bear is in place; the robot and rabbit alternatives are in `design/icons/`.

## 4. Testing

- `python -m pytest tests -q`: engine, loaders, repair, API (through the real worker), and the
  UI in Chromium at desktop and phone sizes. Run it before every push; CI only runs on releases.
- Test models are built from primitives in `tests/conftest.py`. No fixture files, nothing borrowed.
- The spec tests are the contract. Change one only together with the rule it states.
- Not tested: a real printer, a real Toniebox, real slicer project files (the Bambu and Prusa
  3MF handling is written from the format, against hand-made files).
- The Docker image has only been built in CI, never in a chat (no Docker daemon there). The
  workflow smoke-tests the container before publishing.

## 5. Releases, commits and docs

- Version lives in `VERSION`. A release is one commit on `main`: bump, changelog section,
  roadmap, docs, tests. CI makes the tag, the release and the images.
- Commits: `vX.Y.Z: summary` for a release, `Area: what changed` otherwise.
- README is the front page; detail goes in `docs/`. Retake screenshots after any visible change
  (`scripts/screenshots.py`).

## 6. Avoid

- A general mesh library (trimesh and friends). The three loaders are small, and owning them is
  what lets every failure be explained.
- Judging anything by the grid alone.
- Full-length exact distance queries on the whole mesh.
- Putting "Tonie" in a name, a package or the image.
- Moving the magnets automatically.

## 7. Open decisions — Adam's call

- Which figure the icon shows: bear (in place), robot or rabbit.
- Whether the footprint centre should be the centre of area (as now) or the bounding-box centre.
- Whether the chip's 15 mm sideways limit is right for how the box reads tags. Nobody has
  measured it.

## 8. The spec, as Adam wrote it

> Add three sealed internal voids (fully enclosed, not open to any surface) to this model. They
> hold parts inserted during a print pause.
>
> Orientation: All voids are cylinders with their axes vertical, perpendicular to the flat bottom
> of the figure (the Z axis in a Z-up model).
>
> Magnet pockets (for 6 x 6 mm magnets):
> - Two cylinders, 6.25 mm diameter x 6.25 mm tall.
> - Bottom of each cylinder 1.2 mm above the bottom of the figure.
> - 10 mm apart center to center, spaced along the figure's width (left-right when facing the front).
> - Center the pair under the figure, so their midpoint is at the center of the base footprint.
>
> Tonie chip pocket:
> - One cylinder, 4.5 mm diameter x 12 mm tall.
> - Its bottom face must be 12–15 mm above the top faces of the magnet pockets.
> - Place it where the figure is thickest at that height, and center it within the figure's
>   front-to-back thickness. If possible, keep it over the magnets.
> - Aim for at least 1.2 mm of material between the chip pocket and every outer surface.
>
> If the constraints conflict:
> - Diameters, heights and the 12–15 mm gap are fixed.
> - Adjust the chip's horizontal position first, then move it up within the 12–15 mm range to
>   find thicker material.
> - If 1.2 mm walls are still impossible, keep at least [0.8] mm, keep the walls equal on opposite
>   sides, and tell me.
>
> When done, also report the center coordinates of each void, the actual chip-to-magnet gap, and
> the minimum wall thickness around each void.
