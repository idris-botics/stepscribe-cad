# SPDX-License-Identifier: AGPL-3.0-only
# Copyright (C) 2026 idris sadiq
"""Typer command line: ``stepscribe pack|analyze|render|section|init-context|schema|version``."""

from __future__ import annotations

import json
import sys
import tempfile
from pathlib import Path
from typing import TYPE_CHECKING, Annotated, Any

import typer
from rich.console import Console
from rich.markup import escape
from rich.progress import BarColumn, Progress, TextColumn, TimeElapsedColumn
from rich.table import Table

from stepscribe import __version__, config, envcheck, limits, timings
from stepscribe import cache as cache_mod
from stepscribe.errors import FriendlyGroup
from stepscribe.io.discovery import find_step_files
from stepscribe.io.step_text import non_utf8_warning
from stepscribe.progress import Progress as Progress_

if TYPE_CHECKING:
    from stepscribe.analysis import AnalyzeOptions

app = typer.Typer(
    add_completion=False,
    no_args_is_help=True,
    cls=FriendlyGroup,
    help="Turn STEP files into an LLM Context Pack.",
)


def _print_version(value: bool) -> None:
    if value:
        typer.echo(__version__)
        raise typer.Exit()


@app.callback()
def _main(
    ctx: typer.Context,
    version_flag: Annotated[
        bool,
        typer.Option(
            "--version",
            help="Print the stepscribe version and exit.",
            callback=_print_version,
            is_eager=True,
        ),
    ] = False,
    debug: Annotated[
        bool, typer.Option("--debug", help="Show the full traceback when something fails.")
    ] = False,
) -> None:
    ctx.meta["stepscribe.debug"] = debug
    del version_flag  # handled by its eager callback


console = Console()


def _utf8() -> None:
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(encoding="utf-8", errors="replace")  # type: ignore[union-attr]
        except (AttributeError, ValueError):
            pass


_utf8()

Path_ = Annotated[Path, typer.Argument(exists=True, help="A .step/.stp file or a folder of them.")]
Out = Annotated[Path, typer.Option("--out", "-o", help="Output directory.")]


def _declare_process(opts: AnalyzeOptions, process: str | None) -> None:
    """Put a ``--process`` value (fdm, sheet, cnc or unknown) into the options, or refuse it plainly."""
    if process is None:
        return
    from stepscribe.understanding.process import declared_process

    label = declared_process(process)
    if label is None:
        raise typer.BadParameter("must be one of fdm, sheet, cnc, unknown", param_hint="--process")
    opts.extra["default_process"] = label


def _options(
    material: str | None,
    density: float | None,
    up: str,
    front: str,
    check_interference: bool,
    precision: int,
    no_timestamp: bool,
    fast: bool = False,
    understanding: bool = True,
    check_motion: bool = False,
    motion_budget_s: int = 120,
    debug_graphs: bool = False,
    debug_kinematics: bool = False,
    pivot_min_diameter: float | None = None,
    pivot_min_length_ratio: float | None = None,
) -> AnalyzeOptions:
    from stepscribe.analysis import AnalyzeOptions

    return AnalyzeOptions(
        density=density,
        material=material,
        up=up,
        front=front,
        no_timestamp=no_timestamp,
        check_interference=check_interference,
        precision=precision,
        skip_wall_thickness=fast,
        understanding=understanding,
        check_motion=check_motion,
        motion_budget_s=motion_budget_s,
        debug_graphs=debug_graphs,
        debug_kinematics=debug_kinematics,
        pivot_min_diameter_mm=pivot_min_diameter,
        pivot_min_length_ratio=pivot_min_length_ratio,
    )


def _run(
    files: list[Path],
    jobs_tpl: dict[str, Any],
    jobs: int,
    timeout_s: int,
    combine: str | None = None,
) -> list[dict[str, Any]]:
    from stepscribe.batch import Job, output_names, run_jobs

    envcheck.check_occt()  # one clear line if OpenCASCADE is the wrong version
    for f in files:
        warning = limits.large_file_warning(f.stat().st_size)
        if warning:
            typer.echo(f"warning: {f.name}: {warning}", err=True)
        text_warning = non_utf8_warning(f)
        if text_warning:
            typer.echo(f"warning: {f.name}: {text_warning}", err=True)
    if combine is not None:  # one job for all the files: they become one assembly
        todo = [
            Job(
                path=str(files[0].parent / f"{combine or 'combined'} ({len(files)} files)"),
                paths=[str(f) for f in files],
                name=combine or None,
                **jobs_tpl,
            )
        ]
        timeout_s *= len(files)
    else:
        names = output_names(files)
        for f in files:
            if f in names:
                typer.echo(f"{f.name}: written as {names[f]} (another input has the same name)")
        todo = [Job(path=str(f), out_name=names.get(f), **jobs_tpl) for f in files]
    results: list[dict[str, Any]] = []
    if len(todo) > 1:
        with Progress(
            TextColumn("{task.description}"),
            BarColumn(),
            TextColumn("{task.completed}/{task.total}"),
            TimeElapsedColumn(),
            console=console,
        ) as bar:
            task = bar.add_task("stepscribe", total=len(todo))
            results = run_jobs(todo, jobs, timeout_s, on_done=lambda r: bar.advance(task))
    else:
        with Progress(
            TextColumn("{task.description}"),
            BarColumn(),
            TextColumn("{task.percentage:>3.0f}%"),
            TimeElapsedColumn(),
            console=console,
        ) as bar:
            task = bar.add_task("starting", total=100)

            def on_progress(p: Progress_) -> None:
                bar.update(
                    task,
                    completed=100 * p.fraction,
                    description=f"{p.message[:48]:<48} remaining {p.eta_text}",
                )

            results = run_jobs(todo, 1, timeout_s, callback=on_progress)
    return results


def _summary(results: list[dict[str, Any]]) -> None:
    table = Table(title="stepscribe summary")
    columns = (
        "file",
        "parts",
        "holes",
        "fastener joints",
        "moving joints",
        "relations",
        "mass g",
        "warnings",
        "status",
    )
    for col in columns:
        table.add_column(
            col, overflow="fold"
        )  # a narrow terminal wraps a name instead of cutting it off
    for r in results:
        status = r["status"] if r["status"] == "ok" else f"[red]{r['status']}[/red]"
        table.add_row(
            Path(r["file"]).name,
            str(r["parts"]),
            str(r["holes"]),
            str(r["joints"]),
            str(r.get("moving_joints", 0)),
            str(r["relations"]),
            "-" if r["mass_g"] is None else str(r["mass_g"]),
            str(r["warnings"]),
            status,
        )
    console.print(table)
    if any(r["status"] == "ok" for r in results) and all(r["mass_g"] is None for r in results):
        console.print(
            "mass unknown: pass --material (for example --material alu) or set material: in design_context.yaml"
        )
    for r in results:
        for e in r["errors"]:
            console.print(f"[red]{Path(r['file']).name}:[/red] {e}")


