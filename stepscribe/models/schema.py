# SPDX-License-Identifier: AGPL-3.0-only
# Copyright (C) 2026 idris sadiq
"""Pydantic output contract. Field names are final."""

from __future__ import annotations

import re
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_serializer

SCHEMA_VERSION = "0.8.0"

AxisLabel = Literal["+X", "-X", "+Y", "-Y", "+Z", "-Z"]


class _M(BaseModel):
    model_config = ConfigDict(extra="forbid")


# ---------- primitives ----------
class Vec3(_M):
    x: float
    y: float
    z: float


class Axis(_M):
    origin: Vec3
    direction: Vec3


class BBox(_M):
    min: Vec3
    max: Vec3
    size: Vec3


class OrientedBBox(_M):
    center: Vec3
    axes: list[Vec3]
    half_sizes: Vec3
    size_sorted: list[float]


class Inference(_M):
    """Mixin for every inferred thing (facts vs. inferences, rule 7)."""

    confidence: float
    evidence: str


# ---------- per-part facts ----------
class DesignerMass(_M):
    """A mass the designer gave for a part (``parts: <name>: mass_g``) and what was done with it."""

    given_g: float
    used: bool  # True: it replaced the estimate; False: the part is refused and the estimate stands
    estimated_g: float | None = (
        None  # the estimate it replaced (used only; None when there was none)
    )
    note: str  # the label when used, or why it was not used
    ratio_note: str | None = (
        None  # a neutral note when the given mass is far from the solid estimate
    )

    @model_serializer(mode="wrap")
    def _omit_absent_ratio_note(self, handler: Any) -> dict[str, Any]:
        """``ratio_note`` appears only when there is one."""
        data: dict[str, Any] = handler(self)
        if data.get("ratio_note") is None:
            data.pop("ratio_note", None)
        return data


class DensityRange(_M):
    """Typical density range of the material family, where the density is an assumption (see density_range.py)."""

    min_g_cm3: float
    max_g_cm3: float
    reason: str


class MassProperties(_M):
    volume_mm3: float
    surface_area_mm2: float
    centroid: Vec3
    density_g_cm3: float | None = None
    mass_g: float | None = None
    material_assumed: str | None = None
    material_source: Literal["user", "step_file", "name_guess", "none", "designer_mass"] = "none"
    inertia_tensor_g_mm2: list[list[float]] | None = None
    designer_mass: DesignerMass | None = None  # absent unless the designer gave a mass for the part
    density_range: DensityRange | None = (
        None  # absent unless the density is a guess or family-level
    )

    @model_serializer(mode="wrap")
    def _omit_absent_extras(self, handler: Any) -> dict[str, Any]:
        """report.json carries ``designer_mass`` and ``density_range`` only where they apply."""
        data: dict[str, Any] = handler(self)
        for key in ("designer_mass", "density_range"):
            if data.get(key) is None:
                data.pop(key, None)
        return data


class TopologySummary(_M):
    solids: int
    shells: int
    faces: int
    edges: int
    vertices: int
    face_types: dict[str, int]


class StandardMatch(Inference):
    standard: str
    designation: str
    fit: Literal["clearance_close", "clearance_normal", "clearance_loose", "tap_drill", "nominal"]
    nominal_diameter_mm: float
    deviation_mm: float


class HoleSegment(_M):
    kind: Literal["cylinder", "cone"]
    diameter_mm: float
    diameter_small_mm: float | None = None
    cone_angle_deg: float | None = None
    start_depth_mm: float
    end_depth_mm: float
    face_ids: list[str]


class CounterboreFlat(_M):
    """A flat cut into the wall of a round counterbore (a D-shaped bore), measured on the flat's own face."""

    face_ids: list[str]
    normal: Vec3  # unit vector from the bore axis towards the flat
    distance_from_axis_mm: float
    across_flats_mm: (
        float  # flat to the opposite round wall: distance from the axis + the bore radius
    )
    chord_length_mm: float  # length of the flat across the bore
    depth_mm: float  # length of the flat along the bore axis
    hole_wall_to_flat_mm: float  # wall of the hole in the counterbore floor to the flat
    hole_wall_to_round_wall_mm: float  # the same hole's wall to the round counterbore wall opposite


