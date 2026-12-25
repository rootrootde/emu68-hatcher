"""configure phase 2: copy Emu68 boot files, Kickstart ROM, and generate config.txt/cmdline.txt"""

from __future__ import annotations

import shutil
from pathlib import Path
from typing import TYPE_CHECKING

from emu68hatcher.builder.errors import BuildError
from emu68hatcher.builder.staging.scripts.generator import generate_boot_partition_files
from emu68hatcher.builder.state import CreatedImage
from emu68hatcher.config.boot_models import AntennaMode, Emu68BootSettings, ReleaseToggle
from emu68hatcher.config.constants import USB_STACKS
from emu68hatcher.config.defaults import EMU68_BOOT_PARTITION_NAME
from emu68hatcher.config.display_models import DisplayConfig
from emu68hatcher.config.schema import Emu68Version
from emu68hatcher.data.emu68_releases import card_release
from emu68hatcher.utils.paths import ensure_dir

if TYPE_CHECKING:
    from emu68hatcher.builder.workflow import BuildWorkflow

# HDMI0 sizes the PiStorm5 vc5-hdmi overlay can force, each at 50 and 60 Hz
_VC5_HDMI_SIZES = frozenset(
    {
        (640, 480),
        (800, 600),
        (1024, 768),
        (1280, 720),
        (1280, 800),
        (1280, 1024),
        (1360, 768),
        (1366, 768),
        (1440, 900),
        (1600, 900),
        (1680, 1050),
        (1920, 1080),
        (1920, 1200),
    }
)

_HATCHER_MARK = "# Set by Emu68 Hatcher"


def configure_boot_partition(workflow: BuildWorkflow, image: CreatedImage) -> None:
    """copy Emu68 boot files, ROM, and generate config.txt/cmdline.txt."""
    emu68_boot_staging = image.workspace.staging_dir / EMU68_BOOT_PARTITION_NAME
    ensure_dir(emu68_boot_staging)

    # a release with its own config.txt boots from the zip unchanged
    own_config = card_release(workflow.config.emu68_version.value).config is not None

    workflow._update_state(progress=45.0)
    workflow._milestone("Copying Emu68 boot files")
    _copy_emu68_boot_files(workflow, image, emu68_boot_staging, own_config)

    workflow._update_state(progress=55.0)
    workflow._milestone("Copying Kickstart ROM to boot partition")
    rom_filename = _own_config_rom_name(emu68_boot_staging) if own_config else None
    rom_filename = _copy_kickstart_rom(workflow, image, emu68_boot_staging, rom_filename)

    if not own_config:
        workflow._update_state(progress=60.0)
        workflow._milestone("Generating Emu68 boot config")
        _generate_boot_config(workflow, image, rom_filename)
    elif workflow.config.emu68_version == Emu68Version.PISTORM5:
        _apply_pistorm5_settings(workflow, emu68_boot_staging)

    # marker file so anyone inspecting the SD card knows which tool built it
    _write_hatcher_marker(emu68_boot_staging)


