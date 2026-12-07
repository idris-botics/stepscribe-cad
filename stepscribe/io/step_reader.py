# SPDX-License-Identifier: AGPL-3.0-only
# Copyright (C) 2026 idris sadiq
"""XCAF-based STEP reading: names, colors, assembly tree and units."""

from __future__ import annotations

import re
from collections.abc import Iterator
from dataclasses import dataclass, field
from pathlib import Path

import numpy as np
from OCP.IFSelect import IFSelect_RetDone
from OCP.OCP.collections import Sequence_TDF_Label
from OCP.Quantity import Quantity_Color
from OCP.STEPCAFControl import STEPCAFControl_Reader
from OCP.TCollection import TCollection_AsciiString, TCollection_ExtendedString
from OCP.TDataStd import TDataStd_Name
from OCP.TDF import TDF_Label, TDF_Tool
from OCP.TDocStd import TDocStd_Document
from OCP.TopLoc import TopLoc_Location
from OCP.TopoDS import TopoDS_Shape
from OCP.XCAFApp import XCAFApp_Application
from OCP.XCAFDoc import (
    XCAFDoc_ColorTool,
    XCAFDoc_ColorType,
    XCAFDoc_DocumentTool,
    XCAFDoc_ShapeTool,
)

from stepscribe.io.step_meta import (
    RawDatum,
    RawDimension,
    RawTolerance,
    StepMeta,
    layer_names,
    over_limit_warning,
    read_description,
    read_dimensions,
    read_material,
    read_tolerances,
)
from stepscribe.io.step_text import non_utf8_warning
from stepscribe.text_safety import clean_name


class StepReadError(Exception):
    """Raised when a STEP file cannot be read at all."""


@dataclass
class ProtoPart:
    """One unique prototype shape (analysed once, in its local frame)."""

    key: str
    name: str
    shape: TopoDS_Shape
    color_rgb: list[float] | None = None
    name_cleaned: bool = False  # the file's name was altered by cleaning (the text is dropped)
    source_file: str | None = None  # set when several files are combined
    product_name: str | None = None  # the file's own product name, when it is not a generic one
    meta: StepMeta | None = None  # what the file states about the part (None: nothing)


@dataclass
class InstanceRec:
    """One placement of a prototype in the assembly."""

    proto_key: str
    path: str
    matrix: np.ndarray  # 4x4 global transform (rigid)
    parent_path: str | None
    subassembly: str | None
    source_file: str | None = None  # set when several files are combined


@dataclass
class SourceRec:
    """One input file of a combined model."""

    name: str  # cleaned file name, unique within the run
    sha256: str
    size_bytes: int
    placement: str = "as in file"  # or "designer-supplied"
    offset_mm: list[float] | None = None
    rotation_deg: list[float] | None = None


@dataclass
class StepModel:
    """Result of reading one STEP file."""

    path: str
    original_unit: str
    root_name: str
    protos: dict[str, ProtoPart] = field(default_factory=dict)
    instances: list[InstanceRec] = field(default_factory=list)
    is_assembly: bool = False
    warnings: list[str] = field(default_factory=list)
    sources: list[SourceRec] = field(default_factory=list)  # empty for a single file
    dimensions: list[RawDimension] = field(default_factory=list)  # PMI of the whole file
    tolerances: list[RawTolerance] = field(default_factory=list)  # geometric tolerances, likewise
    datums: list[RawDatum] = field(default_factory=list)


_UNIT_PREFIX = {
    ".EXA.": "Em",
    ".PETA.": "Pm",
    ".TERA.": "Tm",
    ".GIGA.": "Gm",
    ".MEGA.": "Mm",
    ".KILO.": "km",
    ".HECTO.": "hm",
    ".DECA.": "dam",
    ".DECI.": "dm",
    ".CENTI.": "cm",
    ".MILLI.": "mm",
    ".MICRO.": "um",
    ".NANO.": "nm",
    ".PICO.": "pm",
    ".FEMTO.": "fm",
    ".ATTO.": "am",
    "$": "m",
}
_CONVERSION_NAME = {"inch": "in", "foot": "ft"}
_UNIT_CHUNK = 1 << 20  # the file is read in pieces of this many characters


