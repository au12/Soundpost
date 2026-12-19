# Changelog

## v0.1.0 — 2026-12-19

The first version: upload a figure, get it back with the three pockets in it, or a plain account
of why it can't take them.

### Added
- **Pockets to spec.** Two magnet pockets (Ø6.25 × 6.25 mm, 1.2 mm floor, 10 mm apart across the
  width, centred under the figure) and a chip pocket (Ø4.5 × 12 mm, 12 to 15 mm above the magnets).
- **Chip placement by the conflict rules.** Over the magnets first; sideways before upward; down to
  the minimum wall with equal opposite walls and a warning; otherwise it doesn't fit and says so.
- **Real wall measurement.** True 3D distance from each pocket to the nearest surface or cavity,
  with the thinnest side named and marked on the model.
- **Proof after cutting.** Watertight, exactly three new sealed cavities, removed volume equals
  the pockets.
- **Plain-words checks with fixes.** Mesh damage, no flat base, standing on feet, hollow models,
  wrong units, too thin, too short. Each says what to change.
- **The smallest size that fits**, measured rather than estimated, as a one-click button.
- **Mesh repair that doesn't change the shape.** Stitches seams, turns inside-out faces, caps flat
  openings, patches small holes, fuses overlapping shells.
- **STL, 3MF and OBJ in; STL and 3MF out**, plus the pockets on their own and a text report with
  pocket centres, the gap, walls and pause layers.
- **3D view** with x-ray, solid and cutaway looks, and section drawings through the pockets.
- **Turn and size the model** before the pockets go in; a model lying on its side is stood up.
- **Every dimension is a setting**, saved on the server.
- **Unraid template, Compose file, multi-arch image**, installable as an app on a phone.