def _copy_emu68_boot_files(
    workflow: BuildWorkflow,
    image: CreatedImage,
    emu68_boot_staging: Path,
    own_config: bool = False,
) -> None:
    """copy Emu68 boot files from all variant archives to EMU68BOOT staging"""
    emu68_extracted = image.extracted.extracted_paths.get("emu68_boot")

    if not emu68_extracted or not emu68_extracted.exists():
        raise BuildError("Required Emu68 primary boot archive was not extracted")

    # primary variant (pistorm32lite): copy everything except config.txt
    boot_files_copied = 0
    for item in emu68_extracted.iterdir():
        if item.name.lower() == "config.txt" and not own_config:
            workflow.logger.debug("Skipping config.txt from archive (generated separately)")
            continue
        dest = emu68_boot_staging / item.name
        if item.is_file():
            shutil.copy2(item, dest)
            boot_files_copied += 1
            workflow.logger.debug(f"Copied boot file: {item.name}")
        elif item.is_dir():
            if dest.exists():
                shutil.rmtree(dest)
            shutil.copytree(item, dest)
            boot_files_copied += 1

    workflow.logger.info(f"Copied {boot_files_copied} Emu68 boot files from primary variant")
    if boot_files_copied == 0:
        raise BuildError("Emu68 primary boot archive contained no boot files")

    secondary_names = sorted(
        name
        for name in image.extracted.downloaded.required_boot_artifacts
        if name.startswith("emu68_boot_")
    )
    for secondary_name in secondary_names:
        secondary_dir = image.extracted.extracted_paths.get(secondary_name)
        if not secondary_dir or not secondary_dir.exists():
            raise BuildError(f"Required Emu68 kernel archive was not extracted: {secondary_name}")
        kernels_copied = 0
        for item in secondary_dir.iterdir():
            if item.is_file() and item.name.lower().startswith("emu68-"):
                dest = emu68_boot_staging / item.name
                shutil.copy2(item, dest)
                boot_files_copied += 1
                kernels_copied += 1
                workflow.logger.info(f"Copied kernel from secondary variant: {item.name}")
        overlays_src = secondary_dir / "overlays"
        if overlays_src.is_dir():
            overlays_dst = emu68_boot_staging / "overlays"
            overlays_dst.mkdir(exist_ok=True)
            for ov in overlays_src.iterdir():
                if ov.is_file():
                    shutil.copy2(ov, overlays_dst / ov.name)
                    boot_files_copied += 1
                    workflow.logger.info(f"Copied overlay: {ov.name}")
        if kernels_copied == 0:
            raise BuildError(f"Emu68 archive {secondary_name} contained no kernel")

    for asset in card_release(workflow.config.emu68_version.value).assets:
        if asset.role == "emu68_kernel":
            # a kernel released alone replaces the one from the boot zip
            kernel = image.extracted.downloaded.downloaded_files["emu68_kernel"]
            shutil.copy2(kernel, emu68_boot_staging / asset.filename)
            boot_files_copied += 1
            workflow.logger.info(f"Copied kernel over the archive's: {asset.filename}")

    workflow.logger.info(f"Total Emu68 boot files copied: {boot_files_copied}")
    if own_config:
        return

    stealth_fw = (
        Path(__file__).parent.parent.parent / "data" / "boot_files" / "ps32lite-stealth-firmware.gz"
    )
    if stealth_fw.exists():
        shutil.copy2(stealth_fw, emu68_boot_staging / "ps32lite-stealth-firmware.gz")
        workflow.logger.info("Copied ps32lite-stealth-firmware.gz for stealth mode")


def _copy_kickstart_rom(
    workflow: BuildWorkflow,
    image: CreatedImage,
    emu68_boot_staging: Path,
    rom_filename: str | None = None,
) -> str:
    """copy Kickstart ROM to boot partition. returns the ROM filename used"""
    validated = image.workspace.validated
    if rom_filename is None:
        rom_filename = validated.resolved_rom_info.get("fat32_name") or "kick.rom"

    if validated.resolved_rom_path.exists():
        rom_dest = emu68_boot_staging / rom_filename
        shutil.copy2(validated.resolved_rom_path, rom_dest)
        workflow.logger.info(f"Copied Kickstart ROM to EMU68BOOT as {rom_filename}")
    else:
        workflow.logger.warning("No Kickstart ROM found - boot partition will be incomplete")

    return rom_filename


def _own_config_rom_name(emu68_boot_staging: Path) -> str:
    """the ROM file name the release's own config.txt loads with its initramfs line"""
    config = emu68_boot_staging / "config.txt"
    if not config.is_file():
        raise BuildError(
            "The Emu68 boot archive has no config.txt. Delete the cached boot archive "
            "so it is downloaded again."
        )
    names = [
        words[1]
        for line in config.read_text(encoding="utf-8", errors="replace").splitlines()
        if (words := line.split()) and words[0] == "initramfs" and len(words) > 1
    ]
    if len(names) != 1:
        raise BuildError(
            "The config.txt of the Emu68 boot archive does not name exactly one Kickstart "
            "ROM in an initramfs line, so Hatcher cannot tell under which name to copy the "
            "ROM. Pick another Emu68 release under Hardware & Emu68."
        )
    return names[0]