def _entities(path: Path) -> Iterator[str]:
    """The ``;``-terminated entities of a STEP file, read in chunks (a partial one is carried over)."""
    carry = ""
    with path.open(encoding="latin-1", errors="ignore") as fh:
        while chunk := fh.read(_UNIT_CHUNK):
            parts = (carry + chunk).split(";")
            carry = parts.pop()
            yield from parts
    if carry.strip():
        yield carry


def _length_unit_of(entity: str) -> tuple[str, bool] | None:
    """``(unit, is a conversion unit)`` of an entity that defines a length unit, else None."""
    if "LENGTH_UNIT" not in entity.upper():
        return None
    m = re.search(r"CONVERSION_BASED_UNIT\s*\(\s*'([^']*)'", entity, re.I)
    if m:
        name = m.group(1).strip().lower()
        return _CONVERSION_NAME.get(name, name), True
    m = re.search(r"SI_UNIT\s*\(\s*([^,)]*?)\s*,\s*\.METRE\.", entity, re.I)
    if m:
        return _UNIT_PREFIX.get(m.group(1).strip().upper(), "mm"), False
    return None


def detect_original_unit(path: str | Path) -> str:
    """Original length unit from the length unit entity (OCCT converts to mm itself).

    Only an entity that defines a LENGTH_UNIT counts, so a plane-angle unit such as DEGREE is never read as the
    length unit. When the file's units context lists its units, the one it lists is used; otherwise a conversion
    based length unit (inch, foot) wins over the SI one that defines it, and else the first SI length unit.
    No match: "mm".
    """
    by_id: dict[int, tuple[str, bool]] = {}
    context: set[int] | None = None
    loose: list[tuple[str, bool]] = []
    for entity in _entities(Path(path)):
        head = re.match(r"\s*#(\d+)\s*=\s*(.*)", entity, re.S)
        eid, body = (int(head.group(1)), head.group(2)) if head else (None, entity)
        unit = _length_unit_of(body)
        if unit is not None:
            loose.append(unit)
            if eid is not None:
                by_id[eid] = unit
        if context is None:
            listing = re.search(r"GLOBAL_UNIT_ASSIGNED_CONTEXT\s*\(\s*\(([^)]*)\)", body, re.I)
            if listing:
                context = {int(n) for n in re.findall(r"#(\d+)", listing.group(1))}
        if context is not None:
            listed = [by_id[n] for n in sorted(context) if n in by_id]
            if listed:
                return listed[0][0]
    for name, is_conversion in loose:
        if is_conversion:
            return name
    return loose[0][0] if loose else "mm"


def _raw_label_name(label: TDF_Label) -> str | None:
    attr = TDataStd_Name()
    if label.FindAttribute(TDataStd_Name.GetID_s(), attr):
        text = str(attr.Get().ToExtString()).strip()
        return text or None
    return None


def _label_name(label: TDF_Label) -> str | None:
    """The label's name, cleaned (see ``text_safety``); None when it has none worth keeping."""
    return clean_name(_raw_label_name(label)) or None


def _label_key(label: TDF_Label) -> str:
    entry = TCollection_AsciiString()
    TDF_Tool.Entry_s(label, entry)
    return str(entry.ToCString())


def _label_color(color_tool: XCAFDoc_ColorTool, label: TDF_Label) -> list[float] | None:
    for kind in (XCAFDoc_ColorType.XCAFDoc_ColorSurf, XCAFDoc_ColorType.XCAFDoc_ColorGen):
        c = Quantity_Color()
        if color_tool.GetColor_s(label, kind, c):
            return [round(c.Red(), 4), round(c.Green(), 4), round(c.Blue(), 4)]
    return None


def _matrix(loc: TopLoc_Location) -> np.ndarray:
    t = loc.Transformation()
    m = np.eye(4)
    for r in range(3):
        for c in range(4):
            m[r, c] = t.Value(r + 1, c + 1)
    return m


def _seq(seq: Sequence_TDF_Label) -> list[TDF_Label]:
    return [seq.Value(i) for i in range(1, seq.Length() + 1)]