class ModelledThread(_M):
    """A thread that is modelled in the CAD (coaxial bores that alternate between a minor and a major
    diameter), found on a hole. Its flanks are not edges: they are left out of the edge distance."""

    nominal: str | None = None  # "M2.5", from the major diameter
    minor_mm: float
    major_mm: float
    n_faces: int  # coaxial cylinder faces that alternate
    free_form_faces: int = 0  # flank faces between them (B-spline)
    face_ids: list[str] = Field(default_factory=list)
    evidence: str


class Hole(_M):
    id: str
    axis: Axis
    diameter_mm: float
    depth_mm: float | None
    is_through: bool
    entry_type: Literal["plain", "counterbore", "countersink", "counterbore_and_countersink"]
    counterbore_diameter_mm: float | None = None
    counterbore_depth_mm: float | None = None
    countersink_diameter_mm: float | None = None
    countersink_angle_deg: float | None = None
    bottom_type: Literal["through", "flat", "drill_point", "other"]
    segments: list[HoleSegment]
    standard_matches: list[StandardMatch] = Field(default_factory=list)
    likely_threaded: bool = False
    entry_face_id: str | None = None
    edge_distance_mm: float | None = None
    warnings: list[str] = Field(default_factory=list)
    counterbore_flat: CounterboreFlat | None = None
    thread: ModelledThread | None = None  # absent unless the CAD models the thread
    # the thinnest wall to another bore of the same part (axis distance minus both radii, 0 when the bores run
    # into each other); absent for a part with a single hole
    web_to_next_hole_mm: float | None = None

    @model_serializer(mode="wrap")
    def _omit_absent_optional(self, handler: Any) -> dict[str, Any]:
        """report.json carries ``counterbore_flat``, ``thread`` and ``web_to_next_hole_mm`` only where they apply."""
        data: dict[str, Any] = handler(self)
        for key in ("counterbore_flat", "thread", "web_to_next_hole_mm"):
            if data.get(key) is None:
                data.pop(key, None)
        return data


class HolePattern(_M):
    id: str
    kind: Literal["linear", "rectangular_grid", "circular", "irregular_group"]
    hole_ids: list[str]
    count: int
    diameter_mm: float
    normal: Vec3
    pitch_mm: float | None = None
    grid_rows: int | None = None
    grid_cols: int | None = None
    row_pitch_mm: float | None = None
    col_pitch_mm: float | None = None
    center: Vec3 | None = None
    pitch_circle_diameter_mm: float | None = None
    angular_pitch_deg: float | None = None
    description: str


class Fillet(_M):
    id: str
    radius_mm: float
    convex: bool
    face_ids: list[str]
    approx_length_mm: float


class Chamfer(_M):
    id: str
    distance_mm: float
    angle_deg: float
    face_ids: list[str]
    approx_length_mm: float


class Boss(_M):
    id: str
    axis: Axis
    diameter_mm: float
    height_mm: float
    face_ids: list[str]
    has_hole_id: str | None = None


class Slot(_M):
    id: str
    width_mm: float
    length_mm: float
    depth_mm: float | None
    is_through: bool
    axis_dir: Vec3
    center: Vec3
    face_ids: list[str]
    cutout_id: str | None = None  # the canonical cut-out record for the same opening


class Pocket(_M):
    id: str
    depth_mm: float
    outline_size: tuple[float, float]
    floor_face_id: str
    corner_radius_mm: float | None = None
    cutout_id: str | None = None  # the canonical cut-out record for the same opening


class CutoutLevel(_M):
    """One level of a cut-out, outline measured on a plane parallel to the entry face."""

    shape: Literal["circle", "rectangle", "rounded_rectangle", "obround", "polygon", "freeform"]
    width_mm: float
    length_mm: float
    rotation_deg: float  # of the length axis against the part's u axis, in (-90, 90]
    corner_radius_mm: float | None = None
    sides: int | None = None
    center: Vec3  # part frame, on the level's entry plane
    center_uv: tuple[float, float]  # ordinates from the host outline corner (same as holes)
    u_range: tuple[float, float]  # min / max u ordinate of the outline
    v_range: tuple[float, float]
    vertices_uv: list[tuple[float, float]] = Field(default_factory=list)  # corners, max 12
    depth_mm: float | None  # None = through (last level only)
    area_mm2: float
    perimeter_mm: float
    draft_deg: float | None = None
    outline: list[dict[str, Any]] = Field(default_factory=list)  # ordered lines / arcs (u, v)


