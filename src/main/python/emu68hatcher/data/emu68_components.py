"""Driver components per Emu68 build for Emu68 Manager, locked in reference/emu68_components.json"""

import json
import logging
import tempfile
import zipfile
from pathlib import Path

from emu68hatcher.builder.host.archive import ARCHIVE_EXTENSIONS, ArchiveFormat, detect_format
from emu68hatcher.builder.host.download_catalog import package_download_item
from emu68hatcher.builder.host.downloads import DownloadItem, DownloadManager
from emu68hatcher.data.catalog import load_catalog_source
from emu68hatcher.data.emu68_releases import load_emu68_releases
from emu68hatcher.data.package_schema import Package, SourceType
from emu68hatcher.utils.hashing import calculate_sha256
from emu68hatcher.utils.host_tools import find_7z, run_7z

LOCK_PATH = Path(__file__).parent / "reference" / "emu68_components.json"
LOCK_COMMAND = "scripts/lock-emu68-components.py"
_TARGET_ROOTS = {"c", "libs", "devs"}
_KINDS = {ArchiveFormat.LHA: "lha", ArchiveFormat.ZIP: "zip"}
# release asset role -> (SYS: target, the one component whose file it replaces)
_ASSET_TARGETS = {"emu68_videocore": ("Libs/Picasso96/VideoCore.card", "emu68_core")}
# package_download_item logs "Queued download" at INFO, misleading for a check that fetches nothing
_LOG = logging.getLogger("emu68hatcher.components")
_LOG.setLevel(logging.WARNING)

Planned = list[tuple[dict, DownloadItem]]


def _kind(filename: str) -> str:
    if Path(filename).suffix.lower() not in ARCHIVE_EXTENSIONS:
        return "raw"
    kind = _KINDS.get(detect_format(Path(filename)))
    if kind is None:
        raise ValueError(f"{filename} is neither lha, zip nor a single file")
    return kind


def _archive(package: Package, packages: dict[str, Package]) -> tuple[dict, DownloadItem]:
    owner = packages.get(package.archive_package) if package.archive_package else package
    download = owner.download if owner else None
    if owner is None or owner.archive_package or download is None:
        raise ValueError("has no download of its own or through archive_package")
    if download.source == SourceType.LOCAL or not download.hash:
        raise ValueError(f"{owner.name} is not a remote download pinned by md5")
    if download.source == SourceType.GITHUB and not download.tag:
        raise ValueError(f"{owner.name} needs a tag, its url would come from the GitHub API")
    item, reason = package_download_item(owner, _LOG)
    if item is None:
        raise ValueError(f"{owner.name}: {reason}")
    archive = {
        "url": item.url,
        "filename": item.filename,
        "kind": _kind(item.filename),
        "md5": download.hash.lower(),
    }
    return archive, item


def _plan_build(release, packages: dict[str, Package], known: set[str]) -> Planned:
    assets = {}
    for asset in release.assets:
        if asset.role in _ASSET_TARGETS:
            target, replaces = _ASSET_TARGETS[asset.role]
            assets[target.casefold()] = (asset.role, replaces)
    owners: dict[str, str] = {}
    planned = []
    for name in release.components:
        where = f"{release.id}: component {name}"
        package = packages.get(name)
        if package is None:
            raise ValueError(f"{where} is not a package")
        if not package.matches_emu68(release.compat):
            raise ValueError(f"{where} does not list {release.compat} in emu68_versions")
        if package.relocate or package.scripts or package.menu_entry or package.menu_entries:
            raise ValueError(f"{where} has relocations, scripts or menu entries")
        if not package.install:
            raise ValueError(f"{where} installs no files")
        missing = [r for r in package.requires if r in known and r not in release.components]
        if missing:
            raise ValueError(f"{where} requires {', '.join(missing)}, which the build lacks")
        files = []
        for rule in package.install:
            if (
                rule.recursive
                or "*" in rule.source
                or rule.stack
                or rule.xor_byte is not None
                or rule.patch
            ):
                raise ValueError(f"{where}: {rule.source} is not a plain single-file copy")
            folder = rule.dest.strip("/")
            if folder.split("/")[0].casefold() not in _TARGET_ROOTS:
                raise ValueError(f"{where}: {rule.dest} is not below C/, Libs/ or Devs/")
            target = f"{folder}/{rule.rename or rule.source.rsplit('/', 1)[-1]}"
            if target.casefold() in assets:
                role, replaces = assets[target.casefold()]
                if name != replaces:
                    raise ValueError(f"{where}: {target} is also the {role} release asset")
                # the build's own asset overrides this file, as configure_hardware does on a card
                continue
            if target.casefold() in owners:
                raise ValueError(
                    f"{where}: {target} is also installed by {owners[target.casefold()]}"
                )
            owners[target.casefold()] = name
            files.append({"member": rule.source, "to": target})
        try:
            archive, item = _archive(package, packages)
        except ValueError as error:
            raise ValueError(f"{where}: {error}") from error
        component = {
            "id": name,
            "upstream_version": package.upstream_version,
            "requires": [r for r in package.requires if r in release.components],
            "archive": archive,
            "files": files,
        }
        planned.append((component, item))
    return planned