def _image_params(
    images: str, max_side: int, no_images: bool, include: str | None = None
) -> tuple[bool, dict[str, Any]]:
    """(render images at all, the export() parameters for --images or --include); basic adds nothing."""
    from stepscribe.render.extra_images import IMAGE_SETS, custom_set, parse_groups

    if include is not None:
        try:
            groups = parse_groups(include)
        except ValueError as exc:
            raise typer.BadParameter(str(exc), param_hint="--include") from None
        if not groups:  # "none": no pictures
            return False, {}
        return not no_images, (
            {"image_set": custom_set(groups), "image_max_side": max_side} if not no_images else {}
        )

    if images not in IMAGE_SETS:
        raise typer.BadParameter(f"must be one of {', '.join(IMAGE_SETS)}", param_hint="--images")
    on = not no_images and images != "none"
    if on and images in ("standard", "full"):
        return on, {"image_set": images, "image_max_side": max_side}
    return on, {}


def _mesh_params(
    meshes: bool, max_triangles: int, visual_cap: int | None, collision: str = "single"
) -> dict[str, Any]:
    """The export() parameters for --meshes (empty when off, so default runs are unchanged)."""
    from stepscribe.pack import decompose
    from stepscribe.pack.meshes import COLLISION_MODES

    if collision not in COLLISION_MODES:
        raise typer.BadParameter(
            f"must be one of {', '.join(COLLISION_MODES)}", param_hint="--collision"
        )
    if collision == "decompose":
        if not meshes:
            raise typer.BadParameter("decompose needs --meshes", param_hint="--collision")
        if not decompose.available():
            raise typer.BadParameter(
                f"decompose needs the optional extra: {decompose.INSTALL}", param_hint="--collision"
            )
    if not meshes:
        return {}
    out: dict[str, Any] = {"meshes": True, "mesh_max_triangles": max_triangles}
    if visual_cap is not None:
        out["mesh_visual_max_triangles"] = visual_cap
    if collision != "single":
        out["mesh_collision"] = collision
    return out


@app.command()
def pack(
    paths: Annotated[
        list[Path],
        typer.Argument(
            exists=True,
            help="STEP files, folders or zips of them. Several files are combined into one pack.",
        ),
    ],
    out: Out = Path("out"),
    context: Annotated[Path | None, typer.Option("--context", help="design_context.yaml")] = None,
    process: Annotated[
        str | None,
        typer.Option(
            "--process",
            help="How the parts are made, for the guidelines: fdm, sheet, cnc or unknown.",
        ),
    ] = None,
    material: Annotated[
        str | None, typer.Option(help="Material keyword, e.g. alu, steel, pla.")
    ] = None,
    density: Annotated[
        float | None, typer.Option(help="Density in g/cm3 (overrides --material).")
    ] = None,
    up: Annotated[str, typer.Option(help="Up axis: +X,-X,+Y,-Y,+Z,-Z")] = "+Z",
    front: Annotated[str, typer.Option(help="Front axis")] = "-Y",
    budget_tokens: Annotated[
        int, typer.Option(help="Token budget for context_pack.md")
    ] = config.DEFAULT_BUDGET_TOKENS,
    no_images: Annotated[
        bool, typer.Option("--no-images", help="Skip rendering (fast mode).")
    ] = False,
    images: Annotated[
        str,
        typer.Option(
            "--images",
            help="Image set: none, basic (the default: today's views), standard (adds a hole map, a three-view drawing and a weak-spot overlay per part) or full.",
        ),
    ] = "basic",
    include: Annotated[
        str | None,
        typer.Option(
            "--include",
            help="Choose what to make instead of --images: a comma list of dimensions, holes, features, details, inside, sections, thickness, weak, assembly (or none). The overview pictures are always drawn; only the chosen groups are added. 'dimensions' is the three-view drawing and the Dimensions section of each part file.",
        ),
    ] = None,
    image_max_side: Annotated[
        int,
        typer.Option(
            "--image-max-side",
            min=400,
            help="Longest side in pixels of the extra images of the standard and full sets.",
        ),
    ] = limits.IMAGE_MAX_SIDE,
    check_interference: Annotated[bool, typer.Option("--check-interference")] = False,
    understanding: Annotated[
        bool,
        typer.Option(
            "--understanding/--no-understanding",
            help="Kinematics, mechanisms, roles, weak spots and questions (05_understanding.md).",
        ),
    ] = True,
    check_motion: Annotated[
        bool, typer.Option("--check-motion", help="Move each joint and test collisions (slow).")
    ] = False,
    motion_budget_s: Annotated[int, typer.Option(help="Time budget for --check-motion.")] = 120,
    meshes: Annotated[
        bool,
        typer.Option(
            "--meshes",
            help="Also write meshes/ (one visual and one collision STL per robot link, metres, link frame) and reference them in robot.urdf. Robots only.",
        ),
    ] = False,
    mesh_max_triangles: Annotated[
        int,
        typer.Option(
            "--mesh-max-triangles",
            min=12,
            help="Most triangles in one link's collision mesh (see --visual-triangle-cap for the visual ones).",
        ),
    ] = limits.LINK_MESH_MAX_TRIANGLES,
    visual_triangle_cap: Annotated[
        int | None,
        typer.Option(
            "--visual-triangle-cap",
            min=12,
            help="Most triangles in one link's visual mesh, by coarser tessellation. Default: no cap.",
        ),
    ] = None,
    collision: Annotated[
        str,
        typer.Option(
            "--collision",
            help="With --meshes: single (default, one collision mesh per link) or decompose (several convex pieces per link; needs stepscribe-cad[collision]; slow).",
        ),
    ] = "single",
    debug_graphs: Annotated[
        bool, typer.Option("--debug-graphs", help="Also write data/aag_<part>.json.")
    ] = False,
    debug_kinematics: Annotated[
        bool,
        typer.Option(
            "--debug-kinematics",
            help="Also write data/kinematics_debug.md: why each contact was merged or kept apart.",
        ),
    ] = False,
    pivot_min_diameter: Annotated[
        float | None,
        typer.Option(
            "--pivot-min-diameter",
            help="Smallest hole stack (mm) with no screw size that counts as a pivot. Default 20.",
        ),
    ] = None,
    pivot_min_length_ratio: Annotated[
        float | None,
        typer.Option(
            "--pivot-min-length-ratio",
            help="Shortest such stack, in diameters, that counts as a pivot. Default 1.",
        ),
    ] = None,
    jobs: Annotated[int, typer.Option(help="Parallel workers for folders.")] = 1,
    timeout_s: Annotated[
        int, typer.Option(help="Per-file timeout in seconds.")
    ] = config.DEFAULT_TIMEOUT_S,
    precision: Annotated[
        int, typer.Option(help="Decimals in report.json")
    ] = config.FLOAT_PRECISION,
    combine: Annotated[
        bool,
        typer.Option(
            "--combine",
            help="Combine the STEP files of a folder into one pack (one pack per file otherwise).",
        ),
    ] = False,
    no_timestamp: Annotated[bool, typer.Option("--no-timestamp")] = False,
    verbose: Annotated[bool, typer.Option("-v", "--verbose")] = False,
) -> None:
    """Build a context pack for a STEP file, a folder of them, or several files combined.

    Several files, or a zip, become one assembly in one pack; each file keeps its own coordinates.
    A folder alone gives one pack per file unless --combine is given.
    """
    from stepscribe.batch import options_dict, write_index

    work = tempfile.TemporaryDirectory(prefix="stepscribe_in_")
    try:
        files, combined, folder_alone = _pack_inputs(paths, combine, Path(work.name))
        opts = _options(
            material,
            density,
            up,
            front,
            check_interference,
            precision,
            no_timestamp,
            understanding=understanding,
            check_motion=check_motion,
            motion_budget_s=motion_budget_s,
            debug_graphs=debug_graphs,
            debug_kinematics=debug_kinematics,
            pivot_min_diameter=pivot_min_diameter,
            pivot_min_length_ratio=pivot_min_length_ratio,
        )
        _declare_process(opts, process)
        images_on, image_export = _image_params(images, image_max_side, no_images, include)
        tpl = {
            "out_dir": str(out),
            "mode": "pack",
            "options": options_dict(opts),
            "context_file": str(context) if context else None,
            "budget_tokens": budget_tokens,
            "images": images_on,
            "export": {
                **_mesh_params(meshes, mesh_max_triangles, visual_triangle_cap, collision),
                **image_export,
            },
        }
        results = _run(files, tpl, jobs, timeout_s, combined)
        if folder_alone:
            write_index(results, out)
        _summary(results)
        for r in results:
            if r["pack"] and verbose or (r["pack"] and len(results) == 1):
                console.print(f"Pack written to {r['pack']}")
        if any(r["status"] != "ok" for r in results):
            raise typer.Exit(1)
    finally:
        work.cleanup()