class Cutout(_M):
    id: str  # "C001"
    kind: Literal["through", "recess", "stepped", "notch"]
    host_face_id: str
    entry_normal: Vec3
    levels: list[CutoutLevel]  # from the entry face inward
    total_depth_mm: float | None  # None if through
    edge_distance_mm: float | None = None
    web_to_neighbor_mm: float | None = None  # thinnest bridge to another opening
    edge_side: str | None = None  # notches: which edge of the outline
    pattern_id: str | None = None
    face_ids: list[str]
    floor_type: Literal["flat", "other", "through"] = "through"
    description: str
    warnings: list[str] = Field(default_factory=list)
    # what it is, from its shape alone, and which way it looks, in the part's own axes
    role: Literal["groove", "notch", "pocket", "slot", "step", "opening"] | None = None
    facing: str | None = (
        None  # the nearest axis of the face it is cut into: "+X" ... or "oblique (...)"
    )
    opens_toward: str | None = None  # a notch or groove that runs out through an edge: that way


class CutoutPattern(_M):
    id: str
    kind: Literal["linear", "rectangular_grid", "irregular_group"]
    cutout_ids: list[str]
    count: int
    pitch_mm: float | None = None
    description: str


class ShapeClass(Inference):
    label: Literal[
        "plate",
        "l_bracket",
        "u_bracket",
        "z_bracket",
        "angle",
        "bar",
        "extrusion_profile",
        "tube",
        "shaft",
        "disc",
        "ring",
        "block",
        "housing",
        "gear_like",
        "serrated",
        "sheet_metal",
        "fastener",
        "freeform",
        "other",
    ]
    thickness_mm: float | None = None
    notes: list[str] = Field(default_factory=list)


class SemanticTag(Inference):
    kind: Literal[
        "motor_mount",
        "board_mount",
        "servo_mount",
        "bearing_seat",
        "shaft_bore",
        "extrusion_profile",
        "fastener_hole_pattern",
        "standoff",
        "belt_slot",
        "other",
    ]
    label: str
    knowledge_id: str | None = None
    feature_ids: list[str] = Field(default_factory=list)


# ---------- understanding layer ----------
class Evidence(_M):
    code: str  # machine-readable, e.g. "shape_class:l_bracket", "neighbor:motor", "name:shoulder"
    refs: list[str] = Field(default_factory=list)  # IDs involved (faces, holes, parts, joints)
    weight: float = 0.0
    text: str = ""


class Hypothesis(_M):
    label: str
    confidence: float
    evidence: list[Evidence] = Field(default_factory=list)


class AAGSummary(_M):
    nodes: int
    edges: int
    edge_types: dict[str, int]  # convex / concave / smooth
    base_body: str | None = None


class StructuralFeature(_M):
    id: str  # "S001"
    kind: Literal[
        "rib",
        "gusset",
        "web",
        "step",
        "lightening_cutout",
        "bend",
        "flange",
        "standoff_wall",
    ]
    face_ids: list[str]
    thickness_mm: float | None = None
    height_mm: float | None = None
    length_mm: float | None = None
    angle_deg: float | None = None
    radius_mm: float | None = None
    supports: list[str] = Field(default_factory=list)
    description: str
    confidence: float


class SymmetryInfo(_M):
    mirror_planes: list[dict[str, Any]] = Field(default_factory=list)
    rotational: list[dict[str, Any]] = Field(default_factory=list)
    description: str = ""


class ProcessGuess(_M):
    ranked: list[Hypothesis]
    source: Literal["inferred", "user"] = "inferred"


class PartUnderstanding(_M):
    aag: AAGSummary
    structural_features: list[StructuralFeature] = Field(default_factory=list)
    symmetry: SymmetryInfo
    process: ProcessGuess
    roles: list[Hypothesis] = Field(default_factory=list)
    mirror_of_part_id: str | None = None


class RigidGroup(_M):
    id: str  # "L0" ground, "L1", ...
    instance_ids: list[str]
    is_ground: bool = False
    ground_evidence: list[Evidence] = Field(default_factory=list)
    mass_g: float | None = None
    description: str = ""


