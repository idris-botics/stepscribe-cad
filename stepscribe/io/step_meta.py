# SPDX-License-Identifier: AGPL-3.0-only
# Copyright (C) 2026 idris sadiq
"""What a STEP file itself states, read through OpenCASCADE's document layer (XCAF).

Product description, the material assigned to a part (name, description, density), presentation
layers and dimensions (PMI). Everything here is raw text or numbers from the file: names go through
``clean_name`` when they are stored (step_apply.py) and are labels, never instructions.
"""

from __future__ import annotations

from dataclasses import dataclass, field

from OCP.OCP.collections import Sequence_TDF_Label
from OCP.TCollection import TCollection_ExtendedString
from OCP.TDataStd import TDataStd_Name, TDataStd_NamedData, TDataStd_TreeNode
from OCP.TDF import TDF_Label
from OCP.TopoDS import TopoDS_Shape
from OCP.XCAFDoc import (
    XCAFDoc,
    XCAFDoc_Datum,
    XCAFDoc_Dimension,
    XCAFDoc_DimTolTool,
    XCAFDoc_DocumentTool,
    XCAFDoc_GeomTolerance,
    XCAFDoc_LayerTool,
    XCAFDoc_Material,
    XCAFDoc_ShapeTool,
)

MAX_DIMENSIONS = 200  # per file: a model with more is not read further
MAX_TOLERANCES = 200  # geometric tolerances per file, likewise
MAX_DATUM_LABELS = 1000  # a datum has one label for each tolerance that uses it


@dataclass
class RawMaterial:
    name: str
    description: str | None
    density: float | None  # the number in the file; its unit is not trusted (see step_apply)


@dataclass
class RawDimension:
    kind: str  # DimType member name without the prefix, e.g. "Location_LinearDistance"
    value: float
    lower: float | None  # the lower tolerance (positive number), as stored
    upper: float | None
    faces: list[TopoDS_Shape] = field(default_factory=list)
    owner_key: str | None = None  # entry of the shape label that owns the referenced faces


@dataclass
class RawTolerance:
    """A geometric tolerance as the file states it. Values are in mm: OpenCASCADE converts them."""

    kind: str  # GeomToleranceType member name without the prefix, e.g. "Flatness"
    value: float
    zone: str  # "None", "Diameter" or "SphericalDiameter"
    material: str  # "None", "M" (maximum) or "L" (least)
    max_value: float | None = None
    modifiers: list[str] = field(default_factory=list)  # modifier member names, as stated
    datums: list[str] = field(default_factory=list)  # names, primary first
    datum_modifiers: bool = False  # a referenced datum carries modifiers, which are not read
    faces: list[TopoDS_Shape] = field(default_factory=list)
    owner_key: str | None = None
    reported: bool = False  # set when it was tied to a part of the report


@dataclass
class RawDatum:
    name: str
    faces: list[TopoDS_Shape] = field(default_factory=list)
    owner_key: str | None = None
    reported: bool = False


@dataclass
class StepMeta:
    description: str | None = None
    material: RawMaterial | None = None
    layers: list[str] = field(default_factory=list)

    @property
    def empty(self) -> bool:
        return self.description is None and self.material is None and not self.layers


def _text(h: object) -> str | None:
    try:
        s = str(h.ToCString()).strip()  # type: ignore[attr-defined]
    except Exception:  # noqa: BLE001 - an attribute that cannot be read is simply absent
        return None
    return s or None


def read_material(label: TDF_Label) -> RawMaterial | None:
    """The material assigned to the shape on *label*, if the file assigns one."""
    guid = XCAFDoc.MaterialRefGUID_s()
    if not label.IsAttribute(guid):  # FindAttribute on an absent attribute can crash the process
        return None
    node = TDataStd_TreeNode()
    if not label.FindAttribute(guid, node) or not node.HasFather():
        return None
    mat_label = node.Father().Label()
    if not mat_label.IsAttribute(XCAFDoc_Material.GetID_s()):
        return None
    attr = XCAFDoc_Material()
    if not mat_label.FindAttribute(XCAFDoc_Material.GetID_s(), attr):
        return None
    name = _text(attr.GetName())
    if not name:
        return None
    density = float(attr.GetDensity())
    return RawMaterial(name, _text(attr.GetDescription()), density if density > 0 else None)