def _pack_inputs(
    paths: list[Path], combine: bool, work: Path
) -> tuple[list[Path], str | None, bool]:
    """The STEP files to process, the name of the combined model (None: one pack per file) and
    whether the input was a single folder of independent files."""
    from stepscribe.io.multi import InputError, InputLimits, expand_inputs

    folder_alone = len(paths) == 1 and paths[0].is_dir() and not combine
    try:
        files = (
            find_step_files(paths[0]) if folder_alone else expand_inputs(paths, InputLimits(), work)
        )
    except InputError as exc:
        console.print(f"[red]{escape(str(exc))}[/red]")
        raise typer.Exit(1) from exc
    if not files:
        console.print("[red]No .step/.stp files found.[/red]")
        raise typer.Exit(1)
    if folder_alone or len(files) == 1:
        return files, None, folder_alone
    return files, (paths[0].stem if len(paths) == 1 else ""), False


@app.command()
def export(
    path: Path_,
    out: Annotated[Path, typer.Option("--out", "-o", help="Output directory.")] = Path(
        "stepscribe_export"
    ),
    small_budget_tokens: Annotated[
        int, typer.Option(help="Token budget of the SMALL file and the chat bundle.")
    ] = 12000,
    compact_budget_tokens: Annotated[
        int, typer.Option(help="Token budget of the COMPACT file.")
    ] = config.DEFAULT_BUDGET_TOKENS,
    chat_max_images: Annotated[int, typer.Option(help="Images in the chat bundle.")] = 4,
    chat_max_mb: Annotated[float, typer.Option(help="Total size cap of the chat bundle.")] = 10.0,
    embed_images: Annotated[
        bool, typer.Option("--embed-images", help="Also write *_FULL_embedded.md (large).")
    ] = False,
    no_zip: Annotated[bool, typer.Option("--no-zip")] = False,
    no_images: Annotated[bool, typer.Option("--no-images", help="Skip rendering.")] = False,
    images: Annotated[
        str,
        typer.Option(
            "--images",
            help="Image set: none, basic (the default: today's views), standard (adds a hole map, a three-view drawing and a weak-spot overlay per part) or full.",
        ),
    ] = "basic",
    include: Annotated[
        str | None,
        typer.Option(
            "--include",
            help="Choose what to make instead of --images: a comma list of dimensions, holes, features, details, inside, sections, thickness, weak, assembly (or none). The overview pictures are always drawn; only the chosen groups are added. 'dimensions' is the three-view drawing and the Dimensions section of each part file.",
        ),
    ] = None,
    image_max_side: Annotated[
        int,
        typer.Option(
            "--image-max-side",
            min=400,
            help="Longest side in pixels of the extra images of the standard and full sets.",
        ),
    ] = limits.IMAGE_MAX_SIDE,
    context: Annotated[Path | None, typer.Option("--context", help="design_context.yaml")] = None,
    process: Annotated[
        str | None,
        typer.Option(
            "--process",
            help="How the parts are made, for the guidelines: fdm, sheet, cnc or unknown.",
        ),
    ] = None,
    material: Annotated[str | None, typer.Option(help="Material keyword, e.g. alu.")] = None,
    density: Annotated[float | None, typer.Option(help="Density in g/cm3.")] = None,
    up: Annotated[str, typer.Option(help="Up axis: +X,-X,+Y,-Y,+Z,-Z")] = "+Z",
    front: Annotated[str, typer.Option(help="Front axis")] = "-Y",
    check_interference: Annotated[bool, typer.Option("--check-interference")] = False,
    understanding: Annotated[bool, typer.Option("--understanding/--no-understanding")] = True,
    check_motion: Annotated[bool, typer.Option("--check-motion")] = False,
    debug_kinematics: Annotated[
        bool,
        typer.Option(
            "--debug-kinematics",
            help="Also write data/kinematics_debug.md: why each contact was merged or kept apart.",
        ),
    ] = False,
    pivot_min_diameter: Annotated[
        float | None,
        typer.Option(
            "--pivot-min-diameter",
            help="Smallest hole stack (mm) with no screw size that counts as a pivot. Default 20.",
        ),
    ] = None,
    pivot_min_length_ratio: Annotated[
        float | None,
        typer.Option(
            "--pivot-min-length-ratio",
            help="Shortest such stack, in diameters, that counts as a pivot. Default 1.",
        ),
    ] = None,
    meshes: Annotated[
        bool,
        typer.Option(
            "--meshes",
            help="Also write meshes/ (one visual and one collision STL per robot link, metres, link frame) and reference them in robot.urdf. Robots only.",
        ),
    ] = False,
    mesh_max_triangles: Annotated[
        int,
        typer.Option(
            "--mesh-max-triangles",
            min=12,
            help="Most triangles in one link's collision mesh (see --visual-triangle-cap for the visual ones).",
        ),
    ] = limits.LINK_MESH_MAX_TRIANGLES,
    visual_triangle_cap: Annotated[
        int | None,
        typer.Option(
            "--visual-triangle-cap",
            min=12,
            help="Most triangles in one link's visual mesh, by coarser tessellation. Default: no cap.",
        ),
    ] = None,
    collision: Annotated[
        str,
        typer.Option(
            "--collision",
            help="With --meshes: single (default, one collision mesh per link) or decompose (several convex pieces per link; needs stepscribe-cad[collision]; slow).",
        ),
    ] = "single",
    timings_flag: Annotated[
        bool,
        typer.Option(
            "--timings",
            help="Also write data/timings.json: time per stage and per part (not when the export is reused). Results are unchanged.",
        ),
    ] = False,
    no_cache: Annotated[
        bool,
        typer.Option(
            "--no-cache",
            help="Do not reuse an earlier export of the same inputs: analyse again and write it again (the result is the same).",
        ),
    ] = False,
    jobs: Annotated[int, typer.Option(help="Parallel workers for folders.")] = 1,
    timeout_s: Annotated[
        int, typer.Option(help="Per-file timeout in seconds.")
    ] = config.DEFAULT_TIMEOUT_S,
    precision: Annotated[int, typer.Option()] = config.FLOAT_PRECISION,
    no_timestamp: Annotated[bool, typer.Option("--no-timestamp")] = False,
) -> None:
    """Write a portable export: FULL, COMPACT and SMALL Markdown, a chat bundle and a zip."""
    from stepscribe.batch import options_dict
    from stepscribe.exporter import load_result
    from stepscribe.exporter import write_index as write_export_index

    if timings_flag:
        timings.enable()
    files = find_step_files(path)
    if not files:
        console.print("[red]No .step/.stp files found.[/red]")
        raise typer.Exit(1)
    opts = _options(
        material,
        density,
        up,
        front,
        check_interference,
        precision,
        no_timestamp,
        understanding=understanding,
        check_motion=check_motion,
        debug_kinematics=debug_kinematics,
        pivot_min_diameter=pivot_min_diameter,
        pivot_min_length_ratio=pivot_min_length_ratio,
    )
    _declare_process(opts, process)
    images_on, image_export = _image_params(images, image_max_side, no_images, include)
    tpl = {
        "out_dir": str(out),
        "mode": "export",
        "options": options_dict(opts),
        "context_file": str(context) if context else None,
        "budget_tokens": 0,
        "images": images_on,
        "no_cache": no_cache,
        "export": {
            "small_budget_tokens": small_budget_tokens,
            "compact_budget_tokens": compact_budget_tokens,
            "chat_max_images": chat_max_images,
            "chat_max_mb": chat_max_mb,
            "embed_images": embed_images,
            "make_zip": not no_zip,
            **_mesh_params(meshes, mesh_max_triangles, visual_triangle_cap, collision),
            **image_export,
        },
    }
    results = _run(files, tpl, jobs, timeout_s)
    _summary(results)
    exported = [r for r in (load_result(r["pack"]) for r in results if r["pack"]) if r]
    if path.is_dir() and exported:
        console.print(f"Index written to {write_export_index(exported, out)}")
    reused = {str(x["pack"]) for x in results if x.get("reused")}
    for r in exported:
        console.print(
            f"Export written to {r.folder}" + (" (reused)" if str(r.folder) in reused else "")
        )
    if any(r["status"] != "ok" for r in results):
        raise typer.Exit(1)