class KinJoint(_M):
    id: str  # "KJ1", ordered from ground outward
    kind: Literal["revolute", "prismatic", "cylindrical", "fixed_uncertain"]
    parent_link: str
    child_link: str
    axis: Axis
    evidence: list[Evidence] = Field(default_factory=list)
    confidence: float
    driven_by: str | None = None
    range_deg_or_mm: tuple[float, float] | None = None
    blocked_by: list[str] = Field(default_factory=list)
    description: str = ""
    declared_by_designer: bool = False  # from the `kinematics:` section: replaces the detection
    range_source: Literal["designer", "motion_check"] | None = None  # who set range_deg_or_mm
    positive_direction: Literal["ccw", "cw", "+", "-"] | None = None  # sign of positive motion


class Mechanism(_M):
    id: str  # "M1"
    kind: Literal[
        "gear_pair",
        "belt_drive",
        "lead_screw",
        "direct_drive",
        "rack_and_pinion",
        "linkage_loop",
        "unknown",
    ]
    instance_ids: list[str]
    ratio: float | None = None
    parameters: dict[str, Any] = Field(default_factory=dict)
    input_instance_id: str | None = None
    output_joint_id: str | None = None
    confidence: float
    evidence: list[Evidence] = Field(default_factory=list)
    description: str = ""


class KinematicModel(_M):
    links: list[RigidGroup]
    joints: list[KinJoint]
    mechanisms: list[Mechanism] = Field(default_factory=list)
    dof: int = 0
    topology: Literal[
        "static",
        "serial_chain",
        "tree",
        "closed_loop",
        "mobile_base",
        "mobile_manipulator",
        "mixed",
    ] = "static"
    floating_groups: list[str] = Field(default_factory=list)
    description: str = ""
    mermaid: str = ""
    headline: str = ""  # "Likely: 6-axis serial arm (confidence X; evidence ...)"; empty for others
    headline_confidence: float | None = None
    headline_evidence: list[str] = Field(default_factory=list)
    statement: str = ""  # the headline plus chain facts and the axis-pattern result
    axis_pattern: list[str] = Field(default_factory=list)  # OK:/DIFFERS: lines (six-axis arms)

    @model_serializer(mode="wrap")
    def _omit_empty_headline(self, handler: Any) -> dict[str, Any]:
        """The headline fields appear in report.json only when there is a headline to carry."""
        data: dict[str, Any] = handler(self)
        if not self.headline and not self.statement:
            for key in (
                "headline",
                "headline_confidence",
                "headline_evidence",
                "statement",
                "axis_pattern",
            ):
                data.pop(key, None)
        return data


class LoadPath(_M):
    id: str
    load_source: str
    path: list[str]
    weakest_connection: str | None = None
    fastener_count_min: int | None = None
    description: str = ""


class WeakSpot(_M):
    id: str  # "W001"
    severity: Literal["high", "medium", "low", "info"]
    category: Literal[
        "edge_distance",
        "cutout_web",
        "thin_wall",
        "sharp_internal_corner",
        "cantilever",
        "single_fastener",
        "short_screw",
        "unsupported_span",
        "floating_part",
        "tipping",
        "interference",
        "unfilleted_bend",
        "joint_play",
        "other",
    ]
    refs: list[str] = Field(default_factory=list)
    value: float | None = None
    threshold: float | None = None
    unit: str | None = None
    message: str
    suggestion: str | None = None
    depends_on_assumption: str | None = None


class StabilityInfo(_M):
    center_of_mass: Vec3
    support_points: list[Vec3] = Field(default_factory=list)
    support_polygon_area_mm2: float | None = None
    com_height_mm: float
    min_margin_mm: float | None = None
    tipping_angle_deg: float | None = None
    tipping_direction: Vec3 | None = None
    extended_center_of_mass: Vec3 | None = None
    extended_margin_mm: float | None = None
    extended_tipping_angle_deg: float | None = None
    description: str = ""


class SubassemblyRole(_M):
    subassembly: str
    roles: list[Hypothesis]


class AnswerOption(_M):
    value: str
    label: str


