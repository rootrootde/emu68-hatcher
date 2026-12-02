"""download and workspace setup stages"""

from __future__ import annotations

from dataclasses import replace
from pathlib import Path
from typing import TYPE_CHECKING

from emu68hatcher.builder.errors import BuildError
from emu68hatcher.builder.host.download_catalog import (
    get_emu68_boot_files,
    get_fs_handler_download,
    get_package_downloads,
)
from emu68hatcher.builder.host.downloads import DownloadItem, DownloadManager, DownloadResult
from emu68hatcher.builder.staging.files import prepare_staging_directory
from emu68hatcher.builder.state import (
    BuildStage,
    DownloadedArtifacts,
    ValidatedInputs,
    Workspace,
)
from emu68hatcher.config.defaults import EMU68_BOOT_PARTITION_NAME
from emu68hatcher.config.partition_models import Filesystem
from emu68hatcher.utils.paths import ensure_dir, make_temp_workdir

if TYPE_CHECKING:
    from emu68hatcher.builder.workflow import BuildWorkflow
    from emu68hatcher.data.package_resolver import Resolution


def stage_setup_workspace(workflow: BuildWorkflow, validated: ValidatedInputs) -> Workspace:
    """set up working directories"""
    workflow._update_state(BuildStage.SETUP_WORKSPACE, 0.0)
    workflow._milestone("Setting up workspace")

    work_dir = make_temp_workdir()
    workflow.work_dir = work_dir
    staging_dir = ensure_dir(work_dir / "staging")
    downloads_dir = ensure_dir(work_dir / "downloads")
    extracted_dir = ensure_dir(work_dir / "extracted")
    workbench_dir = ensure_dir(work_dir / "workbench")

    devices = [EMU68_BOOT_PARTITION_NAME]
    boot_device = None
    if workflow.config.partitions:
        devices.extend(p.device for p in workflow.config.partitions.iter_amiga_partitions())
        boot_device = workflow.config.partitions.bootable_device

    prepare_staging_directory(staging_dir, devices, boot_device=boot_device)

    workflow._update_state(progress=100.0)
    workflow._milestone("Workspace ready")
    return Workspace(
        validated=validated,
        work_dir=work_dir,
        staging_dir=staging_dir,
        downloads_dir=downloads_dir,
        extracted_dir=extracted_dir,
        workbench_dir=workbench_dir,
    )


# filesystem -> (tools.yaml entry, handler path inside the archive, display name)
_FS_HANDLERS = {
    Filesystem.PFS3: ("pfs3aio", "pfs3aio", "PFS3AIO"),
    Filesystem.SFS: ("sfs", "AmigaOS3.x/L/SmartFilesystem", "SmartFilesystem"),
}


def _download_fs_handlers(
    workflow: BuildWorkflow,
    manager: DownloadManager,
    artifacts: DownloadedArtifacts,
) -> dict[Filesystem, Path]:
    handlers: dict[Filesystem, Path] = {}
    partitions = workflow.config.partitions
    if not partitions:
        return handlers
    used = {part.filesystem for part in partitions.iter_amiga_partitions()}

    for filesystem, (tool, extract_file, label) in _FS_HANDLERS.items():
        if filesystem not in used:
            continue
        workflow._update_state(progress=2.0)
        workflow._milestone(f"Downloading {label} filesystem handler")
        item = get_fs_handler_download(tool, extract_file)
        if item is None:
            raise BuildError(f"{label} not found in startup files configuration")

        artifacts.required_artifacts.add(item.name)
        result = manager.download(item)
        if not (result.success and result.extracted_path):
            workflow._check_cancelled()
            raise BuildError(f"Failed to download {label} filesystem handler: {result.error}")
        handler = result.extracted_path
        # 68k hunk header; also rejects the PPC build shipped in the same archive
        magic = b""
        if handler.is_file():
            with handler.open("rb") as fh:
                magic = fh.read(4)
        if magic != b"\x00\x00\x03\xf3":
            raise BuildError(
                f"{item.filename} has no 68k {label} handler at {extract_file}. "
                f"Delete {result.path} so it is downloaded again, "
                "or pick another filesystem in the Partitions tab."
            )
        artifacts.downloaded_files[item.name] = result.path
        artifacts.extracted_paths[item.name] = handler
        workflow.logger.info(f"{label} handler ready: {handler}")
        handlers[filesystem] = handler
    return handlers