@app.command()
def analyze(
    path: Path_,
    out: Out = Path("out"),
    material: Annotated[str | None, typer.Option()] = None,
    density: Annotated[float | None, typer.Option()] = None,
    jobs: Annotated[int, typer.Option()] = 1,
    timeout_s: Annotated[int, typer.Option()] = config.DEFAULT_TIMEOUT_S,
    precision: Annotated[int, typer.Option()] = config.FLOAT_PRECISION,
    no_timestamp: Annotated[bool, typer.Option("--no-timestamp")] = False,
) -> None:
    """Write report.json only (no Markdown, no images)."""
    from stepscribe.batch import options_dict

    files = find_step_files(path)
    if not files:
        console.print("[red]No .step/.stp files found.[/red]")
        raise typer.Exit(1)
    opts = _options(material, density, "+Z", "-Y", False, precision, no_timestamp)
    tpl = {
        "out_dir": str(out),
        "mode": "analyze",
        "options": options_dict(opts),
        "context_file": None,
        "budget_tokens": 0,
        "images": False,
    }
    results = _run(files, tpl, jobs, timeout_s)
    _summary(results)
    if any(r["status"] != "ok" for r in results):
        raise typer.Exit(1)


@app.command()
def diff(
    old: Annotated[
        Path, typer.Argument(exists=True, dir_okay=False, help="The earlier STEP file.")
    ],
    new: Annotated[Path, typer.Argument(exists=True, dir_okay=False, help="The later STEP file.")],
    material: Annotated[
        str | None, typer.Option(help="Material keyword (lets the total mass be compared).")
    ] = None,
    density: Annotated[float | None, typer.Option(help="Density in g/cm3.")] = None,
    out: Annotated[
        Path | None, typer.Option("--out", "-o", help="Also write the text to this file.")
    ] = None,
) -> None:
    """Say what changed between two versions of a design: parts, holes, positions, quantities, joints, weak spots, mass."""
    from stepscribe.api import analyze_full
    from stepscribe.compare.describe import describe_text

    opts = _options(material, density, "+Z", "-Y", False, config.FLOAT_PRECISION, True, False)
    reports = []
    for path in (old, new):
        report = cache_mod.load_report(path, opts)  # an earlier export or MCP analysis of this file
        if report is None:
            with console.status(f"analysing {path.name}..."):
                report = analyze_full(path, opts).report
        if report.errors or not report.parts:
            console.print(f"[red]{path.name} could not be read as a STEP file.[/red]")
            raise typer.Exit(2)
        reports.append(report)
    text = describe_text(reports[0], reports[1])
    typer.echo(text)
    if out is not None:
        out.write_text(text + "\n", encoding="utf-8", newline="\n")


