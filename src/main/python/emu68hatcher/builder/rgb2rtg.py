"""Optional RGB2RTG installation."""

import hashlib
import shutil
from pathlib import Path
from tempfile import TemporaryDirectory

from emu68hatcher.builder.errors import BuildError
from emu68hatcher.builder.host.archive import extract_archive
from emu68hatcher.builder.staging.files import (
    read_info_tooltypes,
    resolve_source_path,
    resolve_staging_path,
    write_info_tooltypes,
)

_CHECKSUMS = {
    "Amiga/RGB2RTG.info": "dd03d5812540909b825397b16ee4a912",
    "Amiga/RGB2RTG/Commands.txt": "eadc25b1d6fa2e5020e5214e0c8f5fa9",
    "Amiga/RGB2RTG/Commands.txt.info": "bd32146bda117699539a7bba2a102c5e",
    "Amiga/RGB2RTG/Files/AHI/RGB2RTG-HDMI": "afcd7e3eb05b145ab1eee0560b9d9129",
    "Amiga/RGB2RTG/Files/AHI/rgb2rtg-hdmi.audio": "653ff3f7ebc65e581c380202efce3e65",
    "Amiga/RGB2RTG/Files/Boot/ps32fast.gz": "95a69c3df8e10e6994ee44462a868b8a",
    "Amiga/RGB2RTG/Files/C/WHDNet": "e5e306c09e1c81f52652a76369e08882",
    "Amiga/RGB2RTG/Files/C/rgb2rtg": "c1cf2a9c09ed77869073420805bfa3d8",
    "Amiga/RGB2RTG/Files/Kernel/Pi3/Emu68-rgb2rtg.gz": "420870bc86763d60eaf3b896aad7a530",
    "Amiga/RGB2RTG/Files/Kernel/Pi4/Emu68-rgb2rtg.gz": "f922ff8a365024a6cb1d86a629acdcd5",
    "Amiga/RGB2RTG/Files/Libs/Picasso96/VideoCore.card": "dc32503c65a2b1ec8fccf07916731e84",
    "Amiga/RGB2RTG/Files/Overlays/emmc.dtbo": "8f511ae5ff17b9185456e5e30127ad2b",
    "Amiga/RGB2RTG/Files/Overlays/sdhc.dtbo": "6b8d01c1c19a169a3678d6a00c84cfa0",
    "Amiga/RGB2RTG/Files/Overlays/unicam.dtbo": "d962e86919de1e4da3495e2c8e5dfbe9",
    "Amiga/RGB2RTG/Files/Splash/BoingBall.spl": "1a0dd161a23e8ec91c8491cf08fb3ab8",
    "Amiga/RGB2RTG/Files/Splash/BoingBall.thm": "00853829a6f75ad2b053cc7f2785df72",
    "Amiga/RGB2RTG/Files/Splash/BoingBall54.spl": "7beef2d6ae9d3bdef7d0b42cbf4a36f9",
    "Amiga/RGB2RTG/Files/Splash/BoingBall54.thm": "8999cee424403c99ba23b3edca8a634e",
    "Amiga/RGB2RTG/Files/Splash/RGB2RTG.spl": "56a1579790fb088cacfd655bbcb7d07c",
    "Amiga/RGB2RTG/Files/Splash/RGB2RTG.thm": "877cd335a8a1bde1f92b41ed8969b9f5",
    "Amiga/RGB2RTG/Files/Utilities/RGB2RTG-Controller": "3a10b1b32f026b44a59f7103440609a8",
    "Amiga/RGB2RTG/Files/Utilities/RGB2RTG-Native": "f81489df2bd4a11c3a56defd792f6f91",
    "Amiga/RGB2RTG/Files/Utilities/RGB2RTG-SoundMonitor": "d66e506db3d1edaa7cc2ab809109bcce",
    "Amiga/RGB2RTG/Install": "3f9a52a6cdd8bc881274329f78c7a434",
    "Amiga/RGB2RTG/Install.info": "d42f930ad9bdd6f7a71feddee01f093a",
    "Amiga/RGB2RTG/ReadMe.txt": "129c7bc757b64f48b836c63b719d653d",
    "Amiga/RGB2RTG/ReadMe.txt.info": "bd32146bda117699539a7bba2a102c5e",
    "Amiga/RGB2RTG/Uninstall": "f72c081039424581f8c018f8cbdb857b",
    "Amiga/RGB2RTG/Uninstall.info": "3e4973afb5f551ea3cc69238020acd86",
    "Commands.txt": "d046b68b44aae4f6f2d8318927cf521e",
    "Licenses/Capstone-LICENSE.txt": "46aad282a6e300251bde9300e4855bc0",
    "Licenses/Capstone-LICENSE_LLVM.txt": "d240dcec849d48db9ab3d08bf4f08642",
    "Licenses/Emu68-third-party-notices.txt": "e0903bdb85b84bf4aaf49674372b20eb",
    "Licenses/GPL-2.0.txt": "ffa10f40b98be2c2bc9608f56827ed23",
    "Licenses/MPL-2.0.txt": "55a288862ec4d1fd20f996344d511a1f",
    "Licenses/UAE-WinUAE-notice.txt": "1519498075de67f4dd91027e865a1aae",
    "Licenses/libdeflate-COPYING.txt": "d6cb6968598d941138672496e0afb212",
    "Licenses/powerpc.library-LICENSE.txt": "d3d5d58e312b43f74d8aa7c2460e0633",
    "PC/SD-Setup.pl": "0c60460fe3946d1c05582955b7ea9ae7",
    "PC/SD-Setup.ps1": "7c804b724548c72e32b5ad4643c76e40",
    "README.txt": "41faa8118a51c16ecd424980e15de4a8",
    "SD-Setup.cmd": "143464c2b2f96a36dc0fc57523df4a45",
    "SD-Setup.sh": "c2865c4000087f2bb6e1ae6084ae1aef",
    "Source/RGB2RTG-0.95-src.zip": "902b3fddada950ff08240036a9e9ac24",
}

