# Roadmap

## Shipped

- **v0.1.0** Pockets to spec, placement by the conflict rules, exact walls, proof after cutting,
  plain-words checks with fixes and a measured scale suggestion, STL/3MF/OBJ, 3D view and sections.

## Next, in order

1. **One-click fixes.** Flatten the bottom, add a base disc, level a tilted base, and rebuild a
   badly broken mesh as a solid. Today these are reported, not done.
2. **STEP in and out.** Read STEP, and write STEP with true cylindrical pockets. Adds OpenCascade
   (about 250 MB of image).
3. **Hands-on placement.** Drag the chip, or shift the magnets, and watch the walls update.
4. **Presets** for other magnets and tags, and **batch** for several figures at once.

## Ideas

- Keep multi-colour paint from Bambu, Orca and Prusa projects. Possible because sealed pockets
  don't touch the outer surface: the original mesh can be kept and the pockets appended.
- A slicer-ready 3MF with the pauses already set.
- Variable layer heights in the pause list.
- A wall-thickness heat map on the model.

## Deferred

- **Sign-in and public hosting.** Asked and answered at the start: home network only. Revisit if
  it is ever shared outside the house; see docs/security.md for what that would need.
- **Writing or cloning tags.** Out of scope for good: that is TeddyCloud's job.