class Question(_M):
    id: str  # stable across runs: hash of (kind, refs)
    kind: Literal[
        "confirm_role",
        "choose_role",
        "material",
        "process",
        "connection_type",
        "joint_drive",
        "joint_range",
        "joint_ranges",
        "joint_directions",
        "joint_direction",
        "joint_axis",
        "kin_base",
        "files_frame",
        "payload",
        "purpose",
        "load",
        "environment",
        "missing_part",
        "free_text",
    ]
    priority: int
    text: str
    refs: list[str] = Field(default_factory=list)
    why: str
    answer_type: Literal[
        "yes_no", "single_choice", "multi_choice", "number", "number_with_unit", "text"
    ] = "text"
    options: list[AnswerOption] | None = None
    unit: str | None = None
    default_guess: str | None = None
    image: str | None = None
    applies_to: list[str] = Field(default_factory=list)


class Answer(_M):
    question_id: str
    status: Literal["answered", "skipped", "not_sure"]
    value: str | float | list[str] | None = None
    note: str | None = None
    answered_at: str | None = None
    question: str | None = None  # the question text, so the pack can print a Q&A list


class KinContactDebug(_M):
    """One contact between two instances and what the kinematic model did with its pair."""

    id: str
    instance_a: str
    instance_b: str
    name_a: str
    name_b: str
    kind: str
    area_mm2: float | None = None
    normal: Vec3 | None = None
    centroid: Vec3 | None = None
    distance_mm: float
    connection: str  # how the pair was classified: fixed, soft, revolute, ... or none
    link_a: str
    link_b: str
    decision: Literal["merged", "separate"]
    reason: str


class KinHolePairDebug(_M):
    """A stack of coaxial holes across instances, and whether it became a fastener."""

    joint_id: str
    instance_ids: list[str]
    instance_names: list[str]
    links: list[str]
    hole_refs: list[tuple[str, str]]
    diameters_mm: list[float]
    stack_thickness_mm: float
    axis: Axis
    became_fastener: bool
    reason: str
    kinematic_effect: str


class KinematicsDebug(_M):
    contacts: list[KinContactDebug] = Field(default_factory=list)
    hole_pairs: list[KinHolePairDebug] = Field(default_factory=list)


class Understanding(_M):
    kinematics: KinematicModel
    kinematics_debug: KinematicsDebug | None = None

    @model_serializer(mode="wrap")
    def _omit_absent_debug(self, handler: Any) -> dict[str, Any]:
        """report.json carries ``kinematics_debug`` only when --debug-kinematics asked for it."""
        data: dict[str, Any] = handler(self)
        if data.get("kinematics_debug") is None:
            data.pop("kinematics_debug", None)
        if not data.get("load_path_note"):
            data.pop("load_path_note", None)
        return data

    load_paths: list[LoadPath] = Field(default_factory=list)
    load_path_note: str = ""  # the tracing rule and the parts it left out; empty without load paths
    weak_spots: list[WeakSpot] = Field(default_factory=list)
    stability: StabilityInfo | None = None
    subassembly_roles: list[SubassemblyRole] = Field(default_factory=list)
    questions: list[Question] = Field(default_factory=list)
    conflicts: list[str] = Field(default_factory=list)
    answers: list[Answer] = Field(default_factory=list)
    summary: str = ""


class StepMaterial(_M):
    """A material the STEP file assigns to a part (names are cleaned; they are labels)."""

    name: str
    description: str | None = None
    density_stated: float | None = None  # the number in the file (its unit is not trusted)
    density_g_cm3: float | None = None  # that number as g/cm3 when it is plausible (see step_apply)
    density_used: bool = False  # True when it set the part's mass


class PmiDimension(_M):
    """A dimension the STEP file states, with the cross-check against the geometry where one exists."""

    id: str  # "PMI001"
    kind: str  # "linear_distance", "diameter", "radius", ... (the file's dimension type)
    stated: float  # mm, or degrees for an angle
    unit: Literal["mm", "deg"] = "mm"
    plus: float | None = None
    minus: float | None = None
    face_ids: list[str] = Field(default_factory=list)
    measured: float | None = None
    status: Literal["within_tolerance", "outside_tolerance", "not_checked"] = "not_checked"
    note: str = ""


class PmiTolerance(_M):
    """A geometric tolerance the STEP file states. It is repeated, not checked: the model's geometry is nominal."""

    id: str  # "GDT001"
    kind: str  # "flatness", "perpendicularity", "position", ... (the file's tolerance type)
    value_mm: float  # the size of the tolerance zone
    zone: Literal["width", "diameter", "spherical_diameter"] = "width"
    material_condition: Literal["maximum", "least"] | None = None
    max_value_mm: float | None = None
    modifiers: list[str] = Field(default_factory=list)  # further modifiers the file states, by name
    datums: list[str] = Field(default_factory=list)  # datum names, primary first
    face_ids: list[str] = Field(default_factory=list)
    note: str = ""


