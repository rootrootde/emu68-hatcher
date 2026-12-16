#!/usr/bin/env python3
"""Pin the Hatcher tool archives from their sibling repos to the archive mirror."""

import argparse
import hashlib
import json
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src" / "main" / "python"))

from emu68hatcher.builder.host.downloads import archive_asset_name, archive_mirror_url  # noqa: E402
from emu68hatcher.utils.paths import get_cache_dir  # noqa: E402

DATA = ROOT / "src/main/python/emu68hatcher/data"
LOCK = DATA / "local_packages/native-tools.json"

# (repo, package YAML name, archive file under BUILD_DIR, folder holding BUILD_DIR and lib,
#  header with the version define, empty for none)
TOOLS = (
    ("hatcher-prefs", "hatcher_prefs", "Hatcher-Prefs.lha", "", "prefs/prefs.h"),
    ("hatcher-updater", "hatcher_updater", "Hatcher-Updater.lha", "", "packages/install.h"),
    ("emu68-manager", "emu68_manager", "Emu68-Manager.lha", "amiga", ""),
)
SUBMODULES = ("lib",)  # git archive skips gitlinks, so these are exported separately
BUILD_DIR = ".build"  # relative to the tool's folder
SEED = ("deps",)  # dependency paths under BUILD_DIR copied into a clean export
COMMAND = ("make", "dist")  # its Makefile calls docker
UPLOAD = "gh release upload archives {} -R rootrootde/emu68-hatcher-archives"


def _git(repo: Path, *args: str) -> str:
    return subprocess.check_output(["git", "-C", str(repo), *args], text=True).strip()