# rgb2rtg-vram.dtbo ships only inside C:rgb2rtg, which writes it out when it installs
_VRAM_DTBO = (299980, 180, "f476ec4ca9f1cec8b6fe71bc32a75f16")


def _soft_pointer(tooltype: str) -> bool:
    key, _, value = tooltype.lower().partition("=")
    return key == "softsprite" and (value.startswith("y") or value in {"on", "true", "1"})


def extract_rgb2rtg(archive: Path, destination: Path) -> Path:
    result = extract_archive(Path(archive).expanduser(), destination)
    if not result.success:
        raise BuildError(f"Cannot extract RGB2RTG: {result.error}")
    roots = list(destination.rglob("CHECKSUMS.txt"))
    if len(roots) != 1:
        raise BuildError(
            "Select the RGB2RTG_A1200_v0.95.7z release archive; this one is not an RGB2RTG release"
        )
    root = roots[0].parent
    for relative, digest in _CHECKSUMS.items():
        source = root / relative
        if not source.is_file() or hashlib.md5(source.read_bytes()).hexdigest() != digest:
            raise BuildError(
                "Select the RGB2RTG_A1200_v0.95.7z release archive; "
                f"in this one {relative} is missing or changed"
            )
    return root


def validate_rgb2rtg(workflow) -> None:
    from emu68hatcher.builder.pipeline._selection import rgb2rtg_problems

    config = workflow.config
    if not config.rgb2rtg.enabled:
        return
    problems = rgb2rtg_problems(
        config.emu68_version.value,
        config.display.workbench_mode.value,
        config.emu68_boot.config_txt.framethrower,
        config.emu68_boot.cmdline_txt.emmc_unit0.value,
        config.emu68_boot.config_txt.extra_lines,
        config.rgb2rtg.archive,
    )
    if problems:
        raise BuildError(problems[0][1])
    workflow._check_cancelled()
    with TemporaryDirectory(prefix="hatcher-rgb2rtg-") as scratch:
        extract_rgb2rtg(config.rgb2rtg.archive, Path(scratch))
    workflow._check_cancelled()


