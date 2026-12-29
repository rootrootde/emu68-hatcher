"""Emu68 release, hardware and boot settings."""

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (
    QButtonGroup,
    QCheckBox,
    QComboBox,
    QGroupBox,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QRadioButton,
    QSizePolicy,
    QSpinBox,
    QVBoxLayout,
    QWidget,
)

from emu68hatcher.config.boot_models import Emu68BootSettings
from emu68hatcher.config.rgb2rtg_models import RGB2RTGConfig
from emu68hatcher.config.schema import Emu68Version
from emu68hatcher.data.emu68_releases import card_release
from emu68hatcher.gui.design import page_layout
from emu68hatcher.gui.forms import add_form_row, form_layout
from emu68hatcher.gui.tabs.emu68_advanced import AdvancedBootSettings, uses_overlay_defaults
from emu68hatcher.gui.tabs.rgb2rtg_panel import RGB2RTGPanel
from emu68hatcher.gui.widgets import select_combo_by_data, set_release_default
from emu68hatcher.gui.work_areas import scroll_page


class Emu68Tab(QWidget):
    """Emu68 release, hardware and boot settings."""

    emu68_version_changed = Signal(str)

    def __init__(
        self,
        emu68_version: Emu68Version = Emu68Version.V26_0,
        parent=None,
    ):
        super().__init__(parent)
        self.emu68_version = emu68_version
        self.setup_ui()

    def setup_ui(self):
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)

        settings_pane = QWidget()
        settings_layout = QVBoxLayout(settings_pane)
        settings_layout.setContentsMargins(0, 0, 0, 0)
        settings_layout.setSpacing(6)

        settings_header = QHBoxLayout()
        settings_header.setContentsMargins(0, 0, 0, 0)
        self.advanced_button = QPushButton("Show advanced settings")
        self.advanced_button.setCheckable(True)
        self.advanced_button.toggled.connect(self._set_advanced_visible)
        settings_header.addWidget(self.advanced_button)
        settings_header.addStretch()

        self.content = QWidget()
        self.content_layout = page_layout(self.content)
        self.settings_scroll = scroll_page(self.content)
        settings_layout.addWidget(self.settings_scroll)

        self.release_group = self._create_release_group()
        self.content_layout.addWidget(self.release_group)

        self.settings_warning = QLabel(
            "⚠ These settings are experimental and may prevent Emu68 from booting."
        )
        self.settings_warning.setWordWrap(True)
        self.settings_warning.setProperty("alert", True)
        self.settings_warning.setAlignment(Qt.AlignmentFlag.AlignCenter)

        self.hardware_group = self._create_hardware_group()
        self.content_layout.addWidget(self.hardware_group)
        self.rgb2rtg_panel = RGB2RTGPanel()
        self.rgb2rtg_check = self.rgb2rtg_panel.rgb2rtg_check
        self.rgb2rtg_archive = self.rgb2rtg_panel.rgb2rtg_archive
        self.rgb2rtg_video = self.rgb2rtg_panel.rgb2rtg_video
        self.rgb2rtg_check.toggled.connect(self._rgb2rtg_toggled)
        self.content_layout.addWidget(self.rgb2rtg_panel)
        self.content_layout.addLayout(settings_header)
        self.content_layout.addWidget(self.settings_warning)

        self.advanced = AdvancedBootSettings(
            self.storage_timing_combo,
            self.emu68_version,
            lambda: self.advanced_button.setChecked(True),
        )
        self.emmc_unit_combo = self.advanced.emmc_unit_combo
        self.extra_config_edit = self.advanced.extra_config_edit
        self._advanced_widgets = (self.settings_warning, *self.advanced.groups)
        for widget in self._advanced_widgets[1:]:
            self.content_layout.addWidget(widget)
        self.content_layout.addStretch()

        layout.addWidget(settings_pane)

        self._set_advanced_visible(False)
        self._normalise_control_widths()
        self.advanced.sync_storage_timing_from_details()
        self.set_emu68_version(self.emu68_version)
        self.advanced.update_custom_fields()

    def _normalise_control_widths(self):
        for combo in self.findChildren(QComboBox):
            combo.setMinimumWidth(180)
            combo.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        for spin in self.findChildren(QSpinBox):
            spin.setMinimumWidth(92)

    def _set_advanced_visible(self, visible: bool):
        for widget in self._advanced_widgets:
            widget.setVisible(visible and widget not in self.advanced.hidden_groups)
        self.advanced_button.setText(
            "Hide advanced settings" if visible else "Show advanced settings"
        )

    def _create_release_group(self) -> QGroupBox:
        release_group = QGroupBox("Emu68 release")
        layout = QVBoxLayout(release_group)

        self.release_button_group = QButtonGroup(self)
        self.release_radio_26 = QRadioButton("26.0 (stable)")
        self.release_radio_stable = QRadioButton("1.0.7 (previous stable)")
        self.release_radio_beta = QRadioButton("1.1.0-beta.1 (beta)")
        pistorm5 = card_release(Emu68Version.PISTORM5.value)
        self.release_radio_pistorm5 = QRadioButton(
            f"{pistorm5.name} {pistorm5.version} (Raspberry Pi 5 / CM5, experimental)"
        )
        self.release_radio_26.setChecked(True)
        self.release_button_group.addButton(self.release_radio_26)
        self.release_button_group.addButton(self.release_radio_stable)
        self.release_button_group.addButton(self.release_radio_beta)
        self.release_button_group.addButton(self.release_radio_pistorm5)
        self.release_button_group.buttonClicked.connect(self._select_emu68_version)
        layout.addWidget(self.release_radio_26)
        layout.addWidget(self.release_radio_stable)
        layout.addWidget(self.release_radio_beta)
        layout.addWidget(self.release_radio_pistorm5)
        self.pistorm5_hint = QLabel(
            "Needs a bootloader EEPROM from 2025-01 or newer. "
            "The settings below are applied to the config.txt of the boot archive."
        )
        self.pistorm5_hint.setWordWrap(True)
        self.pistorm5_hint.setProperty("tone", "muted")
        layout.addWidget(self.pistorm5_hint)
        return release_group

    def _rgb2rtg_toggled(self, enabled):
        for radio in self.release_button_group.buttons():
            radio.setEnabled(not enabled or radio is self.release_radio_beta)
        if enabled:
            self.set_emu68_version(Emu68Version.V1_1_0_BETA_1)

    def get_rgb2rtg(self) -> RGB2RTGConfig:
        return self.rgb2rtg_panel.get_config()

    def set_rgb2rtg(self, settings: RGB2RTGConfig):
        self.rgb2rtg_panel.set_config(settings)
        self._rgb2rtg_toggled(settings.enabled)

    def _create_hardware_group(self) -> QGroupBox:
        hardware_group = QGroupBox("Hardware")
        form = self.hardware_form = form_layout(hardware_group, top=True)
        labels: list[QLabel] = []

        self.antenna_combo = QComboBox()
        self.antenna_combo.addItem("Release default", "default")
        self.antenna_combo.addItem("Internal (ant1)", "internal")
        self.antenna_combo.addItem("External (ant2)", "external")
        add_form_row(
            form,
            "CM4/CM5 antenna:",
            self.antenna_combo,
            "Selects the internal antenna or external connector on CM4 and CM5 boards.",
            labels=labels,
        )

        self.storage_timing_combo = QComboBox()
        self.storage_timing_combo.addItem("Compatible (recommended)", "compatible")
        self.storage_timing_combo.addItem("Standard", "standard")
        self.storage_timing_combo.addItem("Custom (advanced)", "custom")
        add_form_row(
            form,
            "Storage timing:",
            self.storage_timing_combo,
            "Compatible uses low-speed SD and eMMC timing. Standard uses normal clocks.",
            labels=labels,
        )

        self.pcie_check = QCheckBox("Enabled")
        self.pcie_check.setChecked(True)
        add_form_row(
            form,
            "PCIe slot:",
            self.pcie_check,
            "Enables the PCIe x1 slot, for NVMe drives.",
            labels=labels,
        )

        self.pcie_gen3_check = QCheckBox("Gen 3")
        self.pcie_gen3_check.setChecked(True)
        self.pcie_check.toggled.connect(self.pcie_gen3_check.setEnabled)
        add_form_row(
            form,
            "PCIe speed:",
            self.pcie_gen3_check,
            "Turn off when the adapter or cable is only rated for Gen 2.",
            labels=labels,
        )

        self.hdmi_dvi_check = QCheckBox("DVI mode")
        add_form_row(
            form,
            "HDMI signal:",
            self.hdmi_dvi_check,
            "Sends a plain DVI signal for DVI monitors and HDMI-to-DVI adapters.",
            labels=labels,
        )

        return hardware_group

    def set_emu68_version(self, version: Emu68Version | str):
        self.emu68_version = version if isinstance(version, Emu68Version) else Emu68Version(version)
        if self.emu68_version == Emu68Version.V1_0_7:
            self.release_radio_stable.setChecked(True)
        elif self.emu68_version == Emu68Version.V1_1_0_BETA_1:
            self.release_radio_beta.setChecked(True)
        elif self.emu68_version == Emu68Version.PISTORM5:
            self.release_radio_pistorm5.setChecked(True)
        else:
            self.release_radio_26.setChecked(True)
        pistorm5 = self.emu68_version == Emu68Version.PISTORM5
        self.pistorm5_hint.setVisible(pistorm5)
        self.hardware_form.setRowVisible(self.storage_timing_combo, not pistorm5)
        for check in (self.pcie_check, self.pcie_gen3_check, self.hdmi_dvi_check):
            self.hardware_form.setRowVisible(check, pistorm5)

        if uses_overlay_defaults(self.emu68_version):
            defaults = (2, 0, 0, "disabled", "internal", "disabled")
        else:
            defaults = (1, 2048, 32, "disabled", "internal", "first_boot")

        warning, memory, gpu, turbo, antenna, bus_test = defaults
        self.advanced.set_release_defaults(
            self.emu68_version, warning, memory, gpu, turbo, bus_test
        )
        set_release_default(self.antenna_combo, antenna)
        self.advanced.update_custom_fields()
        self._set_advanced_visible(self.advanced_button.isChecked())
        self.emu68_version_changed.emit(self.emu68_version.value)

    def get_emu68_version(self) -> Emu68Version:
        if self.release_radio_stable.isChecked():
            return Emu68Version.V1_0_7
        if self.release_radio_beta.isChecked():
            return Emu68Version.V1_1_0_BETA_1
        if self.release_radio_pistorm5.isChecked():
            return Emu68Version.PISTORM5
        return Emu68Version.V26_0

    def _select_emu68_version(self, _button=None):
        self.set_emu68_version(self.get_emu68_version())

    def get_settings(self) -> dict:
        settings = self.advanced.get_settings(antenna=self.antenna_combo.currentData())
        settings["config_txt"].update(
            pcie=self.pcie_check.isChecked(),
            pcie_gen3=self.pcie_gen3_check.isChecked(),
            hdmi_dvi=self.hdmi_dvi_check.isChecked(),
        )
        return settings

    def set_settings(self, settings: Emu68BootSettings):
        config = settings.config_txt
        select_combo_by_data(self.antenna_combo, config.antenna.value)
        self.pcie_check.setChecked(config.pcie)
        self.pcie_gen3_check.setChecked(config.pcie_gen3)
        self.hdmi_dvi_check.setChecked(config.hdmi_dvi)
        self.advanced.set_settings(settings)
