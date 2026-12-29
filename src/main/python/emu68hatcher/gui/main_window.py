"""Main window with six freely accessible work areas."""

import sys
import zipfile
from pathlib import Path

from PySide6.QtCore import QEvent, QObject, Qt, QTimer
from PySide6.QtGui import QAction, QIcon, QKeySequence
from PySide6.QtWidgets import (
    QAbstractButton,
    QAbstractSpinBox,
    QApplication,
    QComboBox,
    QDialog,
    QFileDialog,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMainWindow,
    QMessageBox,
    QPlainTextEdit,
    QPushButton,
    QSpinBox,
    QStackedWidget,
    QVBoxLayout,
    QWidget,
)

from emu68hatcher import __version__
from emu68hatcher.builder.host.disk_info import normalise_device
from emu68hatcher.builder.host.download_catalog import get_emu68_boot_files
from emu68hatcher.builder.pipeline.configure_boot import pistorm5_config_txt
from emu68hatcher.builder.staging.scripts.generator import render_boot_partition_files
from emu68hatcher.config.boot_models import Emu68BootSettings
from emu68hatcher.config.constants import USB_STACKS
from emu68hatcher.config.display_models import CustomScreenMode, DisplayConfig
from emu68hatcher.config.loader import load_config, save_config
from emu68hatcher.config.schema import OutputType
from emu68hatcher.data.emu68_releases import card_release
from emu68hatcher.data.rom_detection import identify_kickstart
from emu68hatcher.gui.app_icon import find_app_icon
from emu68hatcher.gui.boot_preview import BootPreviewPane
from emu68hatcher.gui.configuration_controller import ConfigurationController
from emu68hatcher.gui.design import apply_design, style_sections
from emu68hatcher.gui.dialogs import BuildProgressDialog
from emu68hatcher.gui.preflight import validation_message
from emu68hatcher.gui.storage_controller import StorageController
from emu68hatcher.gui.tabs import (
    DisplayTab,
    Emu68Tab,
    KickstartTab,
    NetworkTab,
    OutputTab,
    PackagesTab,
    PartitionsTab,
    StartTab,
)
from emu68hatcher.gui.tabs.ags_tab import AGSTab
from emu68hatcher.gui.work_areas import (
    PAGE_DESCRIPTIONS,
    PAGE_LABELS,
    OverviewPage,
    SectionPage,
    StoragePage,
    SummaryPage,
    build_rail,
    scroll_page,
    scroll_to,
)
from emu68hatcher.utils.paths import get_downloads_dir