class PmiDatum(_M):
    """A datum the STEP file states, with the faces of this part that carry it."""

    name: str
    face_ids: list[str] = Field(default_factory=list)


class StepData(_M):
    """What the STEP file itself states about a part. Absent when it states none of this."""

    product_name: str | None = None
    description: str | None = None
    color_rgb: list[float] | None = None
    material: StepMaterial | None = None
    layers: list[str] = Field(default_factory=list)
    dimensions: list[PmiDimension] = Field(default_factory=list)
    tolerances: list[PmiTolerance] = Field(default_factory=list)
    datums: list[PmiDatum] = Field(default_factory=list)

    @model_serializer(mode="wrap")
    def _omit_absent_tolerances(self, handler: Any) -> dict[str, Any]:
        """A part without geometric tolerances or datums is written as it was before they were read."""
        data: dict[str, Any] = handler(self)
        for key in ("tolerances", "datums"):
            if not data.get(key):
                data.pop(key, None)
        return data


class InsideFacts(_M):
    """What the inside of a housing-like part measures (open on one side, hollow inside).

    Measured by casting rays along the part's own box axes, so every number is an estimate with
    the mesh error of the ray casting (a fraction of a percent of the part's size). ``opening_normal``
    points out of the part through the open side; the inner length and width are the cavity's
    extent across that direction (``length_axis`` and ``width_axis``, unit vectors in the part's
    frame), the depth is measured from the rim of the part down to the floor of the cavity.
    """

    opening_normal: Vec3
    opens_toward: str
    rim_centre: (
        Vec3  # the middle of the opening, at the height of the part's top, in the part's frame
    )
    length_axis: Vec3
    width_axis: Vec3
    inner_length_mm: float
    inner_width_mm: float
    inner_depth_mm: float
    free_volume_mm3: float
    cavity_fill: (
        float  # free volume as a share of the inner length x width x depth box (1 = plain box)
    )
    floor_thickness_mm: float | None = None
    side_wall_mm: float | None = None  # typical thickness of the walls round the cavity
    faces_inside: int = 0  # faces that line the cavity (its floor and walls and what stands in it)
    faces_back: int = 0  # faces below the cavity floor, on the closed side (the underside)
    faces_outside: int = 0  # all other faces (the outer walls and the rim)
    evidence: str = ""


class Part(_M):
    id: str
    name: str
    source_file: str
    content_hash: str
    is_valid_solid: bool
    bbox: BBox
    obb: OrientedBBox
    mass: MassProperties
    topology: TopologySummary
    shape_class: ShapeClass
    holes: list[Hole] = Field(default_factory=list)
    hole_patterns: list[HolePattern] = Field(default_factory=list)
    fillets: list[Fillet] = Field(default_factory=list)
    chamfers: list[Chamfer] = Field(default_factory=list)
    bosses: list[Boss] = Field(default_factory=list)
    slots: list[Slot] = Field(default_factory=list)
    pockets: list[Pocket] = Field(default_factory=list)
    cutouts: list[Cutout] = Field(default_factory=list)
    cutout_patterns: list[CutoutPattern] = Field(default_factory=list)
    semantic_tags: list[SemanticTag] = Field(default_factory=list)
    likely_purchased_hardware: bool = False
    hardware_guess: str | None = None
    color_rgb: list[float] | None = None
    min_wall_thickness_mm: float | None = None
    images: list[str] = Field(default_factory=list)
    warnings: list[str] = Field(default_factory=list)
    understanding: PartUnderstanding | None = None
    name_cleaned: bool = False  # the name in the file was changed by cleaning; its text is not kept
    from_step: StepData | None = None
    inside: InsideFacts | None = None
    # a name for the part that does not depend on its position in the list (see compare/signature.py, part_uid)
    uid: str | None = None

    @model_serializer(mode="wrap")
    def _omit_absent_step_data(self, handler: Any) -> dict[str, Any]:
        """report.json carries ``from_step``, ``inside`` and ``uid`` only for a part that has them."""
        data: dict[str, Any] = handler(self)
        for key in ("from_step", "inside", "uid"):
            if data.get(key) is None:
                data.pop(key, None)
        return data


