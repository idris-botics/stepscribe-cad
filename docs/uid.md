# Stable IDs: `uid`

`PRT007` is a position in a sorted list: add a part and the ones after it get new numbers. So `report.json` also gives every
part a `uid` and every instance an instance `uid`. They are added next to the old IDs; nothing that cites `PRT` or `I` numbers
changes.

- **Part:** `P-` and 8 hex digits, a sha256 of the part's signature and its name (`P-3f9a1c2b`). The signature is the one in
  `stepscribe/compare/signature.py`: volume, area, the three sides, the centre of mass offset and every hole's diameter, depth,
  position and direction, all rounded.
- **Instance:** the part's uid, `#`, and a number counted from 1 among the instances of that part, ordered by the parent path and
  then the position to 0.01 mm (`P-3f9a1c2b#2`). Two instances of one part have the same part uid and different numbers.

## The same on every run

The same file gives the same uids in every run, on every machine and every Python, and whatever order the file lists its parts
and instances in. Adding another part to the design leaves the uids of the other parts alone. Moving the whole model in space
leaves them alone too. `tests/test_uid.py` checks each of these (one of them in a second process).

## When a uid can change

- **A part's uid changes when its signature changes:** the volume or area moves in the sixth digit, a side or a hole's diameter,
  depth or position moves by a rounding step (0.001 mm for the sides, 0.01 mm for the rest), a hole is added or removed. A part
  turned as a whole in its own frame is a different signature (the offsets change), and so is its mirror image.
- **A part's uid changes when its name changes.**
- **An instance's number changes** when another instance of the same part is added, removed or moved past it (to the other
  side of it in the order above). The part's own uid does not change then.
- Features that are not holes (pockets, ribs, bosses) are seen only through the volume and area: a change that does not move
  either keeps the uid.
- Two parts with the same name and the same signature are one part and share a uid; that is intended.

A report written before this field existed has no `uid`; it loads, and it is written back without one.