def _download_boot_files(
    workflow: BuildWorkflow,
    manager: DownloadManager,
    artifacts: DownloadedArtifacts,
) -> None:
    workflow._update_state(progress=5.0)
    workflow._milestone(f"Downloading Emu68 {workflow.config.emu68_version.value} boot files")
    items = get_emu68_boot_files(version=workflow.config.emu68_version.value)
    if not items:
        raise BuildError(
            f"No boot files are defined for Emu68 {workflow.config.emu68_version.value}"
        )
    workflow.logger.info(f"Downloading {len(items)} Emu68 boot file variant(s) from GitHub...")
    for item in items:
        artifacts.required_artifacts.add(item.name)
        artifacts.required_boot_artifacts.add(item.name)
        result = manager.download(item)
        if not result.success:
            workflow._check_cancelled()
            raise BuildError(f"Failed to download required {item.name}: {result.error}")
        artifacts.downloaded_files[item.name] = result.path
        if result.extracted_path:
            artifacts.extracted_paths[item.name] = result.extracted_path
        workflow.logger.info(f"Downloaded Emu68 variant: {item.name} -> {result.path}")


def _failure_kind(failures: list[str]) -> str:
    detail = " ".join(failures).lower()
    if "hash mismatch" in detail:
        return "hash mismatch"
    if any(token in detail for token in ("getaddrinfo", "name or service", "nodename nor")):
        return "DNS lookup failed"
    if "not yet valid" in detail or "has expired" in detail:
        return "TLS certificate not yet valid / expired"
    if "certificate" in detail or "ssl:" in detail:
        return "TLS handshake failed"
    return "download failed"


def _offer_unverified(
    workflow: BuildWorkflow,
    manager: DownloadManager,
    items: list[DownloadItem],
    results: dict[str, DownloadResult],
    required: set[str],
) -> None:
    """let the user install optional packages whose download no longer matches its checksum"""
    mandatory = {name.lower() for name in required}
    # a failed required package ends the build anyway
    if any(not r.success and name.lower() in mandatory for name, r in results.items()):
        return
    pending = {
        name: result
        for name, result in results.items()
        if not result.success and result.unverified_path and name.lower() not in mandatory
    }
    if not pending or workflow.confirm_unverified is None:
        return
    workflow._check_cancelled()
    accepted = workflow.confirm_unverified([f"{name}: {r.error}" for name, r in pending.items()])
    workflow._check_cancelled()
    if not accepted:
        return
    by_name = {item.name: item for item in items}
    for name, failed in pending.items():
        result = DownloadResult(name=name, success=True, path=failed.unverified_path)
        manager.extract(by_name[name], result)
        if result.success:
            workflow.logger.warning(f"Installing {name} from a file that fails its checksum")
        results[name] = result


def _record_package_results(
    workflow: BuildWorkflow,
    artifacts: DownloadedArtifacts,
    results: dict,
    mandatory_names: set[str],
    unqueued: dict[str, str],
) -> None:
    mandatory = {name.lower() for name in mandatory_names}
    mandatory_failures: list[str] = []
    optional_failures: list[str] = []
    for name, reason in unqueued.items():
        if name.lower() in mandatory:
            mandatory_failures.append(f"{name}: {reason}")
            workflow.logger.error(f"Mandatory package could not be queued: {name}: {reason}")
        else:
            optional_failures.append(f"{name}: {reason}")
            artifacts.skipped_packages.add(name)
            workflow.logger.warning(f"Optional package could not be queued: {name}: {reason}")
    for name, result in results.items():
        if result.success:
            if result.path:
                artifacts.downloaded_files[name] = result.path
            if result.extracted_path:
                artifacts.extracted_paths[name] = result.extracted_path
            workflow.logger.info(f"Downloaded {name}: {result.path}")
        elif name.lower() in mandatory:
            mandatory_failures.append(f"{name}: {result.error}")
            workflow.logger.error(f"Mandatory package failed: {name}: {result.error}")
        else:
            optional_failures.append(f"{name}: {result.error}")
            artifacts.skipped_packages.add(name)
            workflow.logger.warning(f"Optional package failed: {name}: {result.error}")
    if optional_failures:
        names = ", ".join(failure.split(":", 1)[0] for failure in optional_failures)
        workflow.logger.warning(f"{len(optional_failures)} optional package(s) skipped: {names}")
    if mandatory_failures:
        detail = "\n  - ".join(mandatory_failures)
        raise BuildError(f"{_failure_kind(mandatory_failures)}:\n  - {detail}")


