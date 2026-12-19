"""Ordered preference configuration."""

from __future__ import annotations

import shutil
from pathlib import Path
from typing import TYPE_CHECKING

from emu68hatcher.builder.pipeline.configure_hardware import (
    configure_hardware,
    stage_whdload_kickstarts,
)
from emu68hatcher.builder.pipeline.configure_icons import configure_icons
from emu68hatcher.builder.pipeline.configure_network import (
    configure_network,
    generate_wireless_prefs,
)
from emu68hatcher.builder.staging.files import (
    resolve_source_path,
    resolve_staging_path,
    write_info_default_tool,
)
from emu68hatcher.builder.state import CreatedImage
from emu68hatcher.config.display_models import (
    WORKBENCH_RTG_MODE_BY_NAME,
    WorkbenchScreenMode,
)
from emu68hatcher.config.schema import Emu68Version
from emu68hatcher.data.package_loader import get_package_by_name
from emu68hatcher.utils.paths import ensure_dir

if TYPE_CHECKING:
    from emu68hatcher.builder.workflow import BuildWorkflow

__all__ = ["configure_preferences", "stage_whdload_kickstarts"]


def configure_preferences(
    workflow: BuildWorkflow,
    image: CreatedImage,
    boot_staging: Path,
    prefs_dir: Path,
    env_archive: Path,
) -> None:
    from emu68hatcher.builder.staging.prefs import (
        configure_picasso96_settings,
        configure_workbench_screen_mode,
        enable_workbench_backdrop,
    )

    workflow._update_state(progress=70.0)
    workflow._milestone("Configuring Amiga preferences")

    try:
        enable_workbench_backdrop(prefs_dir)
    except (OSError, ValueError) as exc:
        workflow.logger.warning(f"Could not enable Workbench backdrop: {exc}")
    else:
        workflow.logger.info("Enabled Workbench backdrop")

    workbench_mode = workflow.config.display.workbench_mode
    mode = (
        WORKBENCH_RTG_MODE_BY_NAME[workbench_mode]
        if workbench_mode != WorkbenchScreenMode.NATIVE
        else None
    )
    pistorm5 = workflow.config.emu68_version == Emu68Version.PISTORM5
    board_name = "VideoCore"
    if pistorm5:
        # the free Picasso96 2.0 knows the legacy board as uaegfx, a supplied 3.x by the card's name
        board_name = "VideoCore5" if workflow.config.display.picasso96_archive else "uaegfx"
    configure_picasso96_settings(boot_staging, mode, board_name)
    workflow.logger.info(f"Generated Picasso96Settings ({board_name}, legacy BoardType 14)")
    if mode is not None:
        configure_workbench_screen_mode(prefs_dir, mode)
        for relative in ("WBStartup/FirstBootWB", "WBStartup/FirstBootWB.info"):
            wizard_file = resolve_source_path(boot_staging, relative)
            if wizard_file and wizard_file.is_file():
                wizard_file.unlink()
        workflow.logger.info(
            f"Configured Workbench for VideoCore {mode.width}x{mode.height}, 32-bit BGRA"
        )

    from emu68hatcher.builder.pipeline._selection import get_resolution

    workflow._check_cancelled()
    wifi_driver = any(
        "wifi_driver" in package.provides
        for name in get_resolution(workflow).selected
        if (package := get_package_by_name(name)) is not None
    )
    if workflow.config.wifi and wifi_driver:
        workflow._update_state(progress=80.0)
        workflow._milestone("Configuring WiFi")
        # WiFiCTL reads S:wpa_supplicant.conf on PiStorm5, WirelessManager wireless.prefs
        target = (
            resolve_staging_path(boot_staging, "S/wpa_supplicant.conf")
            if pistorm5
            else resolve_staging_path(
                ensure_dir(resolve_staging_path(env_archive, "Sys")), "wireless.prefs"
            )
        )
        # UTF-8, not Latin-1: the driver passes the SSID bytes to the AP, which uses UTF-8
        target.write_text(
            generate_wireless_prefs(
                workflow.config.wifi.ssid,
                workflow.config.wifi.password,
            ),
            encoding="utf-8",
            newline="\n",
        )
        workflow.logger.info(f"Generated {target.name}")
    if workflow.config.network_stack is not None:
        configure_network(workflow, boot_staging)

    workflow._check_cancelled()
    workflow._update_state(progress=85.0)
    workflow._milestone("Configuring hardware")
    configure_hardware(workflow, image, boot_staging)

    if "avalanche" in get_resolution(workflow).selected:
        _set_archive_default_tool(workflow, env_archive)

    workflow._check_cancelled()
    workflow._update_state(progress=90.0)
    workflow._milestone("Generating drawer icons")
    configure_icons(workflow, image, boot_staging)

    workflow._check_cancelled()
    workflow._update_state(progress=97.0)
    workflow._milestone("Arranging icons")
    from emu68hatcher.builder.staging.icon_grid import arrange_icons

    arranged = arrange_icons(boot_staging)
    if arranged:
        workflow.logger.info(f"Arranged {arranged} icons into alphabetical drawer grids")


def _set_archive_default_tool(workflow: BuildWorkflow, env_archive: Path) -> None:
    # icon.library reads only ENV:Sys/def_<type>.info; the Standard set keeps def_archive in Sys/DefIcons/
    sys_dir = resolve_staging_path(env_archive, "Sys")
    icon = resolve_source_path(sys_dir, "def_archive.info")
    try:
        if icon is None:
            pool = resolve_source_path(sys_dir, "DefIcons/def_archive.info")
            if pool is None:
                workflow.logger.warning(
                    "No def_archive.info found, archives keep their default tool"
                )
                return
            icon = resolve_staging_path(sys_dir, "def_archive.info")
            shutil.copy2(pool, icon)
        write_info_default_tool(icon, "SYS:Programs/Avalanche/Avalanche")
    except (OSError, ValueError) as exc:
        workflow.logger.warning(f"Could not set Avalanche as default tool for archives: {exc}")
    else:
        workflow.logger.info("Set Avalanche as default tool for archives")
