#!/usr/bin/env python3
"""Copy the saved Workbench look from the Amiga into local_packages/Look."""

import argparse
import re
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
LOOK = ROOT / "src/main/python/emu68hatcher/data/local_packages/Look"

# volume and device names of the source Amiga; none may survive into Look/
VOLUMES = rb"(?:Workbench|Work|Data|Games|WHDLoad|EMU68BOOT|SDH\d):"


def _volume(data: bytes) -> bytes:
    """Point NUL-terminated volume paths at SYS: without moving any other byte."""

    def sub(match: re.Match) -> bytes:
        new = b"SYS:" + match[1]
        return new + b"\0" * (len(match[0]) - len(new))

    out, count = re.subn(rb"\b" + VOLUMES + rb"([^\0]*)\0", sub, data, flags=re.IGNORECASE)
    assert count and len(out) == len(data), "no volume path to rewrite"
    return out


def _birdie(data: bytes) -> bytes:
    """Make the relative Birdie preset paths absolute."""
    text, count = re.subn(
        r'"presets/birdie/([^"]*)"',
        r'"SYS:Prefs/Presets/Birdie/\1"',
        data.decode("iso-8859-1"),
        flags=re.IGNORECASE,
    )
    assert count, "no Birdie preset path to rewrite"
    return text.encode("iso-8859-1")


ENV = "Prefs/Env-Archive/"
SYS_PREFS = (
    "ASL.prefs Font.prefs IControl.prefs Palette.prefs Pointer.prefs Reaction.prefs "
    "WBPattern.prefs Workbench.prefs fullpalette.prefs gui.prefs"
).split()
BIRDIE = (
    "BlackChrome_Active.png BlackChrome_Inactive.png BlackChrome_Active_blur.png "
    "birdie.png birdie_stripes.png"
).split()

# (path relative to SYS:, transform); a directory is taken without its .info files
ALLOWLIST = (
    (ENV + "AAText.prefs", None),
    (ENV + "Birdie.prefs", _birdie),
    (ENV + "MagicMenu.prefs", None),
    (ENV + "titleshadow.prefs", None),
    (ENV + "MCP2/MCP.config", None),
    (ENV + "mui/«Global».prefs", None),
    *((ENV + "Sys/" + name, _volume if name == "gui.prefs" else None) for name in SYS_PREFS),
    ("Prefs/Presets/VisualPrefs/BlackChrome", None),
    # the preset's own copy holds a Work: path as well
    ("Prefs/Presets/VisualPrefs/BlackChrome/gui.prefs", _volume),
    *(("Prefs/Presets/Birdie/" + name, None) for name in BIRDIE),
    ("Prefs/Presets/Pointers/black_chrome", None),
    ("Programs/MUI/Presets/AmigaOS3.prefs", None),
)


def fetch(dest: Path) -> None:
    """Copy every allowlisted SYS: path from the Amiga into dest."""
    from amigent import files, locks, machines, pack
    from amigent.channel import Commands
    from amigent.errors import AmigaError

    host = machines.pick()
    if not host:
        raise SystemExit("no Amiga known: set AMIGENT_HOST or run amigent-setup")
    pack.policy_for(host, mode=(machines.find(host) or {}).get("compress"))
    ctl = Commands(host)
    # same lock as the amigent MCP server, which may share the daemon
    with locks.exclusive("amigent.lock"):
        try:
            ctl.connect()
            for rel, _ in ALLOWLIST:
                files.get(ctl, "SYS:" + rel, dest / rel)
        except (OSError, EOFError, AmigaError) as e:
            raise SystemExit(f"fetch failed: {e}") from e
        finally:
            ctl.close()


def collect(source: Path) -> dict[str, bytes]:
    """Read the allowlist from source and apply the transforms."""
    out = {}
    for rel, transform in ALLOWLIST:
        path = source / rel
        if path.is_dir():
            found = [p for p in path.rglob("*") if p.is_file() and p.suffix.lower() != ".info"]
        elif path.is_file():
            found = [path]
        else:
            raise SystemExit(f"missing in source: {rel}")
        for file in found:
            data = file.read_bytes()
            name = file.relative_to(source).as_posix()
            try:
                out[name] = transform(data) if transform else data
            except AssertionError as e:
                raise SystemExit(f"{name}: {e}") from e
    return out


def sync(wanted: dict[str, bytes]) -> tuple[int, int]:
    """Make LOOK hold exactly wanted; returns (written, removed)."""
    written = removed = 0
    for name, data in wanted.items():
        path = LOOK / name
        if path.is_file() and path.read_bytes() == data:
            continue
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data)
        written += 1
    for path in sorted(LOOK.rglob("*"), reverse=True):
        if path.is_dir():
            if not any(path.iterdir()):
                path.rmdir()
        elif path.relative_to(LOOK).as_posix() not in wanted:
            path.unlink()
            removed += 1
    return written, removed


def check() -> None:
    """Fail on any file in LOOK that still names a volume of the source Amiga."""
    for path in sorted(LOOK.rglob("*")):
        if path.is_file():
            match = re.search(VOLUMES, path.read_bytes(), re.IGNORECASE)
            if match:
                raise SystemExit(f"{path.relative_to(LOOK)}: still names {match[0].decode()}")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--from", dest="source", type=Path, help="take the files from DIR instead of the Amiga"
    )
    args = parser.parse_args()
    if args.source:
        wanted = collect(args.source)
    else:
        with tempfile.TemporaryDirectory() as tmp:
            fetch(Path(tmp))
            wanted = collect(Path(tmp))
    written, removed = sync(wanted)
    check()
    print(f"Look: {len(wanted)} files, {written} written, {removed} removed")


if __name__ == "__main__":
    main()