def _download_packages(
    workflow: BuildWorkflow,
    workspace: Workspace,
    manager: DownloadManager,
    artifacts: DownloadedArtifacts,
    resolution: Resolution,
    required: set[str],
) -> None:
    package_names = resolution.install_order
    download_names = package_names
    if workspace.validated.picasso96_archive_path is not None:
        download_names = [name for name in package_names if name != "picasso96"]
    artifacts.required_artifacts.update(required)
    workflow.logger.info(f"Total packages to process: {len(package_names)}")
    if not package_names:
        return
    items, unqueued, shared = get_package_downloads(download_names)

    def progress_callback(name: str, current: int, total: int) -> None:
        workflow._check_cancelled()
        workflow._update_state(progress=20 + (current / total) * 80 if total > 0 else 20)
        workflow._log(f"Working on {name}")

    def file_progress(name: str, downloaded: int, total: int) -> None:
        if total > 0:
            workflow._update_state(
                message=(
                    f"Downloading {name} - {downloaded / (1024 * 1024):.1f}/"
                    f"{total / (1024 * 1024):.1f} MB"
                )
            )

    results = {}
    if items:
        workflow.logger.info(f"Downloading {len(items)} packages...")
        results = manager.download_all(
            items,
            progress_callback,
            file_progress=file_progress,
            stop_on=frozenset(name.lower() for name in required),
        )
    _offer_unverified(workflow, manager, items, results, required)
    for name, owner in shared.items():
        if owner in results:
            results[name] = results[owner]
        elif owner in unqueued:
            unqueued[name] = unqueued[owner]
    _record_package_results(workflow, artifacts, results, required, unqueued)
    handled = {name.lower() for name in (*results, *unqueued)}
    for package_name in package_names:
        if package_name.lower() not in handled:
            workflow.logger.info(
                f"Package {package_name} not configured for download (may be local or built-in)"
            )


def _required_selection_packages(
    workflow: BuildWorkflow,
    resolution: Resolution,
) -> set[str]:
    from emu68hatcher.data.package_loader import get_mandatory_packages

    required = {
        p.name
        for p in get_mandatory_packages(
            workflow.config.kickstart.version.value, workflow.config.emu68_version.value
        )
    }
    required.update(resolution.required_by)
    if workflow.config.network_stack is not None:
        required.add(workflow.config.network_stack.value.lower())
    if not required:
        return set()

    from emu68hatcher.data.package_loader import get_package_by_name

    order = resolution.install_order
    providers: dict[str, str] = {}
    for name in order:
        package = get_package_by_name(name)
        if package is None:
            continue
        providers[name] = name
        providers.update({token.lower(): name for token in package.provides})

    pending = list(required)
    while pending:
        name = pending.pop()
        package = get_package_by_name(name)
        if package is None:
            continue
        requirements = package.requires + (
            [package.archive_package] if package.archive_package else []
        )
        for requirement in requirements:
            provider = providers.get(requirement.lower())
            if provider is not None and provider not in required:
                required.add(provider)
                pending.append(provider)
    return required


def stage_download(workflow: BuildWorkflow, workspace: Workspace) -> DownloadedArtifacts:
    """download network resources and record the required inputs."""
    workflow._update_state(BuildStage.DOWNLOAD, 0.0)
    workflow._milestone("Preparing downloads")

    manager = DownloadManager(
        work_dir=workspace.downloads_dir,
        max_retries=5,
        timeout=120.0,
        cancel_callback=workflow.is_cancelled,
    )

    from emu68hatcher.builder.pipeline._selection import get_resolution

    resolution = get_resolution(workflow)
    required = _required_selection_packages(workflow, resolution)
    artifacts = DownloadedArtifacts(workspace=workspace, required_packages=set(required))

    fs_handlers = _download_fs_handlers(workflow, manager, artifacts)
    _download_boot_files(workflow, manager, artifacts)
    _download_packages(workflow, workspace, manager, artifacts, resolution, required)

    workflow._update_state(progress=100.0)
    workflow._milestone(f"Downloaded {len(artifacts.downloaded_files)} items")
    return replace(artifacts, fs_handler_paths=fs_handlers)