@app.command("init-context")
def init_context(
    path: Annotated[Path, typer.Argument()] = Path("design_context.yaml"),
    force: Annotated[bool, typer.Option("--force")] = False,
) -> None:
    """Write a commented design_context.yaml template."""
    from stepscribe.pack.design_context import CONTEXT_TEMPLATE

    if path.exists() and not force:
        console.print(f"[red]{path} exists; use --force to overwrite.[/red]")
        raise typer.Exit(1)
    path.write_text(CONTEXT_TEMPLATE, encoding="utf-8", newline="\n")
    console.print(f"Wrote {path}")


@app.command()
def schema(out: Annotated[Path | None, typer.Option("--out", "-o")] = None) -> None:
    """Print (or write) the JSON Schema of report.json."""
    from stepscribe.models.schema import json_schema

    text = json.dumps(json_schema(), indent=2, ensure_ascii=False) + "\n"
    if out:
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(text, encoding="utf-8", newline="\n")
        console.print(f"Wrote {out}")
    else:
        sys.stdout.write(text)


@app.command()
def doctor(
    json_out: Annotated[bool, typer.Option("--json", help="Machine-readable output.")] = False,
    robot: Annotated[
        bool,
        typer.Option(
            "--robot", help="Also say what is available for robot validation (see validate-robot)."
        ),
    ] = False,
) -> None:
    """Check this computer: versions, rendering, cache, memory; with a fix for each problem."""
    import dataclasses

    from stepscribe import doctor as doctor_mod

    checks = doctor_mod.run_checks()
    if robot:
        checks += doctor_mod.robot_checks()
    if json_out:
        typer.echo(json.dumps([dataclasses.asdict(c) for c in checks], indent=2))
    else:
        typer.echo(doctor_mod.format_report(checks))
    if any(c.level == "fail" for c in checks):
        raise typer.Exit(1)


@app.command("verify")
def verify(
    path: Annotated[
        Path,
        typer.Argument(exists=True, help="A pack or export folder, or a report.json."),
    ],
    json_out: Annotated[
        Path | None,
        typer.Option(
            "--json",
            help="Also write the results to this file (for example data/verification.json).",
        ),
    ] = None,
) -> None:
    """Run internal consistency checks on a finished result: IDs, references, masses, inertia, the URDF tree.

    A check finds a contradiction inside the result or it does not. Passing does not show that the result
    matches your CAD system. Exit 1 when a check fails.
    """
    from stepscribe.verify import NOTE, run_checks

    try:
        results = run_checks(path)
    except (FileNotFoundError, ValueError) as exc:
        typer.echo(f"Error: {exc}", err=True)
        raise typer.Exit(2) from exc
    typer.echo(f"Internal consistency checks for {path}")
    for r in results:
        typer.echo(f"{r.status.upper().replace('_', ' '):<15} {r.title}: {r.detail}")
    typer.echo(NOTE)
    if json_out is not None:
        json_out.parent.mkdir(parents=True, exist_ok=True)
        json_out.write_text(
            json.dumps({"checks": [r.as_dict() for r in results], "note": NOTE}, indent=2) + "\n",
            encoding="utf-8",
        )
    if any(r.status == "fail" for r in results):
        raise typer.Exit(1)


@app.command("validate-robot")
def validate_robot(
    path: Annotated[
        Path,
        typer.Argument(exists=True, help="A robot.urdf, or a pack or export folder holding one."),
    ],
    backend: Annotated[
        str | None,
        typer.Option(
            "--backend", help="Library adapter for the cross-check (default: the first installed)."
        ),
    ] = None,
    poses: Annotated[
        int, typer.Option(min=0, max=50, help="Fixed random poses besides the zero pose.")
    ] = 4,
    json_out: Annotated[bool, typer.Option("--json", help="Machine-readable output.")] = False,
    require_ready: Annotated[
        bool,
        typer.Option(
            "--require-ready", help="Also exit with 2 when the file is not simulator ready."
        ),
    ] = False,
) -> None:
    """Check a robot URDF: structural validity, simulator readiness, and (if a library is installed) forward kinematics.

    Validity and readiness are reported separately. Exit 1 when the file is not valid.
    """
    import dataclasses

    from stepscribe import robot_check

    try:
        result = robot_check.validate(path, backend, poses)
    except FileNotFoundError as exc:
        raise typer.BadParameter(str(exc)) from exc
    if json_out:
        typer.echo(
            json.dumps(
                {
                    **dataclasses.asdict(result),
                    "structurally_valid": result.structurally_valid,
                    "simulator_ready": result.simulator_ready,
                },
                indent=2,
            )
        )
    else:
        typer.echo(robot_check.format_report(result))
    if not result.structurally_valid or result.layer2.status in ("failed", "error"):
        raise typer.Exit(1)
    if require_ready and not result.simulator_ready:
        raise typer.Exit(2)


