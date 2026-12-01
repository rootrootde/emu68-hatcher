#!/usr/bin/env python3
"""Pack pinned local packages into the archives the archive mirror serves to the Amiga updater."""

from __future__ import annotations

import argparse
import hashlib
import io
import os
import struct
import sys
import zipfile
import zlib
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src" / "main" / "python"))

from emu68hatcher.builder.host.archive import ARCHIVE_EXTENSIONS  # noqa: E402
from emu68hatcher.builder.host.downloads import archive_asset_name  # noqa: E402
from emu68hatcher.data.catalog import load_catalog_source  # noqa: E402
from emu68hatcher.data.package_schema import Package, SourceType  # noqa: E402

# MS-DOS date of 1980-01-01, the earliest a zip entry can carry
_ZIP_DATE = 0x21


def _bundled(local_root: Path, relative: str) -> Path:
    # the updater names installed files after the archive members, so they must carry the disk spelling
    path = local_root
    for part in relative.split("/"):
        if not path.is_dir() or part not in os.listdir(path):
            raise ValueError(f"not bundled with this exact spelling: {relative}")
        path = path / part
    return path


def _archive(pkg: Package, local_root: Path) -> tuple[str, bytes]:
    path = pkg.download.path
    if path and Path(path).suffix.lower() in ARCHIVE_EXTENSIONS:
        return pkg.download.filename or Path(path).name, _bundled(local_root, path).read_bytes()
    members = {}
    for rule in pkg.install:
        if "*" in rule.source:
            raise ValueError(f"{pkg.name}: wildcard rules are not packed: {rule.source}")
        source = _bundled(local_root, rule.source)
        files = sorted(p for p in source.rglob("*") if p.is_file()) if source.is_dir() else [source]
        for file in files:
            members[file.relative_to(local_root).as_posix()] = file.read_bytes()
    content = _stored_zip(members)
    with zipfile.ZipFile(io.BytesIO(content)) as archive:
        if (
            archive.testzip()
            or {i.filename: archive.read(i) for i in archive.infolist()} != members
        ):
            raise ValueError(f"{pkg.name}: packed zip does not read back")
    return f"{pkg.name}.zip", content


def _stored_zip(members: dict[str, bytes]) -> bytes:
    # written by hand: zipfile's header flags and attributes change between python versions
    body, directory = b"", b""
    for name in sorted(members):
        data, raw = members[name], name.encode("ascii")
        size, crc = len(data), zlib.crc32(data)
        fields = struct.pack("<5H3I2H", 10, 0, 0, 0, _ZIP_DATE, crc, size, size, len(raw), 0)
        directory += struct.pack("<IH", 0x02014B50, 10) + fields
        directory += struct.pack("<HHHII", 0, 0, 0, 0, len(body)) + raw
        body += struct.pack("<I", 0x04034B50) + fields + raw + data
    end = struct.pack(
        "<IHHHHIIH", 0x06054B50, 0, 0, len(members), len(members), len(directory), len(body), 0
    )
    return body + directory + end


def main() -> int:
    data = ROOT / "src" / "main" / "python" / "emu68hatcher" / "data"
    parser = argparse.ArgumentParser()
    parser.add_argument("--packages-dir", type=Path, default=data / "packages")
    parser.add_argument("--out", type=Path, default=ROOT / "build" / "local-packages")
    parser.add_argument("--check", action="store_true", help="fail when a pin differs")
    parser.add_argument("package", nargs="*", help="default: every local package with a hash")
    args = parser.parse_args()

    local_root = args.packages_dir.parent / "local_packages"
    packages = load_catalog_source(args.packages_dir).packages
    local = {
        n: p for n, p in packages.items() if p.download and p.download.source == SourceType.LOCAL
    }
    unknown = set(args.package) - local.keys()
    if unknown:
        print(f"not local packages: {', '.join(sorted(unknown))}")
        return 2
    names = args.package or sorted(n for n, p in local.items() if p.download.hash)
    if not args.check:
        args.out.mkdir(parents=True, exist_ok=True)

    failed = []
    for name in names:
        pkg = local[name]
        filename, content = _archive(pkg, local_root)
        md5 = hashlib.md5(content).hexdigest()
        if args.check:
            if (pkg.download.hash or "").lower() != md5 or pkg.download.filename != filename:
                failed.append(name)
                print(
                    f"{name}: pin is {pkg.download.hash} {pkg.download.filename}, files give {md5} {filename}"
                )
            continue
        (args.out / filename).write_bytes(content)
        print(f"{name} {md5} {filename} {archive_asset_name(md5, filename)}")
    if failed:
        print(f"re-pin hash and filename of: {', '.join(failed)}")
        return 1
    if args.check:
        print(f"{len(names)} local package pins match")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