def _digest(path: Path, name: str) -> str:
    digest = hashlib.new(name)
    with path.open("rb") as file:
        for chunk in iter(lambda: file.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _copy_tree(src: Path, dst: Path) -> None:
    dst.parent.mkdir(parents=True, exist_ok=True)
    if src.is_dir():
        shutil.copytree(src, dst, symlinks=True)
    else:
        shutil.copy2(src, dst)


def _copy_file(src: Path, dst: Path) -> None:
    dst.parent.mkdir(parents=True, exist_ok=True)
    tmp = dst.with_name(dst.name + ".tmp")
    shutil.copyfile(src, tmp)
    tmp.replace(dst)


def _clean_build(repo: Path, commit: str, archive: str, folder: str, work: Path) -> Path:
    name = repo.name
    build_dir = Path(folder, BUILD_DIR).as_posix()
    export = work / name
    export.mkdir()
    tree = subprocess.run(
        ["git", "-C", str(repo), "archive", "--format=tar", commit],
        check=True,
        capture_output=True,
    ).stdout
    subprocess.run(["tar", "-x", "-C", str(export)], input=tree, check=True)
    for rel in (Path(folder, s).as_posix() for s in SUBMODULES):
        sub = repo / rel
        if not (sub / ".git").exists():
            raise SystemExit(
                f"{name}: submodule {rel} not checked out; run git submodule update --init"
            )
        # the pinned commit may not be pushed yet, so export it from the local checkout
        pinned = _git(repo, "rev-parse", f"{commit}:{rel}")
        tree = subprocess.run(
            ["git", "-C", str(sub), "archive", "--format=tar", pinned],
            check=True,
            capture_output=True,
        ).stdout
        (export / rel).mkdir(exist_ok=True)
        subprocess.run(["tar", "-x", "-C", str(export / rel)], input=tree, check=True)
    for rel in SEED:
        src = repo / build_dir / rel
        if not src.exists():
            raise SystemExit(f"{name}: missing dependency {src}; run its deps target first")
        _copy_tree(src, export / build_dir / rel)
    print(f"{name}: building {commit[:12]} in {export}", flush=True)
    result = subprocess.run(list(COMMAND), cwd=export, capture_output=True, text=True)
    if result.returncode:
        sys.stderr.write(result.stdout[-4000:] + result.stderr[-4000:])
        raise SystemExit(f"{name}: build failed ({result.returncode})")
    built = export / build_dir / archive
    if not built.is_file():
        raise SystemExit(f"{name}: build produced no {build_dir}/{archive}")
    return built


def _update_package(path: Path, url: str, md5: str, filename: str, version: str) -> None:
    text = path.read_text(encoding="utf-8")
    for key, value in (("url", url), ("hash", md5), ("filename", filename)):
        text, count = re.subn(rf"(?m)^  {key}:.*$", f"  {key}: {value}", text)
        if count != 1:
            raise SystemExit(f"{path}: expected exactly one download {key} line")
    if version:
        line = f"upstream_version: '{version}'"  # quoted so 1.10 stays a string
        text, count = re.subn(r"(?m)^upstream_version:.*$", line, text)
        if count == 0:
            text, count = re.subn(r"(?m)^description:.*$", rf"\g<0>\n{line}", text)
        if count != 1:
            raise SystemExit(f"{path}: expected one upstream_version or description line")
    path.write_text(text, encoding="utf-8", newline="\n")


def sync(
    name: str,
    package: str,
    archive: str,
    folder: str,
    header: str,
    siblings: Path,
    build: bool,
    lock: dict,
) -> None:
    yaml_path = DATA / "packages" / f"{package}.yaml"
    if not yaml_path.is_file():
        print(f"{name}: no {yaml_path.name} yet, skipped")
        return
    repo = siblings / name
    if not (repo / ".git").exists():
        raise SystemExit(f"{name}: no git checkout at {repo}")
    commit = _git(repo, "rev-parse", "HEAD")
    version = ""
    if header:
        found = re.search(
            r'(?m)^#define \w*VERSION "([^"]+)"', _git(repo, "show", f"{commit}:{header}")
        )
        if not found:
            raise SystemExit(f"{name}: no VERSION define in {header}")
        version = found.group(1)
    # a prebuilt archive may contain uncommitted work; --build exports the commit itself
    if not build and _git(repo, "status", "--porcelain", "--untracked-files=no"):
        raise SystemExit(f"{name}: {repo} has uncommitted changes; commit them or pass --build")

    build_dir = Path(folder, BUILD_DIR).as_posix()
    entry = lock.get(name, {})
    pinned = repo / build_dir / archive_asset_name(entry.get("md5", ""), archive)
    with tempfile.TemporaryDirectory(prefix="native-tools-") as tmp:
        # a rebuild of the same commit gets new lha timestamps, so keep the pinned archive
        if entry.get("commit") == commit and pinned.is_file():
            source, build = pinned, entry["built_clean"]
            print(f"{name}: {commit[:12]} already pinned, keeping {pinned.name}")
        elif build:
            source = _clean_build(repo, commit, archive, folder, Path(tmp))
        else:
            source = repo / build_dir / archive
            if not source.is_file():
                raise SystemExit(f"{name}: {source} missing; build it or pass --build")
            committed = int(_git(repo, "log", "-1", "--format=%ct"))
            if source.stat().st_mtime < committed:
                raise SystemExit(f"{name}: {source} is older than {commit[:12]}; pass --build")
        md5 = _digest(source, "md5")
        named = repo / build_dir / archive_asset_name(md5, archive)
        if source != named:
            _copy_file(source, named)

    # pinned by md5, so the cache takes the file without a .url sidecar
    _copy_file(named, get_cache_dir() / "downloads" / package / archive)
    _update_package(yaml_path, archive_mirror_url(md5, archive), md5, archive, version)
    lock[name] = {
        "repository": name,
        "commit": commit,
        "archive": f"{build_dir}/{archive}",
        "built_clean": build,
        "file": archive,
        "size": named.stat().st_size,
        "sha256": _digest(named, "sha256"),
        "md5": md5,
    }
    print(f"{name}: {archive} from {commit[:12]} md5 {md5} sha256 {lock[name]['sha256']}")
    print(f"{name}: upload with: {UPLOAD.format(named)}")


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--siblings", type=Path, default=ROOT.parent)
    parser.add_argument("--build", action="store_true", help="rebuild from a clean export")
    parser.add_argument(
        "tools", nargs="*", metavar="tool", help="repo names to sync (default: all)"
    )
    args = parser.parse_args()
    unknown = set(args.tools) - {tool[0] for tool in TOOLS}
    if unknown:
        parser.error(f"unknown tool: {', '.join(sorted(unknown))}")

    lock = json.loads(LOCK.read_text(encoding="utf-8")) if LOCK.exists() else {}
    for name, package, archive, folder, header in TOOLS:
        if args.tools and name not in args.tools:
            continue
        sync(name, package, archive, folder, header, args.siblings.resolve(), args.build, lock)
        # written per tool so a later failure keeps the record of what was pinned
        LOCK.write_text(
            json.dumps(lock, indent=2, sort_keys=True) + "\n", encoding="utf-8", newline="\n"
        )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