_GENERIC_NAMES = {"", "compound", "none", "solid", "shape", "part", "open cascade step translator"}


def _file_label(path: str | Path) -> str:
    """The file name without its extension, cleaned: it stands in for missing part names."""
    return clean_name(Path(path).stem) or "model"


OCCURRENCE_LABEL = re.compile(r"^NAUO\d+$", re.IGNORECASE)


def _instance_name(occurrence: str | None, product: str | None) -> str:
    """The name of an instance: its own label, unless that is only an occurrence id (NAUO4).

    STEP writers label assembly-tree occurrences NAUO<n>; the product name (LINK3) is the one a
    person recognises.  A meaningful instance label (BasePlate for an instance of Plate) is kept.
    """
    if occurrence and OCCURRENCE_LABEL.match(occurrence) and product and not _is_generic(product):
        return product
    return occurrence or product or "Part"


def _path_part(name: str) -> str:
    """A name as one level of an instance path: a ``/`` inside a name must not look like a level."""
    return name.replace("/", "-")


def _is_generic(name: str | None) -> bool:
    return (
        name is None
        or name.strip().lower().startswith("open cascade")
        or name.strip().lower() in _GENERIC_NAMES
    )


class _Walker:
    def __init__(
        self, shape_tool: XCAFDoc_ShapeTool, color_tool: XCAFDoc_ColorTool, model: StepModel
    ):
        self.st = shape_tool
        self.ct = color_tool
        self.model = model
        self.counter = 0
        self.layers: dict[str, list[str]] = {}
        self.used: dict[str, int] = {}  # how often each base path was taken: X, X:2, X:3
        self.emitted: set[str] = set()  # every path given out, so no two instances share one

    def proto(self, label: TDF_Label) -> ProtoPart:
        key = _label_key(label)
        if key not in self.model.protos:
            self.counter += 1
            raw_text = _raw_label_name(label)
            raw = clean_name(raw_text) or None
            stem = _file_label(self.model.path)
            name = (
                stem
                if self.counter == 1 and _is_generic(raw)
                else (f"{stem}_{self.counter}" if _is_generic(raw) else str(raw))
            )
            shape = XCAFDoc_ShapeTool.GetShape_s(label)
            meta = StepMeta(
                read_description(label),
                read_material(label),
                sorted(
                    {
                        n
                        for entry, names in self.layers.items()
                        if entry == key or entry.startswith(key + ":")
                        for n in names
                    }
                ),
            )
            self.model.protos[key] = ProtoPart(
                key,
                name,
                shape,
                _label_color(self.ct, label),
                bool(raw_text) and raw_text != clean_name(raw_text),
                product_name=None if _is_generic(raw) else raw,
                meta=None if meta.empty else meta,
            )
        return self.model.protos[key]

    def walk(
        self, label: TDF_Label, loc: TopLoc_Location, path: str, parent: str | None, sub: str | None
    ) -> None:
        st = XCAFDoc_ShapeTool
        if st.IsAssembly_s(label):
            self.model.is_assembly = True
            name = _path_part(_label_name(label) or "Assembly")
            here = f"{path}/{name}" if path else name
            comps = Sequence_TDF_Label()
            st.GetComponents_s(label, comps)
            for comp in _seq(comps):
                self.walk(comp, loc, here, here, sub)
        elif st.IsReference_s(label):
            ref = TDF_Label()
            st.GetReferredShape_s(label, ref)
            new_loc = loc.Multiplied(st.GetLocation_s(label))
            ref_name = _path_part(_instance_name(_label_name(label), _label_name(ref)))
            if st.IsAssembly_s(ref):
                self.model.is_assembly = True
                here = f"{path}/{ref_name}" if path else ref_name
                comps = Sequence_TDF_Label()
                st.GetComponents_s(ref, comps)
                sub_name = sub or ref_name
                for comp in _seq(comps):
                    self.walk(comp, new_loc, here, here, sub_name)
            else:
                proto = self.proto(ref)
                inst_path = f"{path}/{ref_name}" if path else ref_name
                self._add(proto, new_loc, inst_path, parent, sub)
        else:
            proto = self.proto(label)
            leaf = _path_part(proto.name)
            inst_path = f"{path}/{leaf}" if path else leaf
            self._add(proto, loc, inst_path, parent, sub)

    def _add(
        self, proto: ProtoPart, loc: TopLoc_Location, path: str, parent: str | None, sub: str | None
    ) -> None:
        n = self.used.get(path, 0) + 1
        full = path if n == 1 else f"{path}:{n}"
        while full in self.emitted:  # a name that already ends in ":2" can take the number first
            n += 1
            full = f"{path}:{n}"
        self.used[path] = n
        self.emitted.add(full)
        self.model.instances.append(InstanceRec(proto.key, full, _matrix(loc), parent, sub))


