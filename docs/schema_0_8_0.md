# Report schema 0.8.0: the one bump after 0.7.0

Status: released in 0.8.0

The report schema is bumped once, to 0.8.0, after the work that came after the 2.1.0 release. No change in between touched
`SCHEMA_VERSION`. Every change below is additive: an optional field that is left out of the report when it has no value,
or a new value of an existing label. A report written under 0.7.0 stays valid and loads as it is.

`tests/test_schema_0_8_0.py` checks that each line below is in the schema, that none is required, and that the version and
the status line above agree.

## Added since 0.7.0

- `Part.uid` and `Instance.uid`: a stable name for a part (`P-3f9a1c2b`) and for an instance of it (`P-3f9a1c2b#2`). See
  [uid.md](uid.md) for what each is made of and when it can change.
- `Hole.web_to_next_hole_mm`: the thinnest wall to another bore of the same part (axis distance minus both radii, 0 when the
  bores run into each other); absent for a part with one hole.
- `Contact.kind`: the value `overlap` (two solids that run into each other). The volume is measured with `--check-interference`.
- `Cutout.role`, `Cutout.facing` and `Cutout.opens_toward`: what a cut-out is (groove, notch, pocket, slot, step, opening) and
  which way it faces.
- `AssemblyInfo.mates`: which feature of one part meets a feature of another, and the gap (a `Mate`).
- `AssemblyInfo.joins`: how a cover goes onto a base (a `PartJoin`: direction, reach, gaps, fit word).
- `StepData.tolerances` and `StepData.datums`: the geometric tolerances (`PmiTolerance`) and datums (`PmiDatum`) the
  STEP file states for a part, tied to face IDs. Left out for a part without them.
- `Part.inside`: the inside of a housing (open side, inner size, depth, free volume, floor, walls; `InsideFacts`).
- In `understanding.symmetry.rotational` entries (an open dictionary): `continuous` when every fold passed, `at_least` when the
  search for a fold ran out; the numbers are unchanged.

## Not in the schema

The text of the pack changes too (the symmetry wording, a centre of volume when the mass is unknown, `data/bom.csv`). Those are
documented in the CHANGELOG, not here.
