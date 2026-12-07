from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import Qt, Signal
from PySide6.QtGui import QPixmap
from PySide6.QtWidgets import (
    QDialog,
    QFileDialog,
    QFrame,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QScrollArea,
    QStackedWidget,
    QVBoxLayout,
    QWidget,
)

from app import __version__
from app.core.runtime import find_ffmpeg_dir, find_qjs, resource_path
from app.ui.widgets import ChevronComboBox, ElideLabel, Spinner, ToggleSwitch


class SettingsDialog(QDialog):
    themeChanged = Signal(str)
    outputDirectoryChanged = Signal(str)
    autoUpdatesChanged = Signal(bool)
    checkUpdatesRequested = Signal()
    viewUpdateRequested = Signal()

    BASE_WIDTH = 560
    BASE_HEIGHT = 620

    def __init__(
        self,
        theme_mode: str,
        output_dir: Path,
        auto_updates: bool = True,
        parent=None,
    ) -> None:
        super().__init__(parent)
        self.output_dir = Path(output_dir)
        self.setWindowTitle("Настройки CFORMA")
        self.setModal(True)
        self.setMinimumSize(450, 340)
        self.resize(self.BASE_WIDTH, min(self.BASE_HEIGHT, self.screen().availableGeometry().height() - 48))
        self.setWindowFlag(Qt.WindowContextHelpButtonHint, False)

        shell = QVBoxLayout(self)
        shell.setContentsMargins(0, 0, 0, 0)
        shell.setSpacing(0)
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.NoFrame)
        content = QWidget()
        content.setObjectName("Canvas")
        scroll.setWidget(content)
        self.pages = QStackedWidget()
        self.pages.addWidget(scroll)
        shell.addWidget(self.pages, 1)
        root = QVBoxLayout(content)
        root.setContentsMargins(24, 18, 24, 0)
        root.setSpacing(0)

        heading = QLabel("Настройки")
        heading.setObjectName("PageTitle")
        root.addWidget(heading)
        root.addSpacing(22)

        # Appearance
        root.addWidget(self._section_label("Внешний вид"))
        root.addSpacing(10)
        appearance_row = QHBoxLayout()
        appearance_row.setSpacing(12)
        theme_text = QLabel("Тема")
        theme_text.setObjectName("Soft")
        appearance_row.addWidget(theme_text)
        appearance_row.addStretch()
        self.theme_combo = ChevronComboBox()
        self.theme_combo.setFixedWidth(170)
        self.theme_combo.addItem("Системная", "system")
        self.theme_combo.addItem("Тёмная", "dark")
        self.theme_combo.addItem("Светлая", "light")
        self._select(self.theme_combo, theme_mode)
        self.theme_combo.currentIndexChanged.connect(
            lambda: self.themeChanged.emit(str(self.theme_combo.currentData()))
        )
        appearance_row.addWidget(self.theme_combo)
        root.addLayout(appearance_row)

        root.addSpacing(12)
        root.addWidget(self._divider())
        root.addSpacing(12)

        # Downloads
        root.addWidget(self._section_label("Загрузки"))
        root.addSpacing(10)
        folder_row = QHBoxLayout()
        folder_row.setSpacing(10)
        folder_caption = QLabel("Папка по умолчанию")
        folder_caption.setObjectName("Soft")
        folder_row.addWidget(folder_caption)
        folder_row.addStretch()
        self.folder_value = ElideLabel(str(self.output_dir))
        self.folder_value.setObjectName("Muted")
        self.folder_value.setMaximumWidth(205)
        folder_row.addWidget(self.folder_value, 2)
        change_folder = QPushButton("Изменить")
        change_folder.setObjectName("TextButton")
        change_folder.clicked.connect(self._choose_folder)
        folder_row.addWidget(change_folder)
        root.addLayout(folder_row)

        root.addSpacing(12)
        root.addWidget(self._divider())
        root.addSpacing(12)

        # Updates
        update_heading = QHBoxLayout()
        update_heading.addWidget(self._section_label("Обновления"), 1)
        self.check_button = QPushButton("Проверить обновления")
        self.check_button.setObjectName("LinkButton")
        self.check_button.setCursor(Qt.PointingHandCursor)
        self.check_button.clicked.connect(self.checkUpdatesRequested.emit)
        update_heading.addWidget(self.check_button)
        root.addLayout(update_heading)
        root.addSpacing(10)
        update_row = QHBoxLayout()
        update_row.setSpacing(12)
        update_label = QLabel("Автоматически проверять обновления")
        update_label.setObjectName("Soft")
        update_row.addWidget(update_label)
        update_row.addStretch()
        self.auto_update = ToggleSwitch()
        self.auto_update.setChecked(bool(auto_updates))
        self.auto_update.toggled.connect(self.autoUpdatesChanged.emit)
        update_row.addWidget(self.auto_update)
        root.addLayout(update_row)

        root.addSpacing(6)
        check_row = QHBoxLayout()
        self.update_spinner = Spinner()
        check_row.addWidget(self.update_spinner)
        self.update_result = QLabel()
        self.update_result.setObjectName("Muted")
        self.update_result.setWordWrap(True)
        self.update_result.setTextFormat(Qt.PlainText)
        check_row.addWidget(self.update_result, 1)
        self.view_update = QPushButton("Об обновлении")
        self.view_update.setObjectName("LinkButton")
        self.view_update.clicked.connect(self.viewUpdateRequested.emit)
        self.view_update.hide()
        check_row.addWidget(self.view_update)
        root.addLayout(check_row)

        root.addSpacing(16)
        root.addWidget(self._divider())
        root.addSpacing(16)

        # About — no duplicated publisher line.
        about_row = QHBoxLayout()
        about_row.setSpacing(13)
        icon = QLabel()
        icon.setFixedSize(44, 44)
        icon_path = resource_path("app", "assets", "cforma_mark.png")
        if icon_path.exists():
            pix = QPixmap(str(icon_path))
            if not pix.isNull():
                icon.setPixmap(pix.scaled(44, 44, Qt.KeepAspectRatio, Qt.SmoothTransformation))
        about_row.addWidget(icon)

        about_text = QVBoxLayout()
        about_text.setSpacing(2)
        name = QLabel("CFORMA")
        name.setObjectName("AboutTitle")
        version = QLabel(f"Версия {__version__}")
        version.setObjectName("AboutMeta")
        copyright_text = QLabel("Developed by Insight")
        copyright_text.setObjectName("AboutMeta")
        about_text.addWidget(name)
        about_text.addWidget(version)
        about_text.addWidget(copyright_text)
        about_row.addLayout(about_text)
        about_row.addStretch()
        root.addLayout(about_row)

        root.addSpacing(16)
        self.diagnostics_toggle = QPushButton("Диагностика")
        self.diagnostics_toggle.setObjectName("DisclosureButton")
        self.diagnostics_toggle.clicked.connect(self._open_diagnostics)
        root.addWidget(self.diagnostics_toggle, 0, Qt.AlignLeft)
        root.addStretch()

        diagnostics_page = QWidget()
        diagnostics_page.setObjectName("Canvas")
        diagnostic_layout = QVBoxLayout(diagnostics_page)
        diagnostic_layout.setContentsMargins(24, 18, 24, 0)
        diagnostic_layout.setSpacing(16)
        self.back_button = QPushButton("←  Настройки")
        self.back_button.setAccessibleName("Назад в настройки")
        self.back_button.setObjectName("TextButton")
        self.back_button.clicked.connect(self._close_diagnostics)
        diagnostic_layout.addWidget(self.back_button, 0, Qt.AlignLeft)
        diagnostic_title = QLabel("Диагностика")
        diagnostic_title.setObjectName("PageTitle")
        diagnostic_layout.addWidget(diagnostic_title)
        panel = QFrame()
        panel.setObjectName("DiagnosticsPanel")
        panel_layout = QVBoxLayout(panel)
        panel_layout.setContentsMargins(16, 10, 16, 10)
        panel_layout.addWidget(self._component_row("FFmpeg и ffprobe", find_ffmpeg_dir() is not None))
        panel_layout.addWidget(self._component_row("QuickJS", find_qjs() is not None))
        diagnostic_layout.addWidget(panel)
        diagnostic_layout.addStretch()
        self.pages.addWidget(diagnostics_page)

        buttons = QHBoxLayout()
        buttons.setContentsMargins(24, 10, 24, 18)
        buttons.addStretch()
        done = QPushButton("Готово")
        done.setObjectName("Secondary")
        done.setFixedWidth(88)
        done.clicked.connect(self.accept)
        buttons.addWidget(done)
        shell.addLayout(buttons)

    @staticmethod
    def _section_label(text: str) -> QLabel:
        label = QLabel(text)
        label.setObjectName("SectionTitle")
        return label

    @staticmethod
    def _divider() -> QFrame:
        line = QFrame()
        line.setObjectName("SettingsDivider")
        line.setFixedHeight(1)
        return line

    @staticmethod
    def _component_row(title: str, available: bool) -> QWidget:
        row = QWidget()
        row.setFixedHeight(30)
        layout = QHBoxLayout(row)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(8)

        marker = QLabel("●")
        marker.setObjectName("StatusDotReady" if available else "StatusDotMissing")
        marker.setFixedWidth(10)
        layout.addWidget(marker)

        name = QLabel(title)
        name.setObjectName("Soft")
        layout.addWidget(name)
        layout.addStretch()

        state = QLabel("Готов" if available else "Не найден")
        state.setObjectName("StatusReady" if available else "StatusMissing")
        layout.addWidget(state)
        return row

    def _choose_folder(self) -> None:
        directory = QFileDialog.getExistingDirectory(self, "Папка загрузок", str(self.output_dir))
        if not directory:
            return
        self.output_dir = Path(directory)
        self.folder_value.setText(str(self.output_dir))
        self.outputDirectoryChanged.emit(str(self.output_dir))

    def _open_diagnostics(self) -> None:
        self.pages.setCurrentIndex(1)
        self.back_button.setFocus()

    def _close_diagnostics(self) -> None:
        self.pages.setCurrentIndex(0)
        self.diagnostics_toggle.setFocus()

    def set_update_status(self, state: str, message: str, detail: str = "", *, available: bool = False) -> None:
        if state == "checking":
            self.update_spinner.start()
        else:
            self.update_spinner.stop()
        self.update_result.setText(message)
        self.update_result.setToolTip(detail)
        self.update_result.setAccessibleDescription(detail)
        self.check_button.setEnabled(state != "checking")
        self.check_button.setText("Повторить" if state == "failed" else "Проверить обновления")
        self.view_update.setVisible(available or state == "available")

    @staticmethod
    def _select(combo: ChevronComboBox, value: str) -> None:
        for index in range(combo.count()):
            if combo.itemData(index) == value:
                combo.setCurrentIndex(index)
                return
