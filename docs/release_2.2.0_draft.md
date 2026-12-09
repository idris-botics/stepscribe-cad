# 2.2.0: release text

The short form of this release, and the note for people who compare their output with 2.1.0. Written for the release
pull request: the versions are set to 2.2.0 there, and nothing is tagged or published until the owner says so.
`CHANGELOG.md` holds every change in full; its date is left for the owner to confirm.

## Draft changelog summary
**2.2.0** reads more of a design and says more plainly what it does not know.
- **More of the model:** the back, underside and inside of a design are drawn; the inside of a housing is measured; how a
  cover goes onto a base is reported, with an assembly order; a mating table lists which features meet; cut-outs say what
  they are and which way they face; every part file lists its dimensions.
- **Your own input:** typed answers are accepted for every question; you can state that parts are joined, what a feature
  is for, and name components that are not in the file; output can be chosen by group.
- **Comparing and checking:** `stepscribe diff OLD NEW`, `stepscribe verify`, and a "Checks run on this result" block in
  the pack's read-me.
- **Data:** report schema 0.8.0 (additive), a stable `uid` on parts and instances, `data/bom.csv` for assemblies.
- **Fixes:** closed loops give a one-tree URDF; overlapping solids are reported as overlapping; blind holes are never
  clearance holes; an interrupted export keeps the previous one; the MCP stream no longer carries OpenCASCADE's messages;
  on macOS, drawing images no longer keeps their memory, which ended in a process that froze; the MCP server no
  longer dies there when a tool draws; parts with hundreds of holes in one face get fewer part workers.

## What changed in your output (coming from 2.1.0)
Measured by exporting the 76 generated test models and one real assembly with 2.1.0 and with the 2.2 branch.

### Added, nothing removed or renamed
| What | Where |
|---|---|
| Report schema 0.7.0 became 0.8.0 | `report.json`; see [schema_0_8_0.md](schema_0_8_0.md). A 0.7.0 report still loads |
| `uid` on every part and instance (`P-3f9a1c2b`, `P-3f9a1c2b#2`), beside `PRT` and `INS` | see [uid.md](uid.md), which says when a `uid` can change |
| `web_to_next_hole_mm` on holes; contact kind `overlap`; `role`, `facing`, `opens_toward` on cut-outs; `inside` on housings; `assembly.mates`, `assembly.joins` | `report.json` |
| `data/bom.csv` | exports and packs of assemblies |
| Geometric tolerances and datums the file states, on their faces (repeated, not checked) | part files and `report.json`, only for such files |
| "Checks run on this result" | end of `00_READ_ME_FIRST.md`. These are internal consistency checks: a pass means no contradiction was found, not that a value is right |
| Sections: Dimensions, Mating features, Inside, Assembly order, centre of volume (when the mass is not known) | pack Markdown |
| Commands `diff`, `verify`; options `--include`, `--no-cache` | command line |

### Convex collision pieces, only when asked

`--meshes --collision decompose` (optional extra `stepscribe-cad[collision]`) writes several collision STL files and
`<collision>` elements per link. Without the option `robot.urdf` and `meshes/` are as before.

### Images where there were none
Where VTK cannot draw (no usable OpenGL), packs now have images, drawn by the built-in software renderer; the read-me
says so. `STEPSCRIBE_RENDERER=vtk` gives the old behaviour.

### Order and sign in the symmetry data
Mirror-plane normals and symmetry axis directions in `report.json` are now written with their largest component positive,
and listed by direction, so that platforms agree. Some change sign or place against 2.1.0; the planes and axes are the
same ones.

### Wording that changed
- Symmetry says what was tested: "at least 5 mirror plane(s)", "axisymmetric about Z", "at least 12-fold".
- The pack's read-me no longer says "deterministic" without a condition: the same file gives the same output on the same
  platform and dependency versions; the last digits of some numbers, and a symmetry statement for a part close to the
  search tolerance, can differ on another platform ([determinism.md](determinism.md)).
- A thin-wall message names its basis in words ("Design guidance, not a standard: FDM at least twice the nozzle diameter
  ...") where it used to print a web address. The numbers are the same.
- Cut-out descriptions say the kind and direction ("Edge groove: ..., faces +Y, opens toward -Z").
- With more than three "rests on, no fasteners" questions, a run asks three, each naming the other parts on its support;
  an answer in your own words covers them.

### Answers that are different because the old ones were wrong or guessed
| What | Before | Now |
|---|---|---|
| Names made from the file name (`bracket_body1`) | read as hints (a "bearing", "steel") | not read. A file you name after its material no longer gives a material: state it with `--material` or in `design_context.yaml` |
| A centre bore of a round part, and a hole in a round boss | "near the edge" weak spot | none |
| A bought part (nut, screw, bearing) | also guessed as laser cut or printed | "bought, not made" |
| A blind hole with a screw clearance diameter | matched as a clearance hole | not; the fastener joint is less sure |
| A group of parts with no modelled joint that touches another part | "high" weak spot | "info" |
| A part too small to matter (under 1 % of the volume) | asked for its role | not asked |
| A thin wall between two holes; a bore open to the edge | not said | a weak spot or a warning |

## A defect of 2.1.0 on macOS, fixed here
In the published 2.1.0 on macOS, `render_view` and `get_questions` end the MCP server (`section` works): macOS draws
only on a program's main thread and the MCP library runs tools on worker threads. Confirmed over a real MCP connection
on a GitHub macOS runner. 2.2 keeps the main thread free for drawing there. Users of 2.1.0 on a Mac are affected until
2.2.0 or a 2.1.1 is out; whether to make a 2.1.1 is the owner's decision.

## Before the release (see also release_checklist.md)
- macOS test jobs green on the final head, for every Python version.
- `check_release.py` and `check_release.py --dist` on a fresh build.
- The action pins bumped in their own pull request.

## Release candidate: open points before `v2.2.0rc1`
1. A tag `v2.2.0rc1` runs `release.yml`, which publishes to PyPI and creates a GitHub release. The GitHub release is
   marked as a pre-release from the tag (`rc`, `a`, `b`, `dev`), so a candidate is not shown as the latest release. This
   is a workflow change: it needs the owner's review before it reaches main.
2. `check_release.py` wants the same version string in the package, `plugin.json` and the marketplace entry. Decide
   whether the plugin manifests may carry `2.2.0rc1`, which is not the semantic-versioning form.
3. PyPI never allows a version to be uploaded twice: a wrong candidate means `rc2`.