def configure_rgb2rtg(workflow, image, boot: Path) -> None:
    source = image.extracted.extracted_paths["rgb2rtg"]
    workflow._check_cancelled()
    fat = image.workspace.staging_dir / "EMU68BOOT"
    files = source / "Amiga/RGB2RTG/Files"
    for overlay in ("pal", "ntsc"):
        if not (fat / "overlays" / f"{overlay}.dtbo").is_file():
            raise BuildError(f"RGB2RTG requires the baseline {overlay}.dtbo overlay")
    recovery = resolve_staging_path(boot, "Emu68-Hatcher/RGB2RTG")
    if not (fat / "config.txt").is_file():
        raise BuildError("RGB2RTG baseline config.txt is missing")
    if "# RGB2RTG begin" not in (fat / "config.txt").read_text(encoding="iso-8859-1"):
        raise BuildError("RGB2RTG baseline config.txt was generated without the RGB2RTG block")
    if not (fat / "Emu68-pistorm.gz").is_file():
        raise BuildError("RGB2RTG baseline PiStorm32-lite kernel is missing")
    recovery.mkdir(parents=True, exist_ok=True)
    card = resolve_source_path(boot, "Libs/Picasso96/VideoCore.card")
    if card is None:
        raise BuildError("RGB2RTG requires the installed VideoCore.card baseline")
    if not (recovery / "VideoCore.card").exists():
        shutil.copy2(card, recovery / "VideoCore.card")
    shutil.copy2(files / "Libs/Picasso96/VideoCore.card", card)
    command = resolve_staging_path(boot, "C/rgb2rtg")
    command.parent.mkdir(parents=True, exist_ok=True)
    shutil.copy2(files / "C/rgb2rtg", command)
    # upstream installs both tools with the default tool icon and leaves RGB2RTG-Native opt-in
    utilities = resolve_staging_path(boot, "Utilities")
    utilities.mkdir(parents=True, exist_ok=True)
    tool_icon = resolve_source_path(boot, "Prefs/Env-Archive/Sys/def_tool.info")
    for tool in ("RGB2RTG-SoundMonitor", "RGB2RTG-Controller"):
        shutil.copy2(files / "Utilities" / tool, resolve_staging_path(utilities, tool))
        if tool_icon is not None and resolve_source_path(utilities, f"{tool}.info") is None:
            shutil.copy2(tool_icon, resolve_staging_path(utilities, f"{tool}.info"))
    (fat / "kernel").mkdir(exist_ok=True)
    shutil.copy2(files / "Kernel/Pi4/Emu68-rgb2rtg.gz", fat / "kernel/Emu68-rgb2rtg.gz")
    (fat / "overlays").mkdir(exist_ok=True)
    shutil.copy2(files / "Overlays/unicam.dtbo", fat / "overlays/unicam.dtbo")
    offset, size, digest = _VRAM_DTBO
    vram = (files / "C/rgb2rtg").read_bytes()[offset : offset + size]
    if hashlib.md5(vram).hexdigest() != digest:
        raise BuildError("RGB2RTG v0.95 command does not hold the rgb2rtg-vram overlay")
    (fat / "overlays/rgb2rtg-vram.dtbo").write_bytes(vram)
    # the HDMI driver for AHI goes in only where the AHI package staged Devs/AHI, as upstream
    ahi = resolve_source_path(boot, "Devs/AHI")
    if ahi is not None and ahi.is_dir():
        shutil.copy2(files / "AHI/rgb2rtg-hdmi.audio", ahi / "rgb2rtg-hdmi.audio")
        modes = resolve_staging_path(boot, "Devs/AudioModes")
        modes.mkdir(parents=True, exist_ok=True)
        shutil.copy2(files / "AHI/RGB2RTG-HDMI", modes / "RGB2RTG-HDMI")
        workflow.logger.info("RGB2RTG: installed the HDMI driver for AHI")
    monitor = resolve_source_path(boot, "Devs/Monitors/Videocore.info")
    if monitor is None:
        raise BuildError("RGB2RTG requires the active VideoCore monitor icon")
    if not (recovery / "Videocore.info").exists():
        shutil.copy2(monitor, recovery / "Videocore.info")
    # as INSTALL MONITOR: the driver has a hardware pointer, the software one costs two blits
    tooltypes = [
        "SoftSprite=NO" if _soft_pointer(entry) else entry
        for entry in read_info_tooltypes(monitor)
        if not entry.lower().startswith("displaychain=")
    ]
    write_info_tooltypes(monitor, [*tooltypes, "DisplayChain=Yes"])
    prefs = resolve_staging_path(boot, "Prefs/Env-Archive/RGB2RTG.prefs")
    if not prefs.exists():
        prefs.write_text(
            f"video={workflow.config.rgb2rtg.video} picture=off hdmisync=on hdmicolours=full\n",
            encoding="iso-8859-1",
            newline="\n",
        )
    startup = resolve_staging_path(boot, "S/User-Startup")
    text = startup.read_text(encoding="iso-8859-1")
    if not (recovery / "User-Startup.backup").exists():
        (recovery / "User-Startup.backup").write_text(text, encoding="iso-8859-1", newline="\n")
    marker = ";RGB2RTG - Added by Emu68 Hatcher - BEGIN"
    if marker not in text:
        startup.write_text(
            text.rstrip("\n")
            + "\n"
            + marker
            + '\nIF "$System" EQ "PiStorm"\n  IF EXISTS C:rgb2rtg\n    C:rgb2rtg APPLY >NIL:\n  ENDIF\nENDIF\n;RGB2RTG - Added by Emu68 Hatcher - END\n',
            encoding="iso-8859-1",
            newline="\n",
        )
    for name in ("ReadMe.txt", "Commands.txt"):
        shutil.copy2(source / "Amiga/RGB2RTG" / name, recovery / name)
    shutil.copytree(source / "Licenses", recovery / "Licenses", dirs_exist_ok=True)
    asset = Path(__file__).parent.parent / "data/rgb2rtg"
    for name in ("Recover", "RemoveMenus.rexx", "Hatcher.txt"):
        shutil.copy2(asset / name, recovery / name)
    workflow.logger.info("Installed RGB2RTG v0.95 for A1200/PiStorm32-lite with Pi 4")
