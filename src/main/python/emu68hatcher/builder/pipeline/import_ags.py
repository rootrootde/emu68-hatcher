"""Stage small additions for the AGS portable launcher."""

from __future__ import annotations

import hashlib
import tempfile
import time
from collections import defaultdict
from dataclasses import replace
from pathlib import Path

from emu68hatcher.builder.ags_profiles import get_profile
from emu68hatcher.builder.ags_source import validate_source_identity
from emu68hatcher.builder.errors import BuildError
from emu68hatcher.builder.staging.files import resolve_staging_path
from emu68hatcher.builder.state import BuildStage
from emu68hatcher.config.display_models import WorkbenchScreenMode


def stage_import_ags(workflow, image):
    workflow._update_state(BuildStage.IMPORT_AGS, 0.0)
    plan = image.workspace.validated.ags_plan
    if plan is None:
        workflow._update_state(progress=100.0)
        return image
    from emu68hatcher.builder.ags_display import prepare_ags_display
    from emu68hatcher.builder.ags_scripts import prepare_ags_launcher

    started = time.monotonic()
    profile = get_profile(plan.inventory.profile)
    validate_source_identity(plan.inventory)
    staging = image.workspace.staging_dir
    boot = resolve_staging_path(staging, workflow.config.boot_device)
    from emu68hatcher.builder.ags_source import run_hst_to_file

    with tempfile.TemporaryDirectory(prefix="ags-portable-") as temporary:
        for name in ("Ex", "kgiconload", "WBLoad", "WBRun"):
            destination = resolve_staging_path(boot, f"C/{name}")
            if destination.is_file():
                continue
            source = (
                f"{plan.inventory.source_path.as_posix()}/rdb/{plan.inventory.whdload.index}"
                f"/{profile.os_dir}/C/{name}"
            )
            destination.parent.mkdir(parents=True, exist_ok=True)
            run_hst_to_file(
                ["fs", "copy", source, str(destination.parent), "--uaemetadata", "UaeFsDb"],
                Path(temporary) / f"helper-{name}.log",
                workflow.is_cancelled,
            )
            if not resolve_staging_path(boot, f"C/{name}").is_file():
                raise BuildError(f"AGS source is missing helper {name}")
    launcher = prepare_ags_launcher(plan, boot, cancel_check=workflow.is_cancelled)
    rtg = workflow.config.display.workbench_mode != WorkbenchScreenMode.NATIVE
    workflow._milestone("Configuring AGS for VideoCore RTG" if rtg else "Keeping AGS native modes")
    display_files = prepare_ags_display(plan, staging, rtg=rtg, cancel_check=workflow.is_cancelled)
    # the WHDLoad copies in the AGS OS C dir and in AGS2 would shadow the one Hatcher
    # installs (wrapper or plain); every launcher is meant to end up at C:WHDLoad
    whd = plan.target("whdload")
    launcher = replace(
        launcher,
        verified_files=launcher.verified_files + display_files,
        staged_files=launcher.staged_files + tuple((d, p) for d, p, _ in display_files),
        removed_files=tuple(
            (whd.device, relative)
            for relative in (
                f"{profile.os_dir}/C/WHDLoad",
                f"{profile.os_dir}/C/WHDLoadCD32",
                "AGS2/WHDLoad",
            )
        ),
    )
    validate_source_identity(plan.inventory)
    workflow._update_state(progress=100.0)
    workflow._milestone(f"AGS portable launcher prepared in {time.monotonic() - started:.2f}s")
    return replace(image, ags_launcher=launcher)


def verify_ags_staging(workflow, image) -> None:
    plan = image.workspace.validated.ags_plan
    if plan is None:
        return
    launcher = image.ags_launcher
    if launcher is None:
        raise BuildError("AGS portable launcher preparation is missing")
    staged_files = set(launcher.staged_files)
    for device, relative, digest in launcher.verified_files:
        workflow._check_cancelled()
        if (device, relative) not in staged_files:
            continue
        device = workflow.config.boot_device if device == "__boot__" else device
        path = resolve_staging_path(image.workspace.staging_dir, f"{device}/{relative}")
        if not path.is_file() or hashlib.sha256(path.read_bytes()).hexdigest() != digest:
            raise BuildError(f"AGS staged portable file differs: {device}:{relative}")
    boot = resolve_staging_path(image.workspace.staging_dir, workflow.config.boot_device)
    for relative in ("C/WHDLoad", "C/IconX", "S/WHDLoad.prefs"):
        if not resolve_staging_path(boot, relative).is_file():
            raise BuildError(f"AGS requires {relative} in the staged Workbench")


