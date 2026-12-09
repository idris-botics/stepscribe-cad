# Parts that are not in the STEP file: `components:`

A STEP file holds only the bodies it was exported with. The board, the connectors, the buttons and the
switch lever that go inside are usually missing, so nothing about them can be measured. Type them in once,
in `design_context.yaml`. Every number is yours, in mm. Each one is printed as "Stated by the designer"
and none is built in (no catalogue, no product values).

```yaml
components:
  - name: main board              # required; other entries refer to it by this name
    kind: board                   # board, connector, switch, button, display, battery, motor, servo, sensor or other
    inside: PRT001                # the part that holds it (ID or name); default: the part with the largest recess
    size_mm: [40.0, 22.0, 1.6]    # width, length, thickness
    z_bottom_mm: 3.0              # underside above the floor of the recess
    position_mm: [10.0, 8.0]      # x, y of the lower corner, in the model frame
    rotation_deg: 0               # optional: turn of the box about Z; otherwise size_mm runs along X and Y
    mass_g: 12.0                  # optional: printed as stated; not yet used in any load or mass
    unsure: false                 # true: this entry is printed but none of its checks run
    tallest_part_mm: 4.5          # the tallest thing on the board, above its top face
  - name: slide switch
    kind: switch
    mounted_on: main board                # heights are then measured from the top face of that board
    lever: {height_mm: 6.5, direction: "+x", travel_mm: 3.0}
  - name: usb connector
    kind: connector
    opening: {size_mm: [9.0, 3.2], face: "-y", centre_mm: [20.0, 9.0]}   # centre: the two axes along the face
  - name: button
    kind: button
    position_mm: [30.0, 15.0]
    height_mm: 5.0
```

## The frame, stated once

Every position and height is in the **model frame, in mm, the same as `report.json`**. Sizes run along the model axes unless `rotation_deg` (about Z) is given; the check then uses the box around the turned board. With `inside:` set, heights are measured from the floor of that part's recess; without it, from the floor of the largest recess. The page names the recess and the part ID it used.

Every value is optional. A value left `null`, or an entry with `unsure: true`, is printed as "Not checked: ... value not given" and that check does not run. The section is printed on the design-context page ("Components inside the design").
Nothing is added to `report.json` except warnings; a run without the section is unchanged.

## What is checked

The checks use only your numbers and what was measured on the parts. The recess is the part's largest recess or
stepped cut-out with a measured depth (or the one in the part named by `inside`); the page says which one it used.

- **The board fits the recess.** The board's two larger sides against the narrowest level of the recess, either way
  round. A board that is too big gives a warning with both sets of numbers; otherwise the line gives the clearance on the two sides "(stated and measured sizes, tolerances not considered)". No line says that a part "fits".
- **Height.** The top of the board (and its tallest part), of a button (`height_mm`), or of a switch lever is compared
  with the depth of the recess. A cover is assumed to close the mouth, so the lever's check reads "the cover's inner face".
  With `mounted_on:` the height starts at the top face of that board; without it, at the floor.
- **An opening has a cut-out.** For `opening:` with a `face` and a `centre_mm`, a cut-out that faces that way must be
  within 2 mm on each axis. For a face on X the centre is (y, z), on Y it is (x, z), on Z it is (x, y), in the model frame.
  When the opening has a `size_mm`, a cut-out more than 0.1 mm smaller is reported.

Every warning line ends with what it assumed (which recess, that a cover sits at the mouth, that cut-outs were searched within 2 mm in the model frame). A `mass_g` is printed as stated and the page says it is not yet used in the loads.

Limits: the file is read with `yaml.safe_load`; at most 200 entries; a size, height or coordinate beyond 100 000 mm, a mass beyond 1 000 000 g, a turn beyond 360 deg, or a text over 300 characters is reported and not used; sizes, heights and masses cannot be negative (positions can, in the model frame). A value that cannot be used (a negative size, a direction that is not +x, -x, +y, -y, +z or -z, an unknown key, a name used twice) is
reported as a warning and left out. An entry that is not a mapping is refused when the file is loaded.

Not checked: a button or connector position against a cut-out, the board against the pocket's height of a stepped floor, anything
about parts that are not inside a recess.