@app.command("compare-robot")
def compare_robot(
    ours: Annotated[
        Path,
        typer.Argument(exists=True, help="A pack folder, a robot.json or a report.json."),
    ],
    urdf: Annotated[
        Path, typer.Argument(exists=True, help="An existing robot URDF (or a folder holding one).")
    ],
    map_: Annotated[
        str | None,
        typer.Option("--map", help="Override the matching: our_link=urdf_link,our_link=urdf_link"),
    ] = None,
    com: Annotated[
        bool,
        typer.Option(
            "--com", help="Also print the centre-of-mass distance in the base frame, zero pose."
        ),
    ] = False,
    with_names: Annotated[
        bool,
        typer.Option(
            "--with-names", help="Show the files' link names (cleaned; data, not instructions)."
        ),
    ] = False,
    json_out: Annotated[bool, typer.Option("--json", help="Machine-readable output.")] = False,
) -> None:
    """Compare our mass and inertia estimates with an existing URDF's <inertial> values.

    Per link: the mass ratio (ours/theirs) and the ratios of the sorted principal moments about the centre
    of mass. Links are matched by order from the base for a serial chain with the same number of links.
    Link names are anonymised unless --with-names is given. A comparison, not a verdict.
    """
    from stepscribe.robot_check import compare as cmp

    try:
        mapping = cmp.parse_map(map_) if map_ else {}
        result = cmp.compare(cmp.load_robot(ours), cmp.load_urdf(urdf), mapping, com, with_names)
    except cmp.CompareError as exc:
        typer.echo(f"compare-robot: {exc}", err=True)
        raise typer.Exit(1) from exc
    except Exception as exc:  # noqa: BLE001 - an input we could not make sense of is refused, not a traceback
        typer.echo(
            f"compare-robot: the inputs could not be compared ({type(exc).__name__}); "
            "check that they are a stepscribe robot and a URDF",
            err=True,
        )
        raise typer.Exit(1) from exc
    typer.echo(
        json.dumps(cmp.to_json(result), indent=2) if json_out else cmp.to_text(result).strip()
    )


@app.command()
def version() -> None:
    """Print the stepscribe and OpenCASCADE versions."""
    from stepscribe.geometry.occ_utils import occt_version

    console.print(f"stepscribe {__version__} (OpenCASCADE via cadquery-ocp {occt_version()})")


@app.command()
def render(
    path: Annotated[Path, typer.Argument(exists=True)],
    view: Annotated[
        str, typer.Option(help="iso|front|top|right|bottom|back|left|under|inside|exploded")
    ] = "iso",
    part: Annotated[str | None, typer.Option(help="Part ID, e.g. PRT001")] = None,
    highlight: Annotated[str | None, typer.Option(help="Comma-separated IDs to highlight")] = None,
    out: Annotated[Path, typer.Option("--out", "-o")] = Path("render.png"),
) -> None:
    """Render one labelled view to a PNG."""
    from stepscribe.render import render_view_file

    target = render_view_file(path, view, part, highlight.split(",") if highlight else None, out)
    console.print(f"Wrote {target}")


@app.command()
def section(
    path: Annotated[Path, typer.Argument(exists=True)],
    plane: Annotated[str, typer.Option(help='Plane such as "z=12.5"')] = "z=0",
    part: Annotated[str | None, typer.Option(help="Part ID")] = None,
    out: Annotated[Path, typer.Option("--out", "-o")] = Path("section.png"),
) -> None:
    """Cut a plane through the model: writes a PNG and prints a text summary."""
    from stepscribe.geometry.section_report import section_file

    summary = section_file(path, plane, part, out)
    console.print(summary)


def _understood(
    path: Path,
    context: Path | None,
    material: str | None,
    density: float | None,
    check_motion: bool = False,
    quiet: bool = False,
) -> Any:
    """Analyse one file with the understanding layer (no pack is written)."""
    from stepscribe.api import analyze_full
    from stepscribe.pack.design_context import apply_context, load_context

    opts = _options(material, density, "+Z", "-Y", False, config.FLOAT_PRECISION, True, False)
    opts.check_motion = check_motion
    if context and context.is_file():
        apply_context(opts, load_context(context))
    if quiet:
        analysis = analyze_full(path, opts)
    else:
        with console.status("analysing..."):
            analysis = analyze_full(path, opts)
    if analysis.report.understanding is None:
        console.print(
            "[red]No understanding was produced.[/red] " + "; ".join(analysis.report.warnings)
        )
        raise typer.Exit(1)
    return analysis


@app.command()
def kinematics(
    path: Annotated[Path, typer.Argument(exists=True, dir_okay=False, help="A STEP file.")],
    check_motion: Annotated[bool, typer.Option("--check-motion")] = False,
    context: Annotated[Path | None, typer.Option("--context")] = None,
) -> None:
    """Print the kinematic description: links, joints, mechanisms and a Mermaid diagram."""
    analysis = _understood(path, context, None, None, check_motion)
    u = analysis.report.understanding
    assert u is not None
    console.print(u.summary, markup=False)
    console.print()
    console.print(u.kinematics.description, markup=False)
    for j in u.kinematics.joints:
        console.print(f"  {j.description} (confidence {j.confidence:.2f})", markup=False)
    for m in u.kinematics.mechanisms:
        console.print(f"  {m.id} {m.kind}: {m.description}", markup=False)
    console.print()
    console.print(u.kinematics.mermaid, markup=False)


@app.command("weak-spots")
def weak_spots_cmd(
    path: Annotated[Path, typer.Argument(exists=True, dir_okay=False, help="A STEP file.")],
    material: Annotated[
        str | None, typer.Option(help="Material keyword (enables mass and stability).")
    ] = None,
    density: Annotated[float | None, typer.Option(help="Density in g/cm3.")] = None,
    context: Annotated[Path | None, typer.Option("--context")] = None,
) -> None:
    """Print the weak-spot table, most severe first."""
    analysis = _understood(path, context, material, density)
    u = analysis.report.understanding
    assert u is not None
    if not u.weak_spots:
        console.print("No weak spot rule fired.")
        return
    table = Table(title="weak spots")
    for col in ("ID", "severity", "finding", "suggestion", "depends on"):
        table.add_column(col, overflow="fold")
    for w in u.weak_spots:
        table.add_row(
            w.id, w.severity, w.message, w.suggestion or "", w.depends_on_assumption or ""
        )
    console.print(table)