def read_description(label: TDF_Label) -> str | None:
    """The product description of the shape on *label* (STEP ``PRODUCT`` description)."""
    if not label.IsAttribute(TDataStd_NamedData.GetID_s()):
        return None
    data = TDataStd_NamedData()
    if not label.FindAttribute(TDataStd_NamedData.GetID_s(), data):
        return None
    key = TCollection_ExtendedString("Description")
    if not data.HasString(key):
        return None
    return str(data.GetString(key).ToExtString()).strip() or None


def layer_names(doc_main: TDF_Label) -> dict[str, list[str]]:
    """Layer names by the entry of each shape label that sits on the layer."""
    tool = XCAFDoc_DocumentTool.LayerTool_s(doc_main)
    layers = Sequence_TDF_Label()
    tool.GetLayerLabels(layers)
    out: dict[str, list[str]] = {}
    for i in range(1, layers.Length() + 1):
        layer = layers.Value(i)
        if not layer.IsAttribute(TDataStd_Name.GetID_s()):
            continue
        name_attr = TDataStd_Name()
        if not layer.FindAttribute(TDataStd_Name.GetID_s(), name_attr):
            continue
        name = str(name_attr.Get().ToExtString()).strip()
        shapes = Sequence_TDF_Label()
        XCAFDoc_LayerTool.GetShapesOfLayer_s(layer, shapes)
        for j in range(1, shapes.Length() + 1):
            out.setdefault(_entry(shapes.Value(j)), []).append(name)
    return out


def _entry(label: TDF_Label) -> str:
    from OCP.TCollection import TCollection_AsciiString
    from OCP.TDF import TDF_Tool

    entry = TCollection_AsciiString()
    TDF_Tool.Entry_s(label, entry)
    return str(entry.ToCString())


def over_limit_warning(doc_main: TDF_Label) -> str | None:
    """One sentence naming what lies beyond the reading limits, or None."""
    tool = XCAFDoc_DocumentTool.DimTolTool_s(doc_main)
    dimensions, tolerances = Sequence_TDF_Label(), Sequence_TDF_Label()
    tool.GetDimensionLabels(dimensions)
    tool.GetGeomToleranceLabels(tolerances)
    found = [
        f"{n - limit} {what} beyond the first {limit}"
        for what, n, limit in (
            ("dimension(s)", dimensions.Length(), MAX_DIMENSIONS),
            ("geometric tolerance(s)", tolerances.Length(), MAX_TOLERANCES),
        )
        if n > limit
    ]
    if not found:
        return None
    return f"the file states {' and '.join(found)} that were not read: nothing in this report checks or repeats them"


def _referenced_faces(label: TDF_Label) -> tuple[list[TopoDS_Shape], str | None]:
    """The shapes a PMI label refers to, and the entry of the shape label that owns the first one."""
    first, second = Sequence_TDF_Label(), Sequence_TDF_Label()
    XCAFDoc_DimTolTool.GetRefShapeLabel_s(label, first, second)
    faces: list[TopoDS_Shape] = []
    owner: str | None = None
    for seq in (first, second):
        for j in range(1, seq.Length() + 1):
            ref = seq.Value(j)
            faces.append(XCAFDoc_ShapeTool.GetShape_s(ref))
            owner = owner or (_entry(ref.Father()) if not ref.Father().IsNull() else None)
    return faces, owner


def _member(value: object, prefix: str) -> str:
    """The name of an OpenCASCADE enum value without its long prefix."""
    return str(value).split(f"{prefix}_")[-1]


def _datum(label: TDF_Label, number: int) -> tuple[str, int, bool]:
    """(name, position in its datum system, whether it carries modifiers) of a datum label."""
    obj = XCAFDoc_Datum.Set_s(label).GetObject()
    name = _text(obj.GetName()) if obj.GetName() is not None else None
    return name or f"#{number}", int(obj.GetPosition()), obj.GetModifiers().Length() > 0


