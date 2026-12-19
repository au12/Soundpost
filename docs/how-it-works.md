# How it works

## The frame everything is measured in

After you choose which way is up and which way the figure faces, Soundpost stands it on the bed:

- **Z** is up, with the bed at Z = 0.
- **X** runs across the figure's width. Left and right are as you see them from the front.
- **Y** runs front to back. The front faces -Y.
- The origin is the **centre of the base footprint**: the centre of area of the figure's outline
  0.6 mm above the bed (high enough to ignore a chamfer, low enough to still be the base).

Pocket centres in the report are in this frame. Turn on *Keep the file's own coordinates* in
Settings to get them, and the export, in the file's frame instead.

## The magnet pockets

Fixed by the spec, never searched:

- Two vertical cylinders, Ø6.25 × 6.25 mm.
- Bottom 1.2 mm above the bed.
- 10 mm apart centre to centre, along X.
- Their midpoint at the origin.

If they don't fit there, that is an error, with the reason. Soundpost does not move them, because
they are what centres the figure on the box. When there is room nearby it says where, which
usually means the solid part of the base is off-centre.

The floor under the magnets is the spec's own number, so it is not judged against the wall
settings. Their side and top walls are.

## The chip pocket

One vertical cylinder, Ø4.5 × 12 mm, its bottom 12 to 15 mm above the magnet tops. Where it goes
is searched, in the order the spec gives:

1. **Over the magnets, at 12 mm, with full walls.** "Over the magnets" means the chip pocket's
   whole footprint lies inside the combined footprint of the two magnet pockets.
2. **Anywhere at that height, with full walls.** Horizontal moves come before raising it. It may go
   up to 15 mm sideways (a setting).
3. **The same two tries a step higher**, in 0.25 mm steps, up to 15 mm.
4. **If full walls are impossible everywhere:** the thickest spot there is, at any allowed height.
   Accepted with a warning if it clears the minimum wall.
5. **Otherwise it doesn't fit.** The best attempt is shown, with what the figure would need.

Within each try the spot chosen is the one whose thinnest wall is thickest. That centres the chip
in the figure's thickness whenever the front and back walls are the tight ones, which is how
"equal walls on opposite sides" comes out. Ties go to the spot nearest the magnets. The position is
then centred front to back in the material and snapped to tidy coordinates, but only when that
costs nothing.

If the chip stays over the magnets although thicker material is close by, the report says so.

## How walls are measured

A wall is the true 3D distance from a pocket to the nearest point that is not solid figure: the
outside surface, the bed side, or a cavity the model already had.

1. **A thickness field** is built once: the lower part of the figure is sliced into 0.2 mm voxels
   and each is given its distance to the nearest non-solid voxel. This answers "how thick would the
   walls be with the pocket here?" for every position at once, so the search is exhaustive.
2. **Every decision is re-measured exactly.** The field is good to about half a voxel. Anything
   compared with a threshold or reported is measured on the real mesh with the geometry kernel.
3. **The thinnest side** comes from a dense sampling of the pocket surface, each point measured to
   the nearest triangle. A wall belongs to the side its nearest outside point lies on.

Walls of 5 mm or more are reported as "5+". On dense meshes, searching is done against a copy
simplified by at most 0.02 mm; walls under 2.5 mm are always read from the real mesh.

A measured wall within 0.005 mm of a threshold counts as meeting it.

## The proof

After cutting, the finished mesh alone is checked:

- it is a closed solid,
- it has exactly three more sealed cavities than before,
- each has the volume of its pocket, and
- the volume removed equals the three pockets together.

A pocket that touched any surface, or ran into an existing cavity, fails at least one of these.
If the proof fails nothing is exported, and that is a bug to report.

## What size would fit

When something doesn't fit, Soundpost finds the smallest enlargement that makes everything fit.
It doesn't rebuild the model: a model scaled up by *s* with pockets of size *d* has the same
walls, times *s*, as the model as it is with pockets of size *d / s*. So it runs the real
placement with shrunken pockets, narrows in on the answer to the percent, and adds one percent of
headroom.
