# Printing with pauses

The pockets are sealed. The parts go in during the print, at two pauses.

## Where to pause

The **Pockets** tab and the report list both pauses for your layer height:

- **Magnets:** with 0.2 mm layers, after layer 37 (Z 7.40 mm). Layer 38 roofs the pockets.
- **Chip:** after layer 157 (Z 31.40 mm) at a 12 mm gap. Layer 158 roofs the pocket.

A slicer samples each layer at its middle, so the roof is the first layer whose middle is at or
above the pocket top. Soundpost works the pause out from that. Set your layer height and first
layer height in Settings.

Slicers differ in whether "add a pause at layer N" pauses before or after that layer. **Check the
preview:** at the pause the pockets must still be open, and the next layer must close them.

## Notes

- Scale the figure in Soundpost, not in the slicer. The pockets are a fixed size; scaling
  afterwards scales them too.
- The pocket roofs are short flat bridges (6.25 mm and 4.5 mm). They print without support.
- Magnets jump to steel nozzles and to each other. Seat them fully before resuming, and mind
  their polarity if your figures should all face the same way on the box.
- The **Pockets only** download is the three cylinders by themselves, in the same position as the
  exported figure. Use it to cut the pockets in CAD, or as a negative part.
- Variable layer height isn't accounted for. If you use it, read the pause heights (Z) rather than
  the layer numbers.
