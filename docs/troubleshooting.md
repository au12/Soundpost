# Troubleshooting

**Unraid can't pull the image.** The GHCR package has to be public. Its owner sets that once, in
the package's settings on GitHub.

**"The engine stopped while working on this model."** It ran out of memory or crashed on that
file. Decimate the mesh, or give the container more memory. The server restarts the engine by
itself.

**The model is lying on its side.** Under **Setup**, pick the side it stands on. Each choice shows
how much flat area that side has; the largest is usually the base.

**The magnets are along the wrong direction.** They run across the width. Under **Setup**, turn
the figure so its front faces the "front" mark on the bed.

**It says the mesh isn't closed, but my slicer prints it.** Slicers guess at broken meshes. A
sealed pocket needs a mesh that really is closed. Use *Fix model* in PrusaSlicer or Bambu Studio
and upload the repaired file.

**The suggested scale makes the figure too big.** Thicken the model where the report says instead,
or lower *Thinnest wall to accept* in Settings if your printer makes good thin walls.

**The 3D view is blank.** It needs WebGL. Everything else, including the downloads and the
section drawings, works without it.

**I changed a setting and nothing happened.** Saving re-checks the open model. If none is open,
the new settings apply to the next one.