def read_step(path: str | Path) -> StepModel:
    """Read a STEP file into prototypes + instances. Lengths are converted to mm by OCCT."""
    p = Path(path)
    if not p.is_file():
        raise StepReadError(f"file not found: {p}")
    if p.stat().st_size == 0:
        raise StepReadError("the file is empty")  # the command line puts the file name in front
    app = XCAFApp_Application.GetApplication_s()
    doc = TDocStd_Document(TCollection_ExtendedString("MDTV-CAF"))
    app.InitDocument(doc)
    reader = STEPCAFControl_Reader()
    reader.SetColorMode(True)
    reader.SetNameMode(True)
    reader.SetLayerMode(True)
    reader.SetMatMode(True)  # the material a part is assigned
    reader.SetProductMetaMode(True)  # the product description
    reader.SetGDTMode(True)  # dimensions and tolerances (PMI)
    if reader.ReadFile(str(p)) != IFSelect_RetDone:
        raise StepReadError(f"cannot parse STEP file: {p.name}")
    if not reader.Transfer(doc):
        raise StepReadError(f"no geometry could be transferred from {p.name}")

    shape_tool = XCAFDoc_DocumentTool.ShapeTool_s(doc.Main())
    color_tool = XCAFDoc_DocumentTool.ColorTool_s(doc.Main())
    model = StepModel(str(p), detect_original_unit(p), _file_label(p))
    free = Sequence_TDF_Label()
    shape_tool.GetFreeShapes(free)
    walker = _Walker(shape_tool, color_tool, model)
    walker.layers = layer_names(doc.Main())
    labels = _seq(free)
    for label in labels:
        walker.walk(label, TopLoc_Location(), "", None, None)
    if len(labels) == 1:
        raw = _label_name(labels[0])
        model.root_name = _file_label(p) if _is_generic(raw) else str(raw)
    if not model.instances:
        raise StepReadError(f"no shapes found in {p.name}")
    _drop_empty_prototypes(model, p.name)
    model.dimensions, unreadable = read_dimensions(doc.Main())
    if unreadable:
        model.warnings.append(f"{unreadable} dimension(s) in the file could not be read")
    model.tolerances, model.datums, unreadable = read_tolerances(doc.Main())
    if unreadable:
        model.warnings.append(
            f"{unreadable} geometric tolerance(s) or datum(s) in the file could not be read"
        )
    beyond = over_limit_warning(doc.Main())
    if beyond:
        model.warnings.append(beyond)
    text_warning = non_utf8_warning(p)
    if text_warning:
        model.warnings.append(text_warning)
    return model


def _drop_empty_prototypes(model: StepModel, filename: str) -> None:
    """Remove prototypes without any face (assemblies that reference other STEP files)."""
    from OCP.TopAbs import TopAbs_FACE

    from stepscribe.geometry.occ_utils import unique_subshapes

    empty = [
        k for k, proto in model.protos.items() if not unique_subshapes(proto.shape, TopAbs_FACE)
    ]
    if not empty:
        return
    if len(empty) == len(model.protos):
        raise StepReadError(
            f"{filename} has assembly structure but no geometry: its parts are external references "
            "to other STEP files. Put those files next to it, or export a single self-contained STEP."
        )
    names = ", ".join(sorted(model.protos[k].name for k in empty))
    model.warnings.append(f"{len(empty)} part(s) without geometry were skipped: {names}")
    for k in empty:
        del model.protos[k]
    model.instances = [i for i in model.instances if i.proto_key in model.protos]