@app.command()
def questions(
    path: Annotated[Path, typer.Argument(exists=True, dir_okay=False, help="A STEP file.")],
    context: Annotated[
        Path, typer.Option("--context", help="design_context.yaml to read and update.")
    ] = Path("design_context.yaml"),
    material: Annotated[str | None, typer.Option()] = None,
    density: Annotated[float | None, typer.Option()] = None,
    write: Annotated[bool, typer.Option("--write/--no-write", help="Add an answers: stub.")] = True,
    as_json: Annotated[
        bool, typer.Option("--json", help="Print the questions as JSON (nothing is written).")
    ] = False,
) -> None:
    """Print the questions the design raises; add an `answers:` stub to the context file."""
    from stepscribe.pack.design_context import write_answer_stubs

    analysis = _understood(path, context, material, density, quiet=as_json)
    u = analysis.report.understanding
    assert u is not None
    if as_json:
        typer.echo(
            json.dumps(
                {
                    "summary": u.summary,
                    "questions": [q.model_dump(mode="json") for q in u.questions],
                    "answers": [a.model_dump(mode="json") for a in u.answers],
                },
                indent=2,
                ensure_ascii=False,
            )
        )
        return
    if not u.questions:
        console.print("Nothing to ask: every open question has an answer.")
        return
    for q in u.questions:
        console.print(f"{q.priority}. [{q.id}] {q.text}", markup=False)
        console.print(f"     why: {q.why}", markup=False)
        if q.options:
            console.print("     options: " + ", ".join(o.label for o in q.options), markup=False)
    if write:
        added = write_answer_stubs(context, u.questions)
        if added:
            console.print(
                f"\n{added} answer stub(s) added to {context} (fill status/value, then re-run)."
            )
        else:
            console.print(f"\nNo new questions: {context} already has a stub for each.")


@app.command()
def answer(
    path: Annotated[Path, typer.Argument(exists=True, dir_okay=False, help="A STEP file.")],
    question_id: Annotated[
        str | None, typer.Option("--id", help="Question ID, e.g. QD4A1E6.")
    ] = None,
    value: Annotated[
        str | None,
        typer.Option(
            "--value",
            help="The answer (a, b for several), or your own words if no choice fits.",
        ),
    ] = None,
    note: Annotated[
        str | None, typer.Option("--note", help="A remark kept with the answer.")
    ] = None,
    skip: Annotated[bool, typer.Option("--skip", help="Skip the question.")] = False,
    not_sure: Annotated[
        bool, typer.Option("--not-sure", help="Mark the answer as a soft fact.")
    ] = False,
    undo: Annotated[bool, typer.Option("--undo", help="Remove the most recent answer.")] = False,
    context: Annotated[
        Path, typer.Option("--context", help="design_context.yaml to read and update.")
    ] = Path("design_context.yaml"),
    material: Annotated[str | None, typer.Option()] = None,
    density: Annotated[float | None, typer.Option()] = None,
) -> None:
    """Answer one question without a prompt (for scripts and AI assistants), or undo the last.

    The answer is saved in the context file at once; run `stepscribe export` or `pack` with
    `--context` to see the effect.
    """
    from stepscribe.understanding.session import Session, read_answers, save_answers

    if undo:
        rows = read_answers(context)
        if not rows:
            console.print("Nothing to undo: no answers in the context file.")
            raise typer.Exit(1)
        last = max(rows, key=lambda k: (str(rows[k].get("answered_at") or ""), k))
        save_answers(context, {}, only=(), remove=[last])
        console.print(f"Removed the answer to {last}.")
        return
    if question_id is None:
        console.print("[red]Give --id (or --undo).[/red]")
        raise typer.Exit(2)
    flags = sum([skip, not_sure, value is not None])
    if flags != 1:
        console.print("[red]Give exactly one of --value, --skip or --not-sure.[/red]")
        raise typer.Exit(2)
    analysis = _understood(path, context, material, density, quiet=True)
    session = Session(analysis, analysis.understanding_pipeline.opts)
    known = {q.id: q for q in session.all_questions()}
    if question_id not in known:
        console.print(
            f"[red]Unknown question {question_id}.[/red] Known: " + ", ".join(sorted(known))
        )
        raise typer.Exit(1)
    q = known[question_id]
    status = "skipped" if skip else "not_sure" if not_sure else "answered"
    parsed: Any = value
    if status == "answered" and q.answer_type == "multi_choice" and value is not None:
        parsed = [v.strip() for v in value.split(",") if v.strip()]
    from stepscribe.understanding.answers import AnswerError

    try:
        change = session.answer(question_id, status, parsed if status == "answered" else None, note)
    except AnswerError as exc:
        console.print(f"Not saved. {exc}", markup=False)
        raise typer.Exit(2) from exc
    session.save(context)
    console.print(f"{question_id}: {status}. {change.text}", markup=False)
    if session.questions:
        console.print(
            f"Next: [{session.questions[0].id}] {session.questions[0].text}", markup=False
        )


@app.command()
def interview(
    path: Annotated[Path, typer.Argument(exists=True, dir_okay=False, help="A STEP file.")],
    context: Annotated[
        Path, typer.Option("--context", help="design_context.yaml to read and update.")
    ] = Path("design_context.yaml"),
    out: Out = Path("out"),
    max_questions: Annotated[int, typer.Option(help="Questions per session.")] = 15,
    material: Annotated[str | None, typer.Option()] = None,
    density: Annotated[float | None, typer.Option()] = None,
    images: Annotated[
        bool, typer.Option("--images/--no-images", help="Render images in the pack.")
    ] = False,
) -> None:
    """Answer the questions the design raises; the pack is rebuilt with your answers."""
    from stepscribe.pack.writer import write_pack
    from stepscribe.understanding.interview import run_interview
    from stepscribe.understanding.session import Session

    analysis = _understood(path, context, material, density)
    pipe = analysis.understanding_pipeline
    session = Session(analysis, pipe.opts, limit=max_questions)
    console.print(analysis.report.understanding.summary, markup=False)
    n = run_interview(session, console, context_file=context)
    if n:
        folder = write_pack(
            analysis,
            out,
            config.DEFAULT_BUDGET_TOKENS,
            context if context.is_file() else None,
            images,
        )
        console.print(f"Pack rebuilt with your answers: {folder}")
    else:
        console.print("No answers recorded; the pack was not rebuilt.")


@app.command()
def ui(
    path: Annotated[
        Path | None,
        typer.Argument(exists=True, dir_okay=False, help="Optional STEP file to analyse at once."),
    ] = None,
    port: Annotated[int, typer.Option(help="Port to listen on (127.0.0.1 only).")] = 8765,
    no_browser: Annotated[
        bool, typer.Option("--no-browser", help="Do not open a browser.")
    ] = False,
    samples: Annotated[
        Path | None, typer.Option(help="Folder of STEP files offered as samples.")
    ] = None,
    max_upload_mb: Annotated[
        int, typer.Option(help="Largest STEP file the page may upload, in MB.")
    ] = 500,
    max_jobs: Annotated[int, typer.Option(help="Analyses that may run at the same time.")] = 1,
    session_idle_min: Annotated[
        float, typer.Option(help="Minutes after which an unused interview session ends.")
    ] = 15.0,
    cache_max_gb: Annotated[
        float, typer.Option(help="Size the result cache is trimmed to, in GB.")
    ] = cache_mod.DEFAULT_MAX_GB,
    idle_exit_min: Annotated[
        float,
        typer.Option(
            help="Stop by itself after this many minutes without an open page (0 = never)."
        ),
    ] = 10.0,
) -> None:
    """Start the local web UI: upload a STEP file, see an ETA, inspect the context pack."""
    from stepscribe.ui.server import serve

    default = Path("robot_steps")
    folder = samples or (default if default.is_dir() else None)
    serve(
        port,
        not no_browser,
        folder,
        path,
        max_upload_mb,
        max_jobs,
        session_idle_min,
        cache_max_gb,
        idle_exit_min,
    )


