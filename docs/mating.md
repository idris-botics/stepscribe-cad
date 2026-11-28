# Mating features: which feature meets which, and the gap

In an assembly, `02_assembly.md` has a **Mating features** section and `report.json` has `assembly.mates` (left out when
none are found). Each row is numbered `MT001`, names the two instances, cites the feature of the first (a cut-out `C001` or a
hole `H001`) and what meets it in the second, and gives the clearance in mm. Only parts whose boxes are within 2 mm of each
other are looked at.

| Kind | What is found | Clearance |
|---|---|---|
| `groove_rib` | a cut-out of one part with two opposite walls, and a face of the other part facing each wall, parallel to it and over it (a rib, tab or block) | the two gaps added (the width of the cut-out minus the width of what is in it); each side is reported too |
| `pin_hole` | a full cylinder of one part in a coaxial bore of the other, over some length | the diametral difference, hole minus pin |

The class comes from the number only: **clearance** above 0.01 mm, **transition** within 0.01 mm either way, **interference**
below. It never says a fit is good or bad. The numbers are measured on the faces; nothing is taken from a catalogue, a tolerance
standard or a material.

For a groove and rib the second part is cited by its face IDs (`faces F0002 and F0010`), because the tool has no rib feature;
for a pin the boss ID is used when the pin is a recognised boss, else its face.

## Not covered

A cut-out with more than one pair of walls (a rectangular pocket) is reported once, for its closest pair of walls. Curved walls,
a lid against a pocket outline, a tongue with draft, and a gap along the facing axis between a cover and a floor are not paired.
Overlapping solids and gaps under 0.05 mm that the contact list calls an edge touch are separate tasks (T003, T005) and are
unchanged here. A file with one part has no table; a file whose two parts do not face each other prints "none found".