class MainWindow(QMainWindow):
    def __init__(self):
        super().__init__()
        self._loading_config = False
        self._build_active = False
        self.controller = ConfigurationController(self)
        self.storage_controller = StorageController(self)
        self.setup_ui()
        app = QApplication.instance()
        app.paletteChanged.connect(self._refresh_design)
        # here and not in launch_gui: the frozen app builds the window from app.py
        app.installEventFilter(_WheelGuard(app))
        self.resize(1200, 800)
        QTimer.singleShot(0, self.start_tab.check_for_updates)

    def setup_ui(self):
        self.setWindowTitle(f"Emu68 Hatcher {__version__}")
        self.setMinimumSize(800, 600)
        central = QWidget()
        central.setObjectName("workspace")
        self.setCentralWidget(central)
        body = QHBoxLayout(central)
        body.setContentsMargins(12, 12, 12, 0)
        body.setSpacing(0)
        rail, self.sidebar = build_rail()
        body.addWidget(rail)
        content = QWidget()
        layout = QVBoxLayout(content)
        layout.setContentsMargins(24, 12, 12, 12)
        layout.setSpacing(20)
        header = QVBoxLayout()
        header.setSpacing(6)
        self.page_title = QLabel()
        self.page_title.setProperty("heading", "page")
        self.page_description = QLabel()
        self.page_description.setProperty("tone", "muted")
        self.page_description.setWordWrap(True)
        header.addWidget(self.page_title)
        header.addWidget(self.page_description)
        layout.addLayout(header)
        self.stack = QStackedWidget()
        layout.addWidget(self.stack, 1)
        body.addWidget(content, 1)

        self.start_tab = StartTab()
        self.kickstart_tab = KickstartTab()
        self.emu68_tab = Emu68Tab()
        self.display_tab = DisplayTab()
        self.network_tab = NetworkTab()
        self.packages_tab = PackagesTab(
            kickstart_version=self.kickstart_tab.get_selected_version(),
            emu68_version=self.emu68_tab.get_emu68_version().value,
        )
        self.output_tab = OutputTab()
        self.partitions_tab = PartitionsTab(controller=self.storage_controller)
        self.ags_tab = AGSTab(controller=self.storage_controller)
        self.overview = SummaryPage()
        self.overview.summary_group.hide()
        self.review = SummaryPage()
        self.overview.destination_requested.connect(self.navigate)
        self.review.destination_requested.connect(self.navigate)
        self.display_tab.appearance_content.layout().addWidget(self.kickstart_tab.icons_group)
        self.storage_page = StoragePage(self.output_tab, self.partitions_tab, self.ags_tab)
        self.pages = {
            "overview": OverviewPage(self.overview, self.start_tab),
            "system": SectionPage(
                [
                    ("hardware", "Hardware & Emu68", self.emu68_tab),
                    ("amiga", "AmigaOS & files", self.kickstart_tab),
                    ("network", "Network", self.network_tab),
                ]
            ),
            "appearance": self.display_tab,
            "software": self.packages_tab,
            "storage": self.storage_page,
            "review": self.review,
        }
        self.page_widgets = {}
        for key, page in self.pages.items():
            widget = scroll_page(page) if key in {"overview", "storage", "review"} else page
            self.page_widgets[key] = widget
            self.stack.addWidget(widget)
        self.sidebar.currentRowChanged.connect(
            lambda row: (
                self.navigate(self.sidebar.item(row).data(Qt.ItemDataRole.UserRole))
                if row >= 0
                else None
            )
        )

        menu = self.menuBar().addMenu("File")
        for text, shortcut, callback in (
            ("Load Configuration…", QKeySequence.StandardKey.Open, self.open_config),
            ("Save Configuration…", QKeySequence.StandardKey.Save, self.save_config_file),
        ):
            action = QAction(text, self)
            action.setShortcut(shortcut)
            action.triggered.connect(callback)
            menu.addAction(action)
        self.build_btn = QPushButton("Build image")
        self.build_btn.clicked.connect(self.build_image)
        self.build_btn.setProperty("primary", True)
        preview_btn = QPushButton("Preview boot files…")
        preview_btn.clicked.connect(self.show_boot_preview)
        review_actions = QHBoxLayout()
        review_actions.addWidget(preview_btn)
        review_actions.addStretch()
        review_actions.addWidget(self.build_btn)
        self.review.content_layout.addLayout(review_actions)
        self.review.content_layout.addStretch()
        self.boot_preview = BootPreviewPane()
        self.boot_preview.hide()
        self.preview_dialog = QDialog(self)
        self.preview_dialog.setWindowTitle("Generated boot files")
        self.preview_dialog.resize(800, 650)
        QVBoxLayout(self.preview_dialog).addWidget(self.boot_preview)
        self.boot_preview.show()
        self.review_btn = QPushButton("Review && build")
        self.review_btn.setProperty("primary", True)
        self.review_btn.clicked.connect(lambda: self.navigate("review"))
        footer = QHBoxLayout()
        footer.addStretch()
        footer.addWidget(self.review_btn)
        layout.addLayout(footer)

        self.start_tab.catalog_changed.connect(self._refresh_catalog)
        self.start_tab.status_changed.connect(self.controller.invalidate)
        self.kickstart_tab.version_changed.connect(self.controller.set_os_version)
        self.emu68_tab.emu68_version_changed.connect(self.controller.set_release)
        self.kickstart_tab.set_emu68_version(self.emu68_tab.get_emu68_version())
        for radio in (
            self.network_tab.radio_none,
            self.network_tab.radio_roadshow,
            self.network_tab.radio_lwip_amiga,
            self.network_tab.radio_miamidx,
        ):
            radio.toggled.connect(self.controller.refresh_context)
        self.controller.refresh_context()
        self.output_tab.target_size_changed.connect(self.partitions_tab.set_auto_disk_size)
        self.output_tab.target_size_cleared.connect(
            lambda: self.partitions_tab.clear_target_size(self.output_tab.mode_img.isChecked())
        )
        self.output_tab.target_size_cleared.connect(self.controller.invalidate)
        self.storage_controller.changed.connect(self.controller.refresh_context)
        self.emu68_tab.rgb2rtg_check.toggled.connect(self._sync_rgb2rtg_display)
        self.emu68_tab.rgb2rtg_video.currentIndexChanged.connect(self._sync_rgb2rtg_display)
        self.packages_tab.selection_changed.connect(self.controller.invalidate)
        self.kickstart_tab.settings_changed.connect(self.controller.invalidate)
        self.kickstart_tab.asset_panel.state_changed.connect(self.controller.invalidate)
        self.kickstart_tab.asset_panel.rom_results.connect(self.controller.invalidate)
        self.kickstart_tab.asset_panel.adf_results.connect(self.controller.invalidate)
        # Adapters keep incomplete input in the existing controls; every edit invalidates review.
        for widget in central.findChildren(QWidget):
            if isinstance(widget, QLineEdit):
                widget.textChanged.connect(self.controller.invalidate)
            elif isinstance(widget, QPlainTextEdit) and not widget.isReadOnly():
                widget.textChanged.connect(self.controller.invalidate)
            elif isinstance(widget, QComboBox):
                widget.currentIndexChanged.connect(self.controller.invalidate)
            elif isinstance(widget, QSpinBox):
                widget.valueChanged.connect(self.controller.invalidate)
            elif isinstance(widget, QAbstractButton) and widget.isCheckable():
                widget.toggled.connect(self.controller.invalidate)
        self.output_tab.output_path.textChanged.connect(self._output_changed)
        self.output_tab.disk_combo.currentIndexChanged.connect(self._output_changed)
        self.output_tab.mode_buttons.buttonClicked.connect(self._output_changed)
        self.output_tab.sparse_cb.toggled.connect(self._output_changed)
        self.output_tab.verify_after_flash_cb.toggled.connect(self._output_changed)
        # a rescan re-selects the card with signals blocked
        self.output_tab.disks_ready.connect(self._output_changed)
        self._output_changed()
        self.controller.changed.connect(self.refresh_review)
        style_sections(central)
        apply_design(central, self.sidebar)
        self.navigate("overview")
        self.statusBar().showMessage("Ready")

    def _output_changed(self, *_args):
        if not self._loading_config:
            self.storage_controller.set_output(self.output_tab.get_config())

    def navigate(self, page, subpage="", field=""):
        if page not in self.pages:
            raise ValueError(f"Unknown work area: {page}")
        self.stack.setCurrentWidget(self.page_widgets[page])
        row = list(PAGE_LABELS).index(page)
        self.sidebar.blockSignals(True)
        self.sidebar.setCurrentRow(row)
        self.sidebar.blockSignals(False)
        self.page_title.setText(PAGE_LABELS[page])
        self.page_description.setText(PAGE_DESCRIPTIONS[page])
        target = self.pages[page]
        if subpage and hasattr(target, "navigate"):
            target.navigate(subpage)
        self.review_btn.setVisible(page != "review")
        if field:
            for owner in (
                self.output_tab,
                self.partitions_tab,
                self.ags_tab,
                self.kickstart_tab,
                self.emu68_tab,
                self.display_tab,
                self.network_tab,
            ):
                widget = getattr(owner, field, None)
                if isinstance(widget, QWidget):
                    widget.setFocus()
                    scroll_to(widget)
                    break
        if page in {"review", "overview"}:
            self.refresh_review()

    def refresh_review(self):
        if self._loading_config or self._build_active:
            return
        config, issues = self.controller.preflight()
        self.review.show_summary(self.controller.summary())
        for page in (self.overview, self.review):
            page.show_issues(issues)
        self.build_btn.setEnabled(config is not None)
        output = self.output_tab.get_config()
        self.build_btn.setText(
            "Write SD card"
            if output["type"] == OutputType.DEVICE.value
            else "Build image && write SD card"
            if output.get("flash_target")
            else "Build image"
        )
        for row, key in enumerate(PAGE_LABELS):
            relevant = [issue for issue in issues if issue.page == key]
            state = (
                "checking"
                if any(issue.severity == "pending" for issue in relevant)
                else (
                    "incomplete"
                    if any(issue.severity == "error" for issue in relevant)
                    else "warning"
                    if relevant
                    else ""
                )
            )
            self.sidebar.item(row).setToolTip(PAGE_LABELS[key] + (f" · {state}" if state else ""))
        if self.preview_dialog.isVisible():
            self._refresh_boot_files_preview()

    def _refresh_design(self, _palette):
        apply_design(self.centralWidget(), self.sidebar)

    def closeEvent(self, event):
        running = []
        for label, owner in (
            ("asset scans", self.kickstart_tab),
            ("disk scan", self.output_tab),
            ("extra content scan", self.partitions_tab),
            ("AGS source check", self.storage_controller),
            ("downloads", self.start_tab),
        ):
            if not owner.shutdown_workers():
                running.append(label)
        if running:
            self.statusBar().showMessage("Waiting for " + ", ".join(running))
            event.ignore()
            return
        super().closeEvent(event)

    def open_config(self):
        path, _ = QFileDialog.getOpenFileName(
            self, "Open Configuration", "", "JSON Files (*.json);;All Files (*)"
        )
        if path:
            self._load_config_file(path)

    def _load_config_file(self, path) -> bool:
        try:
            self.controller.load(load_config(Path(path)))
            self.statusBar().showMessage(f"Loaded: {path}")
            return True
        except Exception as error:
            QMessageBox.critical(
                self, "Error", f"Failed to load config: {validation_message(error)}"
            )
            return False

    def start_from_cli(self, config: str | None, target: str | None, build: bool) -> None:
        """command line start: load a config, pick an SD card, go to the build"""
        if config and not self._load_config_file(config):
            return
        if not target:
            if build:
                self._build_when_ready()
            return

        def picked():
            self.output_tab.disks_ready.disconnect(picked)
            if self.output_tab.disk_combo.currentData() is None:
                QMessageBox.warning(
                    self, "SD card", f"{target} is not in the list of removable disks."
                )
                return
            if build:
                self._build_when_ready()

        self.output_tab.disks_ready.connect(picked)
        self.output_tab.select_disk(target)

    def _build_when_ready(self) -> None:
        # the rom/media scans and the ags check that a load starts must finish first
        _, issues = self.controller.preflight()
        if any(issue.severity == "pending" for issue in issues):
            QTimer.singleShot(500, self._build_when_ready)
            return
        self.navigate("review")
        self.build_image()

    def _unsaved_settings(self) -> list[str]:
        """settings the schema cannot hold yet, so Save would drop them"""
        lost = []
        if not self.output_tab.get_config().get("path"):
            lost.append(
                "No image file or SD card is selected, so the output settings are left out."
            )
        try:
            wifi = self.network_tab.get_wifi_config()
        except ValueError:
            wifi = None
        if self.network_tab.wifi_ssid.text().strip() and wifi is None:
            lost.append(
                "The WiFi password needs 8-63 characters, so the WiFi settings are left out."
            )
        return lost

    def save_config_file(self):
        lost = self._unsaved_settings()
        if lost:
            reply = QMessageBox.question(
                self,
                "Save Configuration",
                "\n".join(lost) + "\n\nSave the other settings anyway?",
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                QMessageBox.StandardButton.No,
            )
            if reply != QMessageBox.StandardButton.Yes:
                return
        path, _ = QFileDialog.getSaveFileName(
            self, "Save Configuration", "emu68-config.json", "JSON Files (*.json);;All Files (*)"
        )
        if not path:
            return
        try:
            save_config(self.controller.snapshot(), Path(path))
            self.statusBar().showMessage(f"Saved: {path}")
        except Exception as error:
            QMessageBox.critical(
                self, "Error", f"Failed to save config: {validation_message(error)}"
            )

    def _current_boot_rom_filename(self):
        for status, _name, _version, _model, path in self.kickstart_tab.asset_panel.results["roms"]:
            if status == "boot":
                info = identify_kickstart(Path(path))
                return (info.get("fat32_name") or "kick.rom") if info else "kick.rom"
        return "kick.rom"

    def _render_boot_files_preview(self):
        display = self.display_tab.get_config()
        screen_mode = display.get("hdmi_mode") or "1280*720-50"
        custom_cvt = ""
        if screen_mode == "Custom":
            custom_cvt = CustomScreenMode(
                **{
                    key: display[key]
                    for key in (
                        "width",
                        "height",
                        "framerate",
                        "aspect_ratio",
                        "margins",
                        "interlace",
                        "reduced_blanking",
                    )
                }
            ).to_cvt_string()
        rgb = self.emu68_tab.get_rgb2rtg()
        return render_boot_partition_files(
            screen_mode=screen_mode,
            custom_cvt=custom_cvt,
            rom_filename=self._current_boot_rom_filename(),
            emu68_version=self.emu68_tab.get_emu68_version().value,
            usb_otg=bool(USB_STACKS & set(self.packages_tab.resolution.selected)),
            boot_settings=self._collect_emu68_boot_settings(),
            rgb2rtg_video=rgb.video if rgb.enabled else None,
        )

    def _sync_rgb2rtg_display(self, _value=None):
        if self._loading_config:
            return
        settings = self.emu68_tab.get_rgb2rtg()
        self.display_tab.set_rgb2rtg_video(settings.video if settings.enabled else None)
        self.controller.refresh_context()

    def _collect_emu68_boot_settings(self):
        settings = self.emu68_tab.get_settings()
        settings["config_txt"].update(self.display_tab.get_emu68_boot_settings())
        return Emu68BootSettings.model_validate(settings)

    def _render_own_config_preview(self) -> dict[str, str] | None:
        """the archive's config.txt with the settings applied; None without a cached zip"""
        version = self.emu68_tab.get_emu68_version().value
        item = next(item for item in get_emu68_boot_files(version) if item.name == "emu68_boot")
        path = get_downloads_dir() / item.name / item.filename
        if not path.is_file():
            return None
        with zipfile.ZipFile(path) as archive:
            source = archive.read("config.txt").decode("utf-8", errors="replace")
        display = self.display_tab.get_config()
        hdmi_mode = display.get("hdmi_mode", "1280*720-50")
        custom = (
            {
                key: display[key]
                for key in (
                    "width",
                    "height",
                    "framerate",
                    "aspect_ratio",
                    "margins",
                    "interlace",
                    "reduced_blanking",
                )
            }
            if hdmi_mode == "Custom"
            else None
        )
        text = pistorm5_config_txt(
            source,
            self._collect_emu68_boot_settings(),
            DisplayConfig(hdmi_mode=hdmi_mode, custom=custom),
        )
        return {"config.txt": text}

    def _refresh_boot_files_preview(self):
        release = card_release(self.emu68_tab.get_emu68_version().value)
        try:
            if release.config is None:
                files = self._render_boot_files_preview()
            elif (files := self._render_own_config_preview()) is None:
                self.boot_preview.set_error(
                    f"{release.name} boots with the config.txt from its boot archive. "
                    "Hatcher applies the settings of this tab and the HDMI mode under Display "
                    "during the build; the preview needs the archive in the download cache."
                )
                return
            self.boot_preview.set_files(files)
        except Exception as error:
            self.boot_preview.set_error(f"Preview unavailable:\n{validation_message(error)}")

    def show_boot_preview(self):
        self._refresh_boot_files_preview()
        self.preview_dialog.show()
        self.preview_dialog.raise_()

    def _refresh_catalog(self):
        self.packages_tab.refresh_catalog()
        removed = self.kickstart_tab.refresh_catalog()
        if removed:
            self.packages_tab.catalog_notice.setText(
                self.packages_tab.catalog_notice.text()
                + "\nPreviously selected locales are no longer available: "
                + ", ".join(removed)
            )
        self.network_tab._refresh_roadshow_status()
        self.controller.refresh_context()
        self.controller.invalidate()

    def build_image(self):
        if self._build_active:
            return
        if self.stack.currentWidget() is not self.page_widgets["review"]:
            self.navigate("review")
            return
        snapshot, issues = self.controller.preflight()
        self.refresh_review()
        if snapshot is None:
            QMessageBox.warning(self, "Build checks", "\n".join(issue.message for issue in issues))
            return
        output = snapshot.output
        device = str(output.path) if output.type == OutputType.DEVICE else output.flash_target
        disk = self.output_tab.selected_disk()
        if device and (disk is None or normalise_device(disk.device) != normalise_device(device)):
            QMessageBox.warning(
                self, "SD card", "Refresh the disk list and pick the SD card again."
            )
            return
        expected_disk = (disk.name, disk.size_bytes) if device else None
        image = "" if output.type == OutputType.DEVICE else f"Output: {output.path}\n"
        target = f"SD card: {disk.display_label}\n" if device else ""
        warning = "\nThe selected SD card will be erased." if device else ""
        reply = QMessageBox.question(
            self,
            "Start build",
            f"{image}{target}Capacity: {snapshot.partitions.disk_size / 1024**3:.2f} GiB{warning}\n\nContinue?",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No,
        )
        if reply != QMessageBox.StandardButton.Yes:
            return
        self._build_active = True
        self.build_btn.setEnabled(False)
        self.start_tab.set_catalog_build_active(True)
        try:
            dialog = BuildProgressDialog(
                snapshot.model_copy(deep=True), self, expected_disk=expected_disk
            )
            dialog.start_build()
            dialog.exec()
            self.statusBar().showMessage(
                "Build complete" if dialog.success else "Build cancelled or failed"
            )
        finally:
            self._build_active = False
            self.start_tab.set_catalog_build_active(False)
            self.refresh_review()