# ---------- assembly ----------
class Instance(_M):
    id: str
    part_id: str
    parent_instance_id: str | None
    path: str
    position: Vec3
    rotation_matrix: list[list[float]]
    rotation_axis_angle: tuple[Vec3, float]
    global_bbox: BBox
    subassembly: str | None = None
    source_file: str | None = None  # the input file, when several files are combined
    # the part's uid, "#" and a number among the instances of that part (see tree.instance_uids)
    uid: str | None = None

    @model_serializer(mode="wrap")
    def _omit_absent_source(self, handler: Any) -> dict[str, Any]:
        """A single-file report has no ``source_file`` on its instances; an old report has no ``uid``."""
        data: dict[str, Any] = handler(self)
        for key in ("source_file", "uid"):
            if data.get(key) is None:
                data.pop(key, None)
        return data


class BOMLine(_M):
    part_id: str
    name: str
    quantity: int
    mass_each_g: float | None = None
    category: Literal["fabricated", "purchased_hardware", "unknown"]


_OLD_TOUCH = re.compile(r"touches (?:at a point|along a line)")


class Contact(_M):
    id: str
    instance_a: str
    instance_b: str
    kind: Literal["planar_face", "cylindrical_fit", "edge_or_point", "overlap", "near_miss"]
    min_distance_mm: float
    contact_area_mm2: float | None = None
    normal: Vec3 | None = None
    fit: Literal["clearance", "line_to_line", "interference"] | None = None
    fit_value_mm: float | None = None

    @field_validator("kind", mode="before")
    @classmethod
    def _old_kinds(cls, value: Any) -> Any:
        """Reports and cache entries written before 3571f9a say "point" or "line"."""
        return "edge_or_point" if value in ("point", "line") else value


class Mate(_M):
    """A feature of one part that meets a feature of another, and the gap between them (see assembly/mating.py)."""

    id: str  # "MT001"
    kind: Literal["groove_rib", "pin_hole"]
    instance_a: str  # the instance that holds the groove or the bore
    instance_b: str  # the instance with the rib, tab, block or pin
    feature_a: str  # a cut-out or hole ID of A
    feature_b: str  # what meets it in B: a boss ID or "faces F0012 and F0013"
    clearance_mm: float  # width (groove and rib) or diameter (pin and hole) difference; negative = interference
    gap_a_mm: float | None = None  # groove and rib: the gap on each of the two walls
    gap_b_mm: float | None = None
    fit: Literal["clearance", "transition", "interference"]  # by the number only


class PartJoin(_M):
    """How a cover goes onto a base: which way, how far it goes in, the gaps and what holds it (see
    assembly/joining.py). Every number is measured on the placed parts; the fit word is by the
    number only."""

    id: str  # "JN001"
    base_instance: str  # the instance with the cavity
    cover_instance: str
    opens_toward: Vec3  # the way the base's cavity opens, in the assembly frame
    closes_toward: str  # the axis the cover travels along to go on ("-Z"), or "oblique (...)"
    kind: Literal["rests_on_rim", "lip_in_cavity", "skirt_over_outside", "lip_and_skirt"]
    overlap_depth_mm: (
        float  # how far the cover goes below the rim of the base (0 when it rests on it)
    )
    gap_length_low_mm: float | None = None  # lip in the cavity: the gap on each of its four sides
    gap_length_high_mm: float | None = None
    gap_width_low_mm: float | None = None
    gap_width_high_mm: float | None = None
    clearance_mm: float | None = None  # the smallest of the four gaps; negative = interference
    fit: Literal["rests", "loose", "slip", "close", "interference"]
    held_by: list[str] = Field(default_factory=list)  # fastener joints between the two, if any
    mates: list[str] = Field(
        default_factory=list
    )  # mate IDs between the two (groove and rib, pin and hole)
    evidence: str = ""


class FastenerJoint(Inference):
    id: str
    instance_ids: list[str]
    hole_refs: list[tuple[str, str]]
    axis: Axis
    common_diameter_mm: float
    stack_thickness_mm: float
    suggested_fastener: str | None = None
    has_threaded_end: bool = False
    existing_fastener_instance_id: str | None = None
    pivot_candidate: bool = False  # a wide, long bore with no screw size: more likely a pivot
    bore_pair: bool = (
        False  # a wide but short coaxial bore pair: a locating feature or bearing seat
    )