def plan_components() -> dict[str, Planned]:
    """build id -> components as the package YAMLs describe them; no archive, cache or network"""
    packages = load_catalog_source().packages
    releases = load_emu68_releases().releases
    known = {name for release in releases for name in release.components}
    return {release.id: _plan_build(release, packages, known) for release in releases}


def _stored_names(path: Path, kind: str) -> set[str]:
    if kind == "zip":
        with zipfile.ZipFile(path) as archive:
            return set(archive.namelist())
    seven_z = find_7z()
    if seven_z is None:
        raise ValueError("7z not found, cannot list the lha archive")
    result = run_7z(seven_z, ["l", "-slt", str(path)], timeout=60)
    if result.returncode != 0:
        raise ValueError(f"7z cannot list {path.name}: {result.stderr.strip()}")
    lines = result.stdout.splitlines()
    return {line[7:].replace("\\", "/") for line in lines if line.startswith("Path = ")}


def _fetch(manager: DownloadManager, item: DownloadItem, kind: str) -> tuple[dict, dict]:
    result = manager.download(item)
    if not result.success or result.path is None:
        raise ValueError(f"{item.name}: {result.error or 'download failed'}")
    record = {"size": result.path.stat().st_size, "sha256": calculate_sha256(result.path)}
    if kind == "raw":
        return record, {item.filename: result.path}
    root = result.extracted_path
    stored = _stored_names(result.path, kind)
    files = {}
    for path in root.rglob("*"):
        member = path.relative_to(root).as_posix()
        if path.is_file():
            if member not in stored:
                raise ValueError(
                    f"{item.filename}: extracted {member} is not stored under that name"
                )
            files[member] = path
    return record, files


def lock_components() -> dict:
    """the lock content: every component file hashed out of its md5-verified archive"""
    lock = {}
    fetched: dict[str, tuple[dict, dict]] = {}
    with tempfile.TemporaryDirectory() as work:
        manager = DownloadManager(work_dir=Path(work))
        for build, planned in plan_components().items():
            lock[build] = []
            for component, item in planned:
                archive = component["archive"]
                if item.url not in fetched:
                    fetched[item.url] = _fetch(manager, item, archive["kind"])
                record, members = fetched[item.url]
                archive.update(record)
                for entry in component["files"]:
                    found = [m for m in members if m.casefold() == entry["member"].casefold()]
                    if len(found) != 1:
                        raise ValueError(
                            f"{build}: {component['id']}: {entry['member']} matches "
                            f"{len(found)} files in {item.filename}"
                        )
                    entry["member"] = found[0]
                    entry["size"] = members[found[0]].stat().st_size
                    entry["sha256"] = calculate_sha256(members[found[0]])
                lock[build].append(component)
    return lock


def _comparable(component: dict) -> dict:
    archive = component["archive"]
    return {
        "id": component["id"],
        "upstream_version": component["upstream_version"],
        "requires": component["requires"],
        "archive": {key: archive[key] for key in ("url", "filename", "kind", "md5")},
        "files": [(f["member"].casefold(), f["to"]) for f in component["files"]],
    }


def check_components_lock(path: Path = LOCK_PATH) -> None:
    """raise ValueError when the lock no longer matches the YAMLs; sizes and hashes are trusted"""
    planned = plan_components()
    try:
        lock = json.loads(path.read_text(encoding="utf-8"))
        locked = {build: [_comparable(c) for c in lock[build]] for build in lock}
    except (OSError, ValueError, KeyError, TypeError) as error:
        raise ValueError(f"{path.name} is unreadable ({error}); run {LOCK_COMMAND}") from error
    problems = []
    for build in sorted(planned.keys() | locked.keys()):
        want = [(_comparable(c), item.name) for c, item in planned.get(build, [])]
        have = {c["id"]: c for c in locked.get(build, [])}
        ids, old_ids = [c["id"] for c, _ in want], list(have)
        if ids != old_ids:
            changed = sorted(set(ids) ^ set(old_ids)) or ids
            problems.append(f"{build}: component list changed ({', '.join(changed)})")
        for component, owner in want:
            old = have.get(component["id"])
            if old is not None and old != component:
                fields = sorted(k for k in component if component[k] != old[k])
                problems.append(
                    f"{build}: {component['id']} {', '.join(fields)} changed (archive from {owner})"
                )
    if problems:
        raise ValueError(f"{path.name} is stale: {'; '.join(problems)}. Run {LOCK_COMMAND}")