class _WheelGuard(QObject):
    """hand wheel events over spin boxes and combos to the parent so the page scrolls"""

    def eventFilter(self, obj, event):
        # qt hands focus to a WheelFocus widget before any filter sees the wheel event
        if event.type() == QEvent.Type.Polish and isinstance(obj, (QAbstractSpinBox, QComboBox)):
            obj.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        if event.type() == QEvent.Type.Wheel and isinstance(obj, (QAbstractSpinBox, QComboBox)):
            # a resent event is not spontaneous, so Qt does not propagate it by itself
            parent = obj.parentWidget()
            while parent is not None:
                event.ignore()
                QApplication.sendEvent(parent, event)
                if event.isAccepted():
                    break
                parent = parent.parentWidget()
            return True
        return False


def launch_gui(options=None):
    app = QApplication(sys.argv)
    app.setApplicationName("Emu68 Hatcher")
    app.setApplicationVersion(__version__)
    icon_path = find_app_icon()
    if icon_path and sys.platform != "darwin":  # macos takes the icon from the bundle
        app.setWindowIcon(QIcon(str(icon_path)))
    window = MainWindow()
    window.show()
    if options is not None:
        QTimer.singleShot(0, lambda: window.start_from_cli(*options))
    sys.exit(app.exec())


if __name__ == "__main__":
    launch_gui()
