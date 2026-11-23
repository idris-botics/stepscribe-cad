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

## How a cover goes onto a base (T069)

A part with a cavity open on one side (its `inside` facts, see the part file's Dimensions) and another part lying over that opening
are reported as a join, `assembly.joins[]`, in the pack under "How the parts go together":

| Field | Meaning |
|---|---|
| `closes_toward` | the axis the cover travels along to go on (the opposite of the way the cavity opens) |
| `kind` | `rests_on_rim`, `lip_in_cavity` (part of the cover reaches into the cavity), `skirt_over_outside`, or both |
| `overlap_depth_mm` | how far the cover reaches below the rim of the base's walls (0 when it rests) |
| `gap_*_mm`, `clearance_mm` | the gap between the lip and the cavity walls at the two ends of each plan axis, and the smallest; 0 means touching |
| `fit` | by the smallest gap only: `interference` (below -0.05 mm), `close` (under 0.1), `slip` (under 0.5), `loose`, or `rests` |
| `held_by`, `mates` | fastener joints and mate IDs between the two; empty when none was found |

The base is the part with the bigger cavity. Everything is measured on the placed parts from their triangulations, so it is an
estimate. What holds a cover (a snap, friction, glue) cannot be told from the shape and is never guessed; the sentence says so.
The rim is the typical top of the walls round the cavity, not the highest point of the part. Not covered: a cover with several
lips of different depths (one depth and one set of gaps are given), a ledge cut into the base's wall, a cover over a cavity of
a part that is itself a cover of a third part, and a cover that slides on instead of coming straight down.

### Assembly order (T070)

The pack's "Assembly order" lists the bases, then the covers that go onto them, in the order of the joins above. It adds nothing
that is not in a join: the fit, the reach and the gaps come from the measurement, and what holds a cover is the fastener joints
between the two parts when there are some, otherwise the line says that a snap or friction is a guess. The order of two covers on
different bases is the order of their instance IDs, not a statement about which goes first in a workshop.