def read_tolerances(doc_main: TDF_Label) -> tuple[list[RawTolerance], list[RawDatum], int]:
    """The geometric tolerances and datums of the file, and how many of them could not be read."""
    tool = XCAFDoc_DocumentTool.DimTolTool_s(doc_main)
    labels, datum_labels = Sequence_TDF_Label(), Sequence_TDF_Label()
    tool.GetGeomToleranceLabels(labels)
    tool.GetDatumLabels(datum_labels)
    unreadable = 0
    tolerances: list[RawTolerance] = []
    for i in range(1, min(labels.Length(), MAX_TOLERANCES) + 1):
        label = labels.Value(i)
        try:
            obj = XCAFDoc_GeomTolerance.Set_s(label).GetObject()
            refs = Sequence_TDF_Label()
            XCAFDoc_DimTolTool.GetDatumWithObjectOfTolerLabels_s(label, refs)
            used = [_datum(refs.Value(k), k) for k in range(1, refs.Length() + 1)]
            mods = obj.GetModifiers()
            maximum = float(obj.GetMaxValueModifier())
            modifiers = [
                _member(mods.Value(k), "GeomToleranceModif") for k in range(1, mods.Length() + 1)
            ]
            zone_modifier = _member(obj.GetZoneModifier(), "GeomToleranceZoneModif")
            if zone_modifier != "None":
                modifiers.append(f"{zone_modifier}_zone")
            faces, owner = _referenced_faces(label)
            tolerances.append(
                RawTolerance(
                    kind=_member(obj.GetType(), "GeomToleranceType"),
                    value=float(obj.GetValue()),
                    zone=_member(obj.GetTypeOfValue(), "GeomToleranceTypeValue"),
                    material=_member(
                        obj.GetMaterialRequirementModifier(), "GeomToleranceMatReqModif"
                    ),
                    max_value=maximum if maximum > 0 else None,
                    modifiers=modifiers,
                    datums=list(
                        dict.fromkeys(n for n, _p, _m in sorted(used, key=lambda u: (u[1], u[0])))
                    ),
                    datum_modifiers=any(m for _n, _p, m in used),
                    faces=faces,
                    owner_key=owner,
                )
            )
        except Exception:  # noqa: BLE001 - a tolerance that cannot be read is skipped, and counted
            unreadable += 1
    datums: dict[tuple[str, str | None], RawDatum] = {}
    for i in range(1, min(datum_labels.Length(), MAX_DATUM_LABELS) + 1):
        label = datum_labels.Value(i)
        try:
            name = _datum(label, i)[0]
            faces, owner = _referenced_faces(label)
        except Exception:  # noqa: BLE001 - likewise
            unreadable += 1
            continue
        datums.setdefault((name, owner), RawDatum(name, [], owner)).faces.extend(faces)
    return tolerances, list(datums.values()), unreadable


def read_dimensions(doc_main: TDF_Label) -> tuple[list[RawDimension], int]:
    """Every dimension of the file with the faces it refers to (PMI), and how many could not be read."""
    tool = XCAFDoc_DocumentTool.DimTolTool_s(doc_main)
    labels = Sequence_TDF_Label()
    tool.GetDimensionLabels(labels)
    out: list[RawDimension] = []
    unreadable = 0
    for i in range(1, min(labels.Length(), MAX_DIMENSIONS) + 1):
        label = labels.Value(i)
        try:
            obj = XCAFDoc_Dimension.Set_s(label).GetObject()
        except Exception:  # noqa: BLE001 - a dimension that cannot be read is skipped, and counted
            unreadable += 1
            continue
        faces, owner = _referenced_faces(label)
        kind = str(obj.GetType()).rsplit("DimensionType_", 1)[-1]
        out.append(
            RawDimension(
                kind,
                float(obj.GetValue()),
                float(obj.GetLowerTolValue()),
                float(obj.GetUpperTolValue()),
                faces,
                owner,
            )
        )
    return out, unreadable