class Relation(_M):
    id: str
    subject: str
    predicate: Literal[
        "rests_on",
        "bolted_to",
        "mounted_on",
        "inserted_into",
        "adjacent_to",
        "contains",
        "aligned_with",
    ]
    object: str
    via: list[str]
    sentence: str
    confidence: float

    @field_validator("sentence", mode="before")
    @classmethod
    def _old_wording(cls, value: Any) -> Any:
        """The sentence the older reports carry for a touch that is now one kind."""
        if isinstance(value, str):
            return _OLD_TOUCH.sub("touches at an edge or point", value)
        return value


class SpatialFact(_M):
    subject: str
    relation: Literal[
        "above", "below", "left_of", "right_of", "in_front_of", "behind", "inside", "centered_on"
    ]
    object: str
    distance_mm: float | None = None
    sentence: str


class Subassembly(_M):
    name: str
    instance_ids: list[str]
    bbox: BBox
    mass_g: float | None = None
    summary: str


class AssemblyInfo(_M):
    root_name: str
    up_axis: AxisLabel = "+Z"
    front_axis: AxisLabel = "-Y"
    instances: list[Instance]
    subassemblies: list[Subassembly]
    bom: list[BOMLine]
    global_bbox: BBox
    total_mass_g: float | None = None
    center_of_mass: Vec3 | None = None
    contacts: list[Contact] = Field(default_factory=list)
    fastener_joints: list[FastenerJoint] = Field(default_factory=list)
    relations: list[Relation] = Field(default_factory=list)
    spatial_facts: list[SpatialFact] = Field(default_factory=list)
    interferences: list[dict[str, Any]] = Field(default_factory=list)
    fastener_shopping_list: list[dict[str, Any]] = Field(default_factory=list)
    mates: list[Mate] = Field(default_factory=list)  # absent from report.json when none were found
    joins: list[PartJoin] = Field(
        default_factory=list
    )  # absent from report.json when none were found

    @model_serializer(mode="wrap")
    def _omit_absent_mates(self, handler: Any) -> dict[str, Any]:
        data: dict[str, Any] = handler(self)
        for key in ("mates", "joins"):
            if not data.get(key):
                data.pop(key, None)
        return data

    @property
    def fasteners(self) -> list[FastenerJoint]:
        """Fastener joints proper: not a pivot candidate and not a large bore pair."""
        return [j for j in self.fastener_joints if not j.pivot_candidate and not j.bore_pair]

    @property
    def pivots(self) -> list[FastenerJoint]:
        """Wide, long bores with no screw size: more likely a pivot or press fit than a screw."""
        return [j for j in self.fastener_joints if j.pivot_candidate]

    @property
    def bore_pairs(self) -> list[FastenerJoint]:
        """Large coaxial bore pairs too short to be a pivot: a locating feature or bearing seat."""
        return [j for j in self.fastener_joints if j.bore_pair]


class Meta(_M):
    schema_version: str
    tool_version: str
    generated_at: str | None
    source_files: list[str]
    original_length_unit: str
    tolerances: dict[str, float]
    options: dict[str, Any]


class SourceFile(_M):
    """One input file of a combined run."""

    name: str  # cleaned file name, unique within the run
    sha256: str
    size_bytes: int
    placement: Literal["as in file", "designer-supplied"] = "as in file"
    offset_mm: list[float] | None = None  # designer-supplied only
    rotation_deg: list[float] | None = None


class Report(_M):
    meta: Meta
    parts: list[Part]
    assembly: AssemblyInfo | None = None
    understanding: Understanding | None = None
    warnings: list[str] = Field(default_factory=list)
    errors: list[dict[str, Any]] = Field(default_factory=list)
    sources: list[SourceFile] = Field(default_factory=list)  # empty (and absent) for one file

    @model_serializer(mode="wrap")
    def _omit_empty_sources(self, handler: Any) -> dict[str, Any]:
        """``sources`` appears only when several files were combined."""
        data: dict[str, Any] = handler(self)
        if not data.get("sources"):
            data.pop("sources", None)
        return data


def json_schema() -> dict[str, Any]:
    """JSON Schema of the Report contract."""
    return Report.model_json_schema()