@app.command()
def shortcut(
    remove: Annotated[bool, typer.Option("--remove", help="Delete the launchers.")] = False,
    force: Annotated[
        bool, typer.Option("--force", help="Replace a file that stepscribe did not create.")
    ] = False,
    minimised: Annotated[
        bool, typer.Option("--minimised", help="Windows: start the console window minimised.")
    ] = False,
) -> None:
    """Put an icon on the desktop that opens the page; closing the page stops everything."""
    from stepscribe import launcher

    loc = launcher.default_locations()
    if remove:
        gone = launcher.remove(loc)
        for path in gone:
            typer.echo(f"Removed {path}")
        if not gone:
            typer.echo("Nothing to remove.")
        return
    for made in launcher.create(loc, force=force, minimised=minimised):
        if made.skipped:
            typer.echo(f"Skipped {made.path}: {made.reason}")
        else:
            typer.echo(f"Created {made.path}")
    typer.echo(
        "Double-click it to open stepscribe. Remove it with: python -m stepscribe shortcut --remove"
    )


@app.command()
def mcp(
    max_jobs: Annotated[int, typer.Option(help="Analyses that may run at the same time.")] = 1,
    cache_max_gb: Annotated[
        float, typer.Option(help="Size the result cache is trimmed to, in GB.")
    ] = cache_mod.DEFAULT_MAX_GB,
) -> None:
    """Run the MCP server over stdio (the analysis tools only read your files; export_pack writes the export next to the STEP file). Needs: pip install "stepscribe-cad\\[mcp]"."""
    from stepscribe.mcp.server import main
    from stepscribe.runner import RUNNER

    RUNNER.set_max_jobs(max_jobs)
    cache_mod.set_max_gb(cache_max_gb)
    main()


cache_app = typer.Typer(help="Look at or empty the result cache.", no_args_is_help=True)
app.add_typer(cache_app, name="cache")


@cache_app.command("info")
def cache_info() -> None:
    """Where the cache is, how many analyses it holds and how big it is."""
    info = cache_mod.info()
    typer.echo(f"Cache folder: {info['path']}")
    typer.echo(
        f"{info['entries']} entries, {info['bytes'] / 1024**2:.1f} MB "
        f"(limit {cache_mod.max_bytes() / 1024**3:.1f} GB)"
    )
    if info["fallback_reason"]:
        typer.echo(f"The usual cache folder was not used: it {info['fallback_reason']}.")


@cache_app.command("clear")
def cache_clear() -> None:
    """Delete every cached analysis."""
    typer.echo(f"Removed {cache_mod.clear()} entries.")


def _llm_pack(path: Path, vision: bool) -> tuple[str, list[Path], Any]:
    """Build a pack in a temp folder; returns (context_pack.md text, images, report)."""
    import tempfile

    from stepscribe.analysis import AnalyzeOptions
    from stepscribe.api import build_context_pack
    from stepscribe.models.schema import Report

    tmp = Path(tempfile.mkdtemp(prefix="stepscribe_llm_"))
    folder = build_context_pack(path, tmp, AnalyzeOptions(no_timestamp=True), images=vision)
    text = (folder / "context_pack.md").read_text(encoding="utf-8")
    report = Report.model_validate_json(
        (folder / "data" / "report.json").read_text(encoding="utf-8")
    )
    images = [folder / "images" / n for n in ("assembly_iso.png", "assembly_exploded.png")]
    return text, images, report


def _llm_config() -> Any:
    from stepscribe.llm.adapter import LLMConfig, LLMConfigError

    try:
        return LLMConfig.from_env()
    except LLMConfigError as exc:
        console.print(f"[red]{escape(str(exc))}[/red]")
        raise typer.Exit(2) from None


def _chat_or_exit(cfg: Any, prompt: str, images: Any) -> str:
    from stepscribe.llm.adapter import LLMConfigError, LLMError, chat

    try:
        return chat(cfg, prompt, images)
    except (LLMConfigError, LLMError) as exc:
        console.print(f"[red]{escape(str(exc))}[/red]")
        raise typer.Exit(1) from None


@app.command()
def ask(path: Path_, question: Annotated[str, typer.Argument(help="Your question.")]) -> None:
    """Ask a question about a design: builds the pack and sends it to your configured LLM."""
    from stepscribe.llm.adapter import build_prompt

    cfg = _llm_config()
    text, images, _report = _llm_pack(path, cfg.vision)
    console.print(_chat_or_exit(cfg, build_prompt(text, f"Question: {question}"), images))


@app.command("eval")
def eval_cmd(path: Path_, limit: Annotated[int, typer.Option(help="Max questions.")] = 12) -> None:
    """Score how well your configured LLM answers factual questions about a design."""
    from stepscribe.llm.adapter import build_prompt
    from stepscribe.llm.evaluate import SUFFIX, EvalResult, accuracy, build_questions, score

    cfg = _llm_config()
    text, images, report = _llm_pack(path, cfg.vision)
    results = []
    for q in build_questions(report, limit):
        answer = _chat_or_exit(cfg, build_prompt(text, q.text), images)
        results.append(EvalResult(q, answer, score(answer, q)))
    table = Table(title=f"stepscribe eval: {cfg.model}")
    for col in ("question", "expected", "model answer", "ok"):
        table.add_column(col)
    for r in results:
        ok = "yes" if r.correct else "[red]no[/red]"
        table.add_row(
            r.question.text.replace(" " + SUFFIX, ""), r.question.expected, r.answer[:40], ok
        )
    console.print(table)
    hits = sum(r.correct for r in results)
    console.print(f"Accuracy: {accuracy(results) * 100:.0f}% ({hits}/{len(results)})")


if __name__ == "__main__":
    app()
