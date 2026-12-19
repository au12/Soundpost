# Checks

Every finding has a severity: a **problem** stops the export, a **check** is exported but worth a
look, a **note** tells you what Soundpost did or noticed.

## The file

| Finding | Meaning | What to do |
|---|---|---|
| Couldn't read the file | Not STL, 3MF or OBJ, empty, damaged, or cut off | Export it again; try binary STL |
| The mesh is too dense | More triangles than the limit in Settings | Decimate it; a figure keeps all printable detail under a million |
| About this file (note) | Slicer-only parts (modifiers, negative volumes, supports) were left out of a project file | Nothing |

## The mesh

| Finding | Meaning | What to do |
|---|---|---|
| Stitched seams (note) | Open edges within a hair of each other were joined | Nothing |
| Removed junk triangles (note) | Collapsed or doubled triangles were dropped | Nothing |
| Turned inside-out faces (note) | Some faces pointed the wrong way | Nothing |
| Turned inside-out bodies (note) | A whole body was inside out | Nothing |
| Fused overlapping shells (note) | The file was several shells passing through each other; they are now one solid, as a slicer prints them | Nothing |
| Closed holes (note or check) | Flat openings were capped, small holes patched. A check if one was large | Look at the closed-off area |
| **The mesh isn't closed** | An opening too big or too ragged to close safely. Size and place are given | Close it in your modelling tool, or use *Fix model* in PrusaSlicer or Bambu Studio |
| **Surfaces meet along shared edges** | An edge belongs to three or more faces: two parts touching along an edge, or internal faces | Union the parts, or run a mesh repair |
| **No consistent inside** | Part of the surface is twisted | Rebuild that part |
| **No volume** | The surface encloses nothing | Check the export |

## The model

| Finding | Meaning | What to do |
|---|---|---|
| Stood the model up (note) | Its flat base faced another way in the file | Change it under Setup if wrong |
| **Far too small** | Under half the height the pockets need. STL and OBJ carry no units | Pick the unit it was drawn in, or set the height |
| Very large (check) | Over 400 mm tall | Set the height you want |
| Doesn't sit flat (check) | Little of the figure touches the bed | Trim the bottom flat or add a base |
| Hollow inside (check) | Sealed cavities already exist. Walls are measured to them too | Fill them if they shouldn't be there |
| Separate pieces (check) | More than one body in the file | Join them, or upload just the figure |

## The magnets

| Finding | Meaning | What to do |
|---|---|---|
| **Nothing solid at the centre of the base** | The figure stands on feet, or the base is a ring or hollow | Add a solid base under the middle: at least 18.6 mm wide, 8.7 mm deep, 8.7 mm tall |
| **A magnet pocket would break through** | Part of a pocket is outside the figure | Thicken the base there, or scale up |
| **Walls too thin** | Under the minimum wall | Thicken the base there, or scale up |
| Thin walls (check) | Under the aim, above the minimum | Fine on a well-tuned printer |

## The chip

| Finding | Meaning | What to do |
|---|---|---|
| **Too short** | The figure ends below where the chip pocket has to be | Scale up or make it taller |
| **No solid material** | Nothing solid within reach at chip height | The figure needs a solid section there |
| **Doesn't fit** | Every position and gap was tried; the best is under the minimum wall. Thickness found and needed are given | Thicken it at that height, or scale up |
| Thin walls (check) | Full walls are impossible; the thickest spot clears the minimum | Fine on a well-tuned printer |
| Chip sits to one side (note) | Moved sideways to find full walls | Nothing |
| Chip raised (note) | Raised within the gap range to find full walls | Nothing |
| Thicker material is nearby (note) | The chip stays over the magnets because that already clears the aim | Nothing |

## The result

| Finding | Meaning |
|---|---|
| Pockets verified | The finished mesh passed the proof (see [How it works](how-it-works.md)) |
| **Failed its own check** | A bug. Nothing was exported. Please report it with the file |

The numbers above are for the default settings.
