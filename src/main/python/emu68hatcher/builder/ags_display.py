"""Set AGS theme screen modes and write the theme switcher."""

from __future__ import annotations

import hashlib
import re
import tempfile
from pathlib import Path

from emu68hatcher.data.picasso96 import clut_mode_ids, load_default_settings

from .ags_source import _check_cancel, _entry, iter_hst_entries, run_hst_to_file
from .errors import BuildError
from .staging.files import resolve_staging_path


def set_theme_mode(source: bytes, mode_id: int) -> bytes:
    pattern = rb"(?mi)^([ \t]*mode[ \t]*=[ \t]*)\$[0-9a-f]+(?=[ \t\r]*(?:#|$))"
    result, count = re.subn(
        pattern, lambda match: match[1] + f"${mode_id:08X}".encode("ascii"), source
    )
    if count != 1:
        raise BuildError("AGS theme must contain exactly one hexadecimal mode setting")
    return result


SET_MODE_REXX = b"""/* set the screen mode line of an AGS theme file */
parse arg args
args = strip(args)
if left(args, 1) == '"' then parse var args '"' file '"' mode .
else parse var args file mode .
if file == '' | mode == '' then exit 10
if ~open('in', file, 'R') then exit 10
text = readch('in', 65535)
call close('in')
if length(text) >= 65535 then exit 10
p = 1
found = 0
do while p <= length(text) & ~found
  e = pos('0a'x, text, p)
  if e = 0 then e = length(text) + 1
  line = ''
  if e > p then line = substr(text, p, e - p)
  key = upper(word(translate(line, '  ', '=' || '09'x), 1))
  if key == 'MODE' & pos('=', line) > 0 then do
    tail = ''
    if line ~== '' then if right(line, 1) == '0d'x then tail = '0d'x
    head = ''
    if p > 1 then head = left(text, p - 1)
    rest = ''
    if e <= length(text) then rest = substr(text, e)
    text = head || 'mode = $' || mode || tail || rest
    found = 1
  end
  p = e + 1
end
if ~found then exit 5
if ~open('out', file, 'W') then exit 10
call writech('out', text)
call close('out')
exit 0
"""


def theme_switch_script(mode_id: int, *, rtg: bool) -> bytes:
    new_id = f"{mode_id:08X}" if rtg else "29000"
    helper = "SYS:Rexxc/rx AGS:Scripts/Themes_SetMode.rexx"
    command = f'{helper} "AGS:Themes/%N" {new_id}'
    lines = [
        "FailAt 10",
        f'Echo "Setting AGS themes to the {"RTG" if rtg else "native"} screen..."',
        'List >T:AGS-ThemeChange AGS:Themes FILES PAT #?.conf LFORMAT "'
        + command.replace('"', '*"')
        + '"',
        "Execute T:AGS-ThemeChange",
        f'{helper} "AGS:AGS2.conf" {new_id}',
    ]
    for name, before, after in (
        ("RTG", "run" if rtg else "rub", "rub" if rtg else "run"),
        ("Native", "rub" if rtg else "run", "run" if rtg else "rub"),
    ):
        stem = f"AGS:Themes.ags/- Use {name} Screen -"
        lines += [
            f'If EXISTS "{stem}.{before}"',
            f' If NOT EXISTS "{stem}.{after}"',
            f'  Rename "{stem}.{before}" TO "{stem}.{after}"',
            " EndIf",
            "EndIf",
        ]
    lines += ["Delete >NIL: T:AGS-ThemeChange", "CD AGS:", 'Echo "Process complete!"']
    return ("\n".join(lines) + "\n").encode("iso-8859-1")


def _menu_text(*lines: str) -> bytes:
    rows = ["", *lines] + [""] * (7 - len(lines))
    box = [" " + "*" * 40] + [f" * {row:<36} *" for row in rows] + [" " + "*" * 40]
    return "\n".join(box).encode("ascii")


def prepare_ags_display(plan, staging: Path, *, rtg: bool, cancel_check=None):
    try:
        mode_id = clut_mode_ids(load_default_settings())[640, 256]
    except (OSError, ValueError, KeyError) as exc:
        raise BuildError(f"AGS requires an active VideoCore 640x256, 8-bit mode: {exc}") from exc
    device = plan.target("whdload").device
    root = resolve_staging_path(staging, f"{device}/AGS2")
    source_root = f"{plan.inventory.source_path.as_posix()}/rdb/{plan.inventory.whdload.index}/AGS2"
    verified = []

    def record(path: Path):
        relative = "AGS2/" + path.relative_to(root).as_posix()
        verified.append((device, relative, hashlib.sha256(path.read_bytes()).hexdigest()))

    if rtg:
        with tempfile.TemporaryDirectory(prefix="ags-themes-") as temporary:
            temporary = Path(temporary)
            listing = temporary / "themes.json"
            run_hst_to_file(
                ["fs", "dir", source_root + "/Themes", "--format", "Json"],
                listing,
                cancel_check,
            )
            entries = [_entry(raw) for raw in iter_hst_entries(listing)]
            themes = [e for e in entries if not e.is_dir and e.path.lower().endswith(".conf")]
            if not themes or not any(e.path.lower() == "default.conf" for e in themes):
                raise BuildError("AGS source is missing its default theme configuration")
            themes_root = resolve_staging_path(root, "Themes")
            themes_root.mkdir(parents=True, exist_ok=True)
            for relative, destination in (("Themes/*.conf", themes_root), ("AGS2.conf", root)):
                run_hst_to_file(
                    [
                        "fs",
                        "copy",
                        source_root + "/" + relative,
                        str(destination),
                        "--uaemetadata",
                        "UaeMetafile",
                        "--force",
                    ],
                    temporary / "copy.log",
                    cancel_check,
                )
            files = [(resolve_staging_path(root, "AGS2.conf"), None)] + [
                (resolve_staging_path(themes_root, entry.path), entry.size) for entry in themes
            ]
            for path, size in files:
                _check_cancel(cancel_check)
                if not path.is_file() or (size is not None and path.stat().st_size != size):
                    raise BuildError(
                        f"AGS theme configuration was not copied completely: {path.name}"
                    )
                try:
                    path.write_bytes(set_theme_mode(path.read_bytes(), mode_id))
                except BuildError as exc:
                    raise BuildError(f"Cannot configure AGS theme {path.name}: {exc}") from exc
                record(path)

    files = {
        "Scripts/Themes_SetMode.rexx": SET_MODE_REXX,
        "Scripts/Themes_AGAtoRTG": theme_switch_script(mode_id, rtg=True),
        "Scripts/Themes_RTGtoAGA": theme_switch_script(mode_id, rtg=False),
    }
    if rtg:
        files |= {
            "Themes.ags/- Use Native Screen -.run": b"Execute Scripts:Themes_RTGtoAGA",
            "Themes.ags/- Use Native Screen -.txt": _menu_text(
                "Switches AGS and all themes to the",
                "native PAL screen.",
                "",
                'Select "Use RTG Screen" to go back.',
            ),
            "Themes.ags/- Use RTG Screen -.rub": b"Execute Scripts:Themes_AGAtoRTG",
            "Themes.ags/- Use RTG Screen -.txt": _menu_text(
                "Switches AGS and all themes to the", "VideoCore RTG screen."
            ),
        }
    for relative, data in files.items():
        _check_cancel(cancel_check)
        destination = resolve_staging_path(root, relative)
        destination.parent.mkdir(parents=True, exist_ok=True)
        destination.write_bytes(data)
        record(destination)
    return tuple(verified)