def vc5_hdmi_overlay(display: DisplayConfig, dvi: bool = False) -> str | None:
    """config.txt line that forces the HDMI mode or DVI on a Pi 5; None if neither"""
    if display.hdmi_mode == "Auto":
        return "dtoverlay=vc5-hdmi,dvi=1" if dvi else None
    try:
        if display.hdmi_mode == "Custom":
            size = (display.custom.width, display.custom.height)
            refresh = display.custom.framerate
        else:
            width, _, rest = display.hdmi_mode.partition("*")
            height, _, rate = rest.partition("-")
            size, refresh = (int(width), int(height)), int(rate)
    except (AttributeError, ValueError):
        size, refresh = None, 0
    if size not in _VC5_HDMI_SIZES or refresh not in (50, 60):
        sizes = ", ".join(f"{w}x{h}" for w, h in sorted(_VC5_HDMI_SIZES))
        raise BuildError(
            "PiStorm5 cannot output the HDMI mode chosen under Display. Pick Automatic or "
            f"one of {sizes} at 50 or 60 Hz."
        )
    line = f"dtoverlay=vc5-hdmi,width={size[0]},height={size[1]},refresh={refresh}"
    return line + ",dvi=1" if dvi else line


def pistorm5_boot_files(
    config_text: str, cmdline_text: str, boot: Emu68BootSettings, display: DisplayConfig
) -> dict[str, str]:
    """the PiStorm5 package's config.txt and cmdline.txt with the boot settings applied"""
    settings = boot.config_txt
    overlay = vc5_hdmi_overlay(display, settings.hdmi_dvi)
    lines = config_text.splitlines()
    base: list[str] = []

    def active(key: str) -> list[int]:
        return [
            i
            for i, line in enumerate(lines)
            if (text := line.strip())
            and not text.startswith("#")
            and (text == key or text.startswith(f"{key}="))
        ]

    def put(key: str, value: int) -> None:
        found = active(key)
        for i in found:
            lines[i] = f"{key}={value}"
        if not found:
            base.append(f"{key}={value}")

    def comment_out(key: str) -> None:
        for i in active(key):
            lines[i] = f"#{lines[i]}"

    put("boot_delay", settings.boot_delay)
    if settings.memory_limit_mb == 0:
        comment_out("total_mem")
    elif settings.memory_limit_mb is not None:
        put("total_mem", settings.memory_limit_mb)
    if settings.cpu_turbo == ReleaseToggle.ENABLED:
        put("arm_freq", settings.arm_freq_mhz)
        if settings.gpu_freq_mhz is not None:
            put("gpu_freq", settings.gpu_freq_mhz)
        if settings.over_voltage_delta_uv > 0:
            put("over_voltage_delta", settings.over_voltage_delta_uv)
    if not settings.pcie:
        comment_out("dtparam=pciex1")
        comment_out("dtparam=pciex1_gen")
    else:
        if not active("dtparam=pciex1"):
            base.append("dtparam=pciex1")
        if not settings.pcie_gen3:
            comment_out("dtparam=pciex1_gen")
        elif not active("dtparam=pciex1_gen"):
            base.append("dtparam=pciex1_gen=3")
    if settings.antenna == AntennaMode.INTERNAL:
        base.append("dtparam=ant1")
    elif settings.antenna == AntennaMode.EXTERNAL:
        base.append("dtparam=ant2")

    if base:
        # a dtparam binds to the overlay loaded last, so base parameters go before the first one
        overlays = [i for i, line in enumerate(lines) if line.strip().startswith("dtoverlay=")]
        at = overlays[0] if overlays else len(lines)
        # stay above the comment lines that belong to that overlay
        while overlays and at and lines[at - 1].lstrip().startswith("#"):
            at -= 1
        lines[at:at] = [_HATCHER_MARK, *base, *([""] if overlays else [])]
    end = ([overlay] if overlay else []) + settings.extra_lines
    if end:
        lines += ["", _HATCHER_MARK, *end]

    config = "\n".join(lines) + ("\n" if config_text.endswith(("\n", "\r")) else "")
    cmdline = " ".join(cmdline_text.split() + boot.cmdline_txt.extra_tokens) + "\n"
    return {"config.txt": config, "cmdline.txt": cmdline}


