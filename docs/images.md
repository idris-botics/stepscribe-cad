# Images

`pack` and `export` take `--images none | basic | standard | full` (default `basic`; `--no-images` still works and means `none`).

| Set | What a pack gets |
|---|---|
| `none` | no images |
| `basic` | exactly the images of earlier versions: assembly iso, front, top and exploded views, the kinematics view of a robot, and an iso and an axis view per part |
| `standard` | basic, plus the types below that are marked standard |
| `full` | standard, plus the types marked full |

## What draws them

VTK draws the images, off-screen, with the computer's OpenGL. Where VTK cannot draw (a virtual machine without a graphics driver, a server without a display), stepscribe's own software renderer draws them instead, and the pack's read-me says so. `STEPSCRIBE_RENDERER` chooses: `auto` (that rule, the default), `vtk` (images only from VTK; none where it cannot draw) or `numpy` (always the software renderer).

The software renderer needs no graphics driver, no display and no particular thread. It shades each triangle flat with the same lights and draws the same black edges, and places the same labels; edges can fall on a neighbouring pixel, and it is slower on parts with many long thin triangles (a plate with 600 holes: 0.9 s against 0.2 s per image, measured on Windows). Equal triangles and camera give equal pixels on every platform; a test holds a frozen picture. Analyses on different platforms can differ in the last digits of the triangles, so whole packs are not promised to match byte for byte.

## Which set to use

| Use | Set | Why |
|---|---|---|
| Quick look, small packs, a pipeline that only needs the overview | `basic` (default) | the images of earlier versions: assembly views, the kinematics view and an iso and an axis view per part; no extra time |
| Handing the pack to an AI in chat | `standard` | adds the images that answer the questions people ask a model: hole map, three-view drawing, weak-spot overlay and, for assemblies, contact map, link colour map and the kinematic diagram with joint axes. Captions are plain facts in the text and in `images/INDEX.md`, so a model that cannot see images still gets them |
| A human reviewing the design | `full` | adds feature highlight, section view, wall-thickness heat map and joint ranges (when the designer gave ranges): the pictures a reviewer wants to look at, at the price of the most files |

Measured on a six-axis robot-arm model (not in the repository; 16 parts, 7 links; render stage only, analysis restored from its report; Windows, nothing else running; times move by about 10 % between runs, sizes do not):

| Set | Render time | Images folder | Extra images |
|---|---|---|---|
| `basic` | 71.6 s | 4.04 MB (30 files) | 0 |
| `standard` | 118.2 s (+46.6 s) | 5.67 MB (+1.63 MB) | 31 |
| `full` | 190.5 s (+118.9 s) | 6.95 MB (+2.91 MB) | 64 (the cap of 60 per-part images is reached) |

The analysis itself does not change with the set; only the render stage grows. A small part adds a few seconds (the fixtures of the test suite: 5 to 30 s for `full`). `--image-max-side` (default 1200 px) keeps each image small for vision input.

The default stays `basic`, so default packs, their size and their run time do not change, with one deliberate exception: no image set draws a part name any more (the assembly legend, the part-image panel title and the link legend show IDs and counts only), because a name drawn into an image is a way to put instructions into it. The extra images have at most `--image-max-side` pixels on their longest side (default 1200) and at most 20 parts get a per-part image of each type (60 extra images in all), so AI vision input stays small. Rendering is offscreen and deterministic: the same input gives the same file names and label positions.

Every label drawn on an extra image is an ID (`PRT`, `H`, `P`, `W`, ...) or a number, never a name from the file: a name drawn into an image would be a way to put instructions into it. `images/INDEX.md` lists each extra image with what it shows, the IDs on it and the text section it pairs with, and the same caption stands next to the image reference in the part Markdown, written as plain facts so an AI that cannot see images can use it. An image type that cannot be drawn for a part (no holes, too many faces, an error) is skipped and named in the "Not drawn" section of the index; it never stops the pack. The read-me names the image set when it is not `basic`.