def remove_ags_files(workflow, image) -> None:
    plan = image.workspace.validated.ags_plan
    if plan is None or not image.ags_launcher.removed_files:
        return
    from emu68hatcher.builder.host.hst_commands import HSTCommand, HSTCommandLine, hst_path
    from emu68hatcher.builder.host.hst_runner import HSTRunner
    from emu68hatcher.builder.pipeline.finalize import _build_device_map

    runner = HSTRunner(cancel_check=workflow.is_cancelled)
    mapping = _build_device_map(workflow)
    with tempfile.TemporaryDirectory(prefix="ags-remove-") as temporary:
        for number, (device, relative) in enumerate(image.ags_launcher.removed_files):
            workflow._check_cancelled()
            source = hst_path(
                image.image_path, "mbr", mapping[device], "rdb", device, *relative.split("/")
            )
            # a source image without the file is fine; the copy below decides
            deleted = runner.run_command(
                HSTCommandLine(HSTCommand.FS_DELETE, [source]), elevation=workflow.state.elevation
            )
            destination = Path(temporary) / str(number)
            destination.mkdir()
            runner.run_command(
                HSTCommandLine(
                    HSTCommand.FS_COPY, [source, str(destination), "--uaemetadata", "None"]
                ),
                elevation=workflow.state.elevation,
            )
            if resolve_staging_path(destination, Path(relative).name).is_file():
                raise BuildError(f"AGS file could not be removed: {device}:{relative}")
            state = "Removed" if deleted.success else "Not present on the AGS partition:"
            workflow.logger.info(f"{state} {device}:{relative}")


def verify_ags_target(workflow, image) -> None:
    plan = image.workspace.validated.ags_plan
    if plan is None:
        return
    from emu68hatcher.builder.ags_blocks import verify_target_partitions
    from emu68hatcher.builder.host.hst_commands import HSTCommand, HSTCommandLine, hst_path
    from emu68hatcher.builder.host.hst_runner import HSTRunner
    from emu68hatcher.builder.pipeline.finalize import _build_device_map

    runner = HSTRunner(cancel_check=workflow.is_cancelled)
    verify_target_partitions(workflow, runner, plan, image.image_path)
    mapping = _build_device_map(workflow)
    batches = defaultdict(list)
    for device, relative, digest in image.ags_launcher.verified_files:
        # read the theme configs together instead of starting HST once per theme.
        pattern = (
            "AGS2/Themes/*.conf"
            if Path(relative).parent.as_posix().casefold() == "ags2/themes"
            else relative
        )
        batches[device, pattern].append((relative, digest))
    with tempfile.TemporaryDirectory(prefix="ags-verify-") as temporary:
        for number, ((device, pattern), files) in enumerate(batches.items()):
            workflow._check_cancelled()
            device = workflow.config.boot_device if device == "__boot__" else device
            destination = Path(temporary) / str(number)
            destination.mkdir()
            source = hst_path(
                image.image_path, "mbr", mapping[device], "rdb", device, *pattern.split("/")
            )
            result = runner.run_command(
                HSTCommandLine(
                    HSTCommand.FS_COPY, [source, str(destination), "--uaemetadata", "None"]
                ),
                elevation=workflow.state.elevation,
            )
            for relative, digest in files:
                workflow._check_cancelled()
                copied = resolve_staging_path(destination, Path(relative).name)
                if (
                    not result.success
                    or not copied.is_file()
                    or hashlib.sha256(copied.read_bytes()).hexdigest() != digest
                ):
                    raise BuildError(f"AGS target portable file differs: {device}:{relative}")