def _apply_pistorm5_settings(workflow: BuildWorkflow, emu68_boot_staging: Path) -> None:
    """write the boot settings into the package's config.txt and cmdline.txt"""
    boot, display = workflow.config.emu68_boot, workflow.config.display
    if (
        vc5_hdmi_overlay(display, boot.config_txt.hdmi_dvi) is not None
        and not (emu68_boot_staging / "overlays" / "vc5-hdmi.dtbo").is_file()
    ):
        raise BuildError(
            "The PiStorm5 boot archive has no overlays/vc5-hdmi.dtbo, so the HDMI mode "
            "and DVI output cannot be set. Pick Automatic under Display and turn DVI mode off."
        )
    texts = {}
    for name in ("config.txt", "cmdline.txt"):
        path = emu68_boot_staging / name
        texts[name] = path.read_text(encoding="utf-8", errors="replace") if path.is_file() else ""
    files = pistorm5_boot_files(texts["config.txt"], texts["cmdline.txt"], boot, display)
    for name, text in files.items():
        (emu68_boot_staging / name).write_text(text, encoding="utf-8", newline="\n")
        old = set(texts[name].splitlines()) | {"", _HATCHER_MARK}
        for line in text.splitlines():
            if line not in old:
                workflow.logger.info(f"{name}: {line}")


def _generate_boot_config(
    workflow: BuildWorkflow,
    image: CreatedImage,
    rom_filename: str,
) -> None:
    """generate config.txt and cmdline.txt for Emu68 boot partition"""
    screen_mode = "1280*720-50"  # default to 720p50
    custom_cvt = ""

    if workflow.config.display:
        if workflow.config.display.hdmi_mode:
            screen_mode = workflow.config.display.hdmi_mode
        if screen_mode == "Custom" and workflow.config.display.custom:
            custom_cvt = workflow.config.display.custom.to_cvt_string()

    # otg_mode=1 only when a usb stack is in the build - it flips the
    # pi4/cm4 usb-c controller into host mode for xhci.device unit 0
    from emu68hatcher.builder.pipeline._selection import get_resolution

    selected = get_resolution(workflow).selected

    generate_boot_partition_files(
        image.workspace.staging_dir,
        screen_mode=screen_mode,
        custom_cvt=custom_cvt,
        rom_filename=rom_filename,
        emu68_version=workflow.config.emu68_version.value,
        usb_otg=bool(USB_STACKS & set(selected)),
        boot_settings=workflow.config.emu68_boot,
    )
    workflow.logger.info(
        f"Generated config.txt (HDMI mode: {screen_mode}, ROM: {rom_filename}) and cmdline.txt"
    )


def _write_hatcher_marker(emu68_boot_staging: Path) -> None:
    """drop a txt file on the FAT32 boot partition identifying the build tool"""
    from datetime import datetime, timezone

    from emu68hatcher import __version__

    app_name = "Emu68 Hatcher"
    version = __version__

    text = (
        f"This SD card image was built with {app_name}.\n"
        "\n"
        f"{app_name} version:  {version}\n"
        f"built at:             {datetime.now(timezone.utc).isoformat(timespec='seconds')}\n"
        "homepage:             https://rootrootde.github.io/emu68hatcher/\n"
    )
    (emu68_boot_staging / "BUILT-WITH-EMU68HATCHER.txt").write_text(
        text, encoding="utf-8", newline="\n"
    )