## Hole map (`standard`)

`images/parts/PRT001_holes.png`, per part with holes: the part seen along its main hole axis, every hole circled (red through, blue blind) and labelled with its ID and diameter in mm (`H003 dia 5.1`), plus the pattern ID where the hole belongs to a recognised pattern (`P001`). At most 40 holes are labelled; the rest stay in the hole table.

## Three-view drawing (`standard`)

`images/parts/PRT001_views.png`, per part: front, top and right orthographic views on one sheet with the overall width and height of each view drawn as dimension lines in mm (where the view is large enough to hold them) and the overall size written in the fourth cell.

## Weak-spot overlay (`standard`)

`images/parts/PRT001_weak.png`, per part that a weak spot names: the part in grey with each finding marked in its severity colour (red high, orange medium, yellow low, blue info) and labelled with its ID and the feature it refers to (`W001 H004`). For an edge-distance finding the black line is the measured distance from the hole wall to the nearest face, with its length in mm; it is measured in 3D, so it can look short when it runs along the viewing direction. Findings that name no single part (tipping, interference, floating part) are not drawn.

## Feature highlight (`full`)

`images/parts/PRT001_features.png`, per part with features: an isometric view with a marker at every hole (red ring), cut-out, slot and pocket (blue), boss (orange), fillet (green) and chamfer (purple), each named by its ID, with a colour key. The first 12 fillets and chamfers are marked; a feature on a face turned away from the view is left out and named in the "Not drawn" notes of the index.

## Cut sheet and Cross-sections table (`full`, `--include sections`)

The Cross-sections table in each part file and `images/parts/PRT001_cuts.png` show the part cut at the heights where its shape changes, along X, Y and Z (part axes). A cross-section can only change where a face begins or ends along the axis, so the heights are the ends of the faces, rounded to 0.01 mm; the part is cut once inside each stretch between two of them and stretches that give the same cut (area and outline within 0.5 percent, same islands and holes) are one row. At most 24 rows per axis are listed (the ones with the largest change in area; the text says how many were left out), and at most 150 cuts are made along one axis. The sheet is a grid of the six cuts with the largest change, drawn flat as outlines, each titled with its axis and height and the size, area, islands and holes. It costs a few seconds for a part with many faces (about 14 s for a cover with 264 faces), so `basic` and `standard` do not make it.

## The sides and the inside (`full`, `--include inside`)

Two pictures for what the front, right and top views leave out.

- `images/parts/PRT001_below.png`, one per part: the **bottom, back and left** views as orthographic views with the overall sizes drawn. With the `views` sheet (front, right, top) all six sides of the part are shown, so the underside of a cover and the back of a part are there.
- `images/assembly_opened.png`, one per assembly that has a **lid**: the part that covers the others is lifted off. Left: what is under it, seen from high above and in front, so the inside of a housing shows (its compartments, ribs and posts, and small parts in place). Right: the lifted part alone, seen from below, so its underside shows (ribs, clips, recesses). The titles name the lifted part.

The lid is the highest part that has another part below it and whose footprint, seen from above, spans at least 40% of the whole assembly's footprint. If no part qualifies (a single part, parts side by side, a base with a small part on top) the picture is not made and the index says why. The MCP `render_view` tool and `stepscribe render --view` also take the views `bottom`, `back`, `left`, `under` (an iso from below) and `inside` (a steep iso from above).

## Detail sheet (`full`, `--include details`)

`images/parts/PRT001_details.png`, per part with a cut-out whose narrow side is under 3 mm: a grid of zoomed panels, the smallest cut-out first, at most 12 (the index and the caption say how many more there are). Each panel looks straight at the face the cut-out is cut into, centred on the cut-out; its frame is six times the cut-out's width and never narrower than 2 mm, so a 0.5 mm groove is a sixth of the panel wide (about 65 px on a 1200 px sheet; raise `--image-max-side` for more). The title is the ID, the role and the way it faces (part axes), the second line is its width, length and depth in mm, and a bar at the bottom is a scale. It shows the cut-out as it looks from outside; the depth is in the text and in the cross-section sheet. Holes are not drawn here (the hole map has them).

## Section view (`full`)

`images/parts/PRT001_section.png`, per part with a hole, cut-out or pocket: the part cut by a plane that runs along the axis of its widest hole (square to the world axis that axis lies furthest from), or across the longest extent when there is no hole. The material on the + side of the plane is removed and the cut face (red) is seen from that side, so wall thickness and the inside show. The plane is named in the title and the caption (`x = 12.00 mm`, part frame). If the cut fails the image is skipped and the index says so.

## Contact map (`standard`, assemblies)

`images/contact_map.png`: the assembly with the parts of the selected contacts in colour and every other part grey, and each contact ID (`C001`, ...) placed where the bounding boxes of its two parts meet (a position estimate; the contact record has no point). Selected: contacts with a touching face or a fit (not near misses or edge touches), largest patch first, at most 12; the caption in `images/INDEX.md` and in the overview lists their IDs, instances, kind and patch area in mm2. A single part has no contact map; the index says so.

## Link colour map (`standard`, robots)

`images/link_map.png`: the assembly coloured by rigid link group (the ground link grey), each part labelled with its link ID and a legend of the link IDs. It is drawn only when the kinematics found joints; otherwise the index says so. Unlike `kinematics_iso.png` (basic), it carries no names and no joint arrows.

## Kinematic diagram and joint axes (`standard`, robots)

`images/kinematic_diagram.png`: a skeleton in the zero pose of the file over a faint outline of the model. Links are bars (from the joint that carries a link to the joints it carries), the base is a square, and each joint is an arrow along its axis labelled with its ID and axis direction (`KJ2 (0.00, 1.00, 0.00)`). `images/kinematic_axes.png`: the joint axes as labelled arrows on the shaded model. Both are drawn only when the kinematics found joints, and carry IDs and numbers only.

## Joint ranges (`full`, robots with ranges from the designer)

`images/kinematic_ranges.png`: the skeleton with every joint that has a range in `design_context.yaml` drawn at the low end (blue) and the high end (green) of it, over the zero pose (grey); the links below a joint move with it. A joint whose range only comes from the motion check is not drawn. Without designer ranges the image is skipped and the index says so.

## Wall-thickness heat map (`full`, only where thickness was sampled)

`images/parts/PRT001_walls.png`, per part with a sampled wall thickness: the part in grey with a dot at every visible sample, coloured red (thinnest) through yellow to blue (thickest), with the scale in mm in the corner and "estimate" in the title. The samples are those of the analysis (rays through the material from random points of plane and cylinder faces, same seed and count), so the thinnest value matches the report's wall thickness; it is an estimate, not a measurement of every wall. A part with no sampled thickness (the analysis was run without it, or the part is too large to cast against) is skipped and the index says so.

## Choosing groups instead of a set: `--include`

`pack` and `export` also take `--include`, a comma list of what to add to the overview pictures (which are always drawn when
pictures are on). It replaces `--images`; `--image-max-side` still applies.

| Group | What it adds |
|---|---|
| `dimensions` | the three-view drawing of each part, and the Dimensions section of each part file |
| `holes` | the hole map |
| `features` | the feature highlights |
| `details` | zoomed panels of the small cut-outs |
| `inside` | bottom, back and left views of each part; the assembly with its lid lifted off |
| `sections` | a section view, the cut sheet, and the Cross-sections table of each part file |
| `thickness` | the wall-thickness map |
| `weak` | the weak-spot overlay |
| `assembly` | contacts, links, kinematic diagram and joint ranges (where the model has them) |

`--include none` means no pictures. A group that is not chosen is not rendered, so a smaller choice saves time and disk space.
The Dimensions section of the part files is written by default (and with `--include dimensions`), and left out when `--include`
names other groups only. Without `--include` nothing changes.
