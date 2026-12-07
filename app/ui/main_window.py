from __future__ import annotations

import time
from pathlib import Path

from packaging.version import InvalidVersion, Version
from PySide6.QtCore import Qt, QThread, QTimer
from PySide6.QtGui import QGuiApplication, QIcon, QKeySequence, QPixmap, QShortcut
from PySide6.QtWidgets import (
    QApplication,
    QFileDialog,
    QFrame,
    QFormLayout,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMainWindow,
    QProgressBar,
    QPushButton,
    QSizePolicy,
    QScrollArea,
    QStackedWidget,
    QSystemTrayIcon,
    QVBoxLayout,
    QWidget,
)

from app import __version__
from app.core.downloader import DownloadWorker
from app.core.extractor import ExtractWorker, ThumbnailWorker
from app.core.formatting import format_duration, format_eta, human_bytes, human_speed
from app.core.media import MediaInfo
from app.core.runtime import app_settings, find_ffmpeg_dir, open_path, resource_path
from app.core.runtime_manager import MediaRuntimeInstallWorker
from app.core.update_apply import can_self_update, launch_self_update
from app.core.update_service import (
    UpdateCheckWorker,
    UpdateDownloadWorker,
    UpdateInfo,
    updates_configured,
)
from app.ui.settings_dialog import SettingsDialog
from app.ui.theme import Theme, apply_theme, resolve_theme
from app.ui.update_dialog import UpdateDialog
from app.ui.widgets import (
    BottomSheet,
    ChevronComboBox,
    ElideLabel,
    GlowButton,
    MediaArtwork,
    ModeSelector,
    PreviewLabel,
    SettingsButton,
    Spinner,
    Toast,
)


class MainWindow(QMainWindow):
    """Downloader workspace within the CFORMA media toolkit."""

    WINDOW_WIDTH = 1040
    WINDOW_HEIGHT = 718
    UPDATE_INTERVAL_MS = 6 * 60 * 60 * 1000
    UPDATE_RETRY_MS = 15 * 60 * 1000

    def __init__(self) -> None:
        super().__init__()

        self.settings = app_settings()
        self.media: MediaInfo | None = None
        self.extract_worker: ExtractWorker | None = None
        self.thumbnail_worker: ThumbnailWorker | None = None
        self.download_worker: DownloadWorker | None = None
        self.update_check_worker: UpdateCheckWorker | None = None
        self.update_download_worker: UpdateDownloadWorker | None = None
        self.update_info: UpdateInfo | None = None
        self.settings_dialog: SettingsDialog | None = None
        self._update_status = ("idle", "", "")
        self._current_theme: Theme | None = None
        self.update_dialog: UpdateDialog | None = None
        self.runtime_bootstrap_worker: MediaRuntimeInstallWorker | None = None
        self._update_tray: QSystemTrayIcon | None = None
        self.last_download_path: Path | None = None
        self.output_dir = Path(self.settings.value("output_dir", str(Path.home() / "Downloads")))
        self.theme_mode = str(self.settings.value("theme", "system"))
        self.auto_updates = self._setting_bool("auto_updates", True)
        self._known_update = ""
        self._open_update_when_checked = False
        self._update_timer = QTimer(self)
        self._update_timer.setSingleShot(True)
        self._update_timer.timeout.connect(self._auto_update_check)
        self._ready_update: str | None = None
        self._install_timer = QTimer(self)
        self._install_timer.setInterval(400)
        self._install_timer.timeout.connect(self._refresh_install_state)
        self._pending_download_after_runtime = False
        self._runtime_phase = ""
        self._runtime_bytes: tuple[int, int] | None = None
        self._cancel_requested = False
        self._direct_connection = False
        self._queued_retry: bool | None = None
        self._activity_started = 0.0
        self._elapsed_timer = QTimer(self)
        self._elapsed_timer.setInterval(1000)
        self._elapsed_timer.timeout.connect(self._update_elapsed)
        self._closing = False
        self._close_timer = QTimer(self)
        self._close_timer.setInterval(200)
        self._close_timer.timeout.connect(self.close)

        self.setWindowTitle("CFORMA")
        self.setMinimumSize(720, 440)
        available = self.screen().availableGeometry()
        self.resize(min(self.WINDOW_WIDTH, available.width()), min(self.WINDOW_HEIGHT, available.height() - 48))
        self.setAcceptDrops(True)

        icon_path = resource_path("app", "assets", "cforma.ico")
        if icon_path.exists():
            self.setWindowIcon(QIcon(str(icon_path)))

        self._build_ui()
        self._set_primary_step("analyze")
        self._restore_settings()
        self._apply_theme()
        self._connect_system_theme_listener()
        self._install_shortcuts()
        self.url_input.setFocus()
        self._restore_update_badge()
        self._schedule_update_check()
        self._schedule_media_runtime_bootstrap()

    # ------------------------------------------------------------------ UI

    def _build_ui(self) -> None:
        root = QWidget()
        root.setObjectName("Root")
        self.setCentralWidget(root)

        outer = QVBoxLayout(root)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(0)
        header = self._build_header()
        self.masthead = header
        outer.addWidget(header)

        # Shorter desktop work areas can scroll without hiding the file actions.
        scroll = QScrollArea()
        scroll.setFrameShape(QFrame.NoFrame)
        scroll.setWidgetResizable(True)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        canvas = QWidget()
        canvas.setObjectName("Canvas")
        content = self.content_layout = QVBoxLayout(canvas)
        content.setContentsMargins(28, 20, 28, 18)
        content.setSpacing(0)
        title = self.page_title = QLabel("Загрузка медиа")
        title.setObjectName("PageTitle")
        content.addWidget(title)
        content.addSpacing(2)
        intro = self.page_intro = QLabel("Скачивайте видео и аудио с YouTube, VK Видео, Rutube и других сайтов.")
        intro.setObjectName("Muted")
        intro.setWordWrap(True)
        content.addWidget(intro)
        content.addLayout(self._build_url_row())

        body = self.panel_layout = QHBoxLayout()
        body.setSpacing(14)
        body.addWidget(self._build_media_pane(), 3)
        body.addWidget(self._build_control_pane(), 2)
        content.addLayout(body, 1)
        scroll.setWidget(canvas)
        outer.addWidget(scroll, 1)
        self.action_bar = self._build_action_bar()
        outer.addWidget(self.action_bar)

        self.toast = Toast(root)
        self.bottom_sheet = BottomSheet(root)
        self.bottom_sheet.opened.connect(header.setDisabled)
        self.bottom_sheet.opened.connect(scroll.setDisabled)
        self.bottom_sheet.opened.connect(self.action_bar.setDisabled)
        self.bottom_sheet.downloadRetryRequested.connect(self._retry_download)
        self._fit_workspace()

    def _build_header(self) -> QWidget:
        header = QFrame()
        header.setObjectName("Masthead")
        header.setFixedHeight(68)
        layout = QHBoxLayout(header)
        layout.setContentsMargins(28, 0, 28, 0)
        layout.setSpacing(11)

        self.logo = QLabel()
        self.logo.setFixedSize(38, 38)
        self._load_logo()
        layout.addWidget(self.logo)
        lockup = QVBoxLayout()
        lockup.setSpacing(0)
        lockup.setAlignment(Qt.AlignVCenter)
        brand = QLabel("CFORMA")
        brand.setObjectName("Brand")
        lockup.addWidget(brand)
        descriptor = QLabel("M E D I A   T O O L K I T")
        descriptor.setObjectName("Descriptor")
        lockup.addWidget(descriptor)
        layout.addLayout(lockup)
        layout.addStretch()

        self.update_button = GlowButton("Обновить")
        self.update_button.setObjectName("UpdateButton")
        self.update_button.setVisible(False)
        self.update_button.clicked.connect(self._show_update_dialog)
        layout.addWidget(self.update_button)

        self.settings_button = SettingsButton()
        self.settings_button.clicked.connect(self._show_settings)
        layout.addWidget(self.settings_button)
        return header

    def _build_url_row(self) -> QHBoxLayout:
        row = QHBoxLayout()
        row.setSpacing(8)

        self.url_input = QLineEdit()
        self.url_input.setPlaceholderText("Ссылка на видео или аудио")
        self.url_input.setAccessibleName("Ссылка на видео или аудио")
        self.url_input.setToolTip("Перейти к ссылке — Ctrl+L")
        self.url_input.setClearButtonEnabled(True)
        self.url_input.returnPressed.connect(self.analyze_url)
        self.url_input.textChanged.connect(self._source_edited)
        row.addWidget(self.url_input, 1)

        self.paste_button = QPushButton("Вставить")
        self.paste_button.setObjectName("PasteButton")
        self.paste_button.setCursor(Qt.PointingHandCursor)
        self.paste_button.clicked.connect(self.paste_clipboard)
        row.addWidget(self.paste_button)

        self.analyze_button = GlowButton("Анализировать", glow=True)
        self.analyze_button.setObjectName("Primary")
        self.analyze_button.setMinimumWidth(140)
        self.analyze_button.clicked.connect(self.analyze_url)
        row.addWidget(self.analyze_button)
        return row

    def _build_media_pane(self) -> QWidget:
        pane = QFrame()
        pane.setObjectName("WorkspacePanel")
        layout = QVBoxLayout(pane)
        layout.setContentsMargins(20, 18, 20, 18)
        layout.setSpacing(12)
        title = QLabel("Предпросмотр")
        title.setObjectName("SectionTitle")
        layout.addWidget(title)

        self.media_stack = QStackedWidget()
        self.media_stack.addWidget(self._build_empty_media_page())
        self.media_stack.addWidget(self._build_result_media_page())
        self.media_stack.setCurrentIndex(0)
        layout.addWidget(self.media_stack, 1)
        return pane

    def _build_empty_media_page(self) -> QWidget:
        page = QWidget()
        layout = QVBoxLayout(page)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)
        self.empty_artwork = MediaArtwork()
        layout.addWidget(self.empty_artwork, 1)
        layout.addSpacing(12)
        title = self.empty_title = QLabel("Добавьте ссылку")
        title.setObjectName("MediaTitle")
        layout.addWidget(title)
        layout.addSpacing(2)
        hint = self.empty_hint = QLabel("Можно перетащить её прямо в окно.")
        hint.setObjectName("Muted")
        hint.setWordWrap(True)
        layout.addWidget(hint)
        return page

    def _build_result_media_page(self) -> QWidget:
        page = QWidget()
        layout = QVBoxLayout(page)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(7)

        self.preview = PreviewLabel()
        self.preview.setObjectName("Preview")
        self.preview.setText("Загрузка превью…")
        self.preview.setMinimumHeight(140)
        self.preview.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Expanding)
        layout.addWidget(self.preview, 1)
        layout.addSpacing(3)

        self.video_title = ElideLabel()
        self.video_title.setObjectName("MediaTitle")
        layout.addWidget(self.video_title)

        # Production-style metadata: one compact line, no API-looking repetition.
        self.video_meta = ElideLabel()
        self.video_meta.setObjectName("Muted")
        layout.addWidget(self.video_meta)
        return page

    def _build_control_pane(self) -> QWidget:
        pane = QFrame()
        pane.setObjectName("WorkspacePanel")
        pane.setMinimumWidth(295)
        layout = QVBoxLayout(pane)
        layout.setContentsMargins(20, 18, 20, 18)
        layout.setSpacing(0)
        title = QLabel("Параметры")
        title.setObjectName("SectionTitle")
        layout.addWidget(title)
        layout.addSpacing(14)

        self.form = QFormLayout()
        self.form.setFieldGrowthPolicy(QFormLayout.AllNonFixedFieldsGrow)
        self.form.setLabelAlignment(Qt.AlignLeft | Qt.AlignVCenter)
        self.form.setHorizontalSpacing(8)
        self.form.setVerticalSpacing(9)
        layout.addLayout(self.form)

        label = QLabel("Формат")
        label.setObjectName("FieldLabel")
        self.mode_selector = ModeSelector()
        self.mode_selector.modeChanged.connect(self._on_mode_changed)
        self.form.addRow(label, self.mode_selector)

        self.quality_label = QLabel("Качество")
        self.quality_label.setObjectName("FieldLabel")
        self.quality_combo = ChevronComboBox()
        self.quality_combo.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Fixed)
        self.quality_combo.addItem("Доступно после анализа", None)
        self.quality_combo.setEnabled(False)
        self.quality_combo.currentTextChanged.connect(self.quality_combo.setToolTip)
        self.quality_combo.currentIndexChanged.connect(self._quality_changed)
        self.quality_label.setBuddy(self.quality_combo)
        self.form.addRow(self.quality_label, self.quality_combo)

        layout.addStretch()
        return pane

    def _build_action_bar(self) -> QWidget:
        bar = QFrame()
        bar.setObjectName("Masthead")
        row = QHBoxLayout(bar)
        row.setContentsMargins(28, 12, 28, 12)
        row.setSpacing(18)
        self.state_stack = QStackedWidget()
        self.state_stack.addWidget(self._build_ready_state())
        self.state_stack.addWidget(self._build_progress_state())
        self.state_stack.addWidget(self._build_success_state())
        self.state_stack.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Expanding)
        row.addWidget(self.state_stack, 1)

        self.action_stack = QStackedWidget()
        self.action_stack.setFixedSize(160, 46)
        self.download_button = GlowButton("Скачать", glow=True)
        self.download_button.setObjectName("Primary")
        self.download_button.setEnabled(False)
        self.download_button.clicked.connect(self.start_download)
        self.action_stack.addWidget(self.download_button)
        self.cancel_button = QPushButton("Отменить загрузку")
        self.cancel_button.setObjectName("Primary")
        self.cancel_button.setCursor(Qt.PointingHandCursor)
        self.cancel_button.clicked.connect(self.cancel_download)
        self.action_stack.addWidget(self.cancel_button)
        row.addWidget(self.action_stack)
        self.action_stack.hide()
        bar.setFixedHeight(86)
        return bar

    def _build_ready_state(self) -> QWidget:
        page = QWidget()
        row = QHBoxLayout(page)
        row.setContentsMargins(0, 0, 0, 0)
        row.setSpacing(14)
        layout = QVBoxLayout()
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(4)
        layout.setAlignment(Qt.AlignVCenter)
        self.ready_title = QLabel("Папка загрузок")
        self.ready_title.setObjectName("Strong")
        self.ready_title.setWordWrap(True)
        self.folder_value = ElideLabel(str(self.output_dir))
        self.folder_value.setObjectName("Muted")
        layout.addWidget(self.ready_title)
        layout.addWidget(self.folder_value)
        row.addLayout(layout, 1)
        self.folder_button = QPushButton("Изменить папку")
        self.folder_button.setObjectName("Secondary")
        self.folder_button.setCursor(Qt.PointingHandCursor)
        self.folder_button.clicked.connect(self.choose_output_dir)
        row.addWidget(self.folder_button)
        return page

    def _build_progress_state(self) -> QWidget:
        page = QWidget()
        page.setObjectName("DownloadState")
        layout = QVBoxLayout(page)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(5)
        layout.setAlignment(Qt.AlignVCenter)

        header = QHBoxLayout()
        header.setSpacing(7)
        self.activity_spinner = Spinner()
        header.addWidget(self.activity_spinner)
        self.status_label = ElideLabel()
        self.status_label.setObjectName("Strong")
        header.addWidget(self.status_label, 1)
        self.percent_label = QLabel()
        self.percent_label.setObjectName("Percent")
        self.percent_label.setMinimumWidth(self.percent_label.fontMetrics().horizontalAdvance("≈ 100%") + 8)
        self.percent_label.setAlignment(Qt.AlignRight | Qt.AlignVCenter)
        header.addWidget(self.percent_label)
        layout.addLayout(header)

        self.progress = QProgressBar()
        self.progress.setRange(0, 100)
        self.progress.setValue(0)
        self.progress.setTextVisible(False)
        self.progress.setAccessibleName("Прогресс текущей операции")
        policy = self.progress.sizePolicy()
        policy.setRetainSizeWhenHidden(True)
        self.progress.setSizePolicy(policy)
        layout.addWidget(self.progress)

        detail_row = QHBoxLayout()
        detail_row.setSpacing(6)
        self.stats_label = ElideLabel()
        self.stats_label.setObjectName("Muted")
        detail_row.addWidget(self.stats_label, 1)
        self.elapsed_label = QLabel()
        self.elapsed_label.setObjectName("Muted")
        detail_row.addWidget(self.elapsed_label)
        layout.addLayout(detail_row)

        return page

    def _build_success_state(self) -> QWidget:
        page = QWidget()
        row = QHBoxLayout(page)
        row.setContentsMargins(0, 0, 0, 0)
        row.setSpacing(12)
        summary = QVBoxLayout()
        summary.setAlignment(Qt.AlignVCenter)
        summary.setSpacing(3)
        self.success_meta = QLabel()
        self.success_meta.setObjectName("SuccessText")
        summary.addWidget(self.success_meta)
        self.success_filename = ElideLabel()
        self.success_filename.setObjectName("Strong")
        summary.addWidget(self.success_filename)
        row.addLayout(summary, 1)
        self.open_file_button = QPushButton("Открыть файл")
        self.open_file_button.clicked.connect(self.open_downloaded_file)
        row.addWidget(self.open_file_button)
        self.open_folder_button = QPushButton("В папку")
        self.open_folder_button.clicked.connect(self.open_download_folder)
        row.addWidget(self.open_folder_button)
        return page

    def _set_state_page(self, index: int) -> None:
        self.state_stack.setCurrentIndex(index)
        self.action_stack.setVisible(self.media is not None)
        if index == 1:
            if not self._elapsed_timer.isActive():
                self._activity_started = time.monotonic()
                self._update_elapsed()
                self._elapsed_timer.start()
        else:
            self._elapsed_timer.stop()
            self.activity_spinner.stop()

    def _update_elapsed(self) -> None:
        seconds = int(time.monotonic() - self._activity_started)
        self.elapsed_label.setText(f"Прошло {format_duration(seconds) if seconds else '0:00'}")

    # ------------------------------------------------------------- settings

    def _restore_settings(self) -> None:
        self.mode_selector.set_mode(str(self.settings.value("mode", "video")))
        self._on_mode_changed(self.mode_selector.mode())

    def _connect_system_theme_listener(self) -> None:
        try:
            QGuiApplication.styleHints().colorSchemeChanged.connect(self._system_theme_changed)
        except Exception:
            pass

    def _install_shortcuts(self) -> None:
        focus_url = QShortcut(QKeySequence("Ctrl+L"), self)
        focus_url.activated.connect(self._focus_url)
        paste_analyze = QShortcut(QKeySequence("Ctrl+Shift+V"), self)
        paste_analyze.activated.connect(self._paste_and_analyze)

    def _focus_url(self) -> None:
        if not self.url_input.isEnabled():
            return
        self.url_input.setFocus()
        self.url_input.selectAll()

    def _paste_and_analyze(self) -> None:
        self.paste_clipboard()
        self.analyze_url()

    def _system_theme_changed(self, _scheme) -> None:
        if self.theme_mode == "system":
            self._apply_theme()

    def _set_theme_mode(self, mode: str) -> None:
        self.theme_mode = mode
        self.settings.setValue("theme", mode)
        self._apply_theme()

    def _apply_theme(self) -> None:
        theme = resolve_theme(self.theme_mode)
        if theme != self._current_theme:
            apply_theme(theme, animate=self._current_theme is not None)
            self._current_theme = theme

    def _load_logo(self) -> None:
        path = resource_path("app", "assets", "cforma_mark.png")
        if path.exists():
            pix = QPixmap(str(path))
            if not pix.isNull():
                self.logo.setPixmap(pix.scaled(38, 38, Qt.KeepAspectRatio, Qt.SmoothTransformation))

    def _show_settings(self) -> None:
        dialog = SettingsDialog(self.theme_mode, self.output_dir, self.auto_updates, self)
        dialog.themeChanged.connect(self._set_theme_mode)
        dialog.outputDirectoryChanged.connect(self._set_output_dir)
        dialog.autoUpdatesChanged.connect(self._set_auto_updates)
        dialog.checkUpdatesRequested.connect(self._manual_update_check)
        dialog.viewUpdateRequested.connect(self._show_update_dialog)
        dialog.set_update_status(*self._update_status, available=bool(self._known_update))
        self.settings_dialog = dialog
        try:
            dialog.exec()
        finally:
            self.settings_dialog = None
            dialog.deleteLater()

    def _set_output_dir(self, path: str) -> None:
        self.output_dir = Path(path)
        self.folder_value.setText(str(self.output_dir))
        self.settings.setValue("output_dir", str(self.output_dir))

    def _set_auto_updates(self, enabled: bool) -> None:
        self.auto_updates = bool(enabled)
        self.settings.setValue("auto_updates", self.auto_updates)
        if enabled:
            self._check_for_updates()
        else:
            self._update_timer.stop()

    # ------------------------------------------------------- media runtime

    def _schedule_media_runtime_bootstrap(self) -> None:
        """Prepare FFmpeg automatically in production without bloating the installer."""
        if find_ffmpeg_dir() is not None or not updates_configured():
            return
        # Give the main window time to appear before doing network work.
        QTimer.singleShot(2200, self._bootstrap_media_runtime)

    def _bootstrap_media_runtime(self) -> None:
        if self._closing:
            return
        if self.runtime_bootstrap_worker is not None:
            if self._pending_download_after_runtime:
                self._show_runtime_stage()
                if self._runtime_bytes is not None:
                    self._runtime_progress(*self._runtime_bytes)
            return
        existing = find_ffmpeg_dir()
        if existing is not None:
            self._background_runtime_installed(str(existing))
            return

        self._runtime_status("Ищем медиадвижок для установки…")
        worker = MediaRuntimeInstallWorker(self)
        worker.status.connect(self._runtime_status)
        worker.progress.connect(self._runtime_progress)
        worker.succeeded.connect(self._background_runtime_installed)
        worker.failed.connect(self._background_runtime_failed)
        worker.cancelled.connect(self._runtime_cancelled)
        worker.finished.connect(worker.deleteLater)
        self.runtime_bootstrap_worker = worker
        worker.start()

    def _runtime_status(self, text: str) -> None:
        self._runtime_phase = text
        self._runtime_bytes = None
        if self._pending_download_after_runtime and not self._cancel_requested:
            self._show_runtime_stage()

    def _show_runtime_stage(self) -> None:
        self._show_activity(self._runtime_phase, "FFmpeg нужен для обработки видео и аудио.")

    def _runtime_progress(self, downloaded: int, total: int) -> None:
        self._runtime_bytes = downloaded, total
        if self._pending_download_after_runtime and not self._cancel_requested:
            self._show_transfer_progress(downloaded, total)
            self.stats_label.setText(f"{human_bytes(downloaded)} / {human_bytes(total)}" if total else human_bytes(downloaded))

    def _background_runtime_installed(self, _path: str) -> None:
        self.runtime_bootstrap_worker = None
        if self._pending_download_after_runtime:
            self._pending_download_after_runtime = False
            if self._cancel_requested:
                self._on_download_cancelled()
                self._on_download_finished()
            else:
                self._begin_download()

    def _background_runtime_failed(self, message: str) -> None:
        self.runtime_bootstrap_worker = None
        if self._pending_download_after_runtime:
            self._pending_download_after_runtime = False
            self._on_download_failed(message)
            self._on_download_finished()

    def _runtime_cancelled(self) -> None:
        self.runtime_bootstrap_worker = None
        if self._pending_download_after_runtime:
            self._pending_download_after_runtime = False
            self._on_download_cancelled()
            self._on_download_finished()

    # -------------------------------------------------------------- updates

    def _restore_update_badge(self) -> None:
        version = str(self.settings.value("available_update_version", "") or "")
        if not version:
            return
        try:
            if Version(version) > Version(__version__):
                self._set_update_badge(version)
                self._set_update_status("available", f"Доступна версия {version}")
                return
        except InvalidVersion:
            pass
        self.settings.remove("available_update_version")

    def _set_update_badge(self, version: str) -> None:
        self._known_update = version
        self.update_button.setText(f"Обновить · {version}" if version else "Обновить")
        self.update_button.setEnabled(True)
        self.update_button.setVisible(bool(version))

    def _schedule_update_check(self) -> None:
        if self.auto_updates:
            self._update_timer.start(1600)

    def _auto_update_check(self) -> None:
        if self.auto_updates and not self._closing:
            self._update_timer.start(self.UPDATE_INTERVAL_MS)
            self._check_for_updates()

    def _manual_update_check(self) -> None:
        self._check_for_updates()

    def _set_update_status(self, state: str, message: str, detail: str = "") -> None:
        self._update_status = (state, message, detail)
        if self.settings_dialog is not None:
            self.settings_dialog.set_update_status(state, message, detail, available=bool(self._known_update))

    def _check_for_updates(self) -> None:
        if self._closing or self._update_status[0] == "checking" or self.update_dialog is not None:
            return
        if not updates_configured():
            self._update_check_failed("Проверка обновлений недоступна в этой сборке.")
            return
        self._set_update_status("checking", "Проверяем обновления…")
        worker = UpdateCheckWorker(self)
        worker.found.connect(self._update_found)
        worker.up_to_date.connect(self._update_up_to_date)
        worker.failed.connect(self._update_check_failed)
        worker.finished.connect(worker.deleteLater)
        worker.finished.connect(self._update_worker_finished)
        self.update_check_worker = worker
        worker.start()

    def _update_worker_finished(self) -> None:
        if self.update_check_worker is self.sender():
            self.update_check_worker = None

    def _update_found(self, info: UpdateInfo) -> None:
        newly_found = self._known_update != info.version
        self.update_info = info
        self._set_update_badge(info.version)
        self.settings.setValue("available_update_version", info.version)
        self._set_update_status("available", f"Доступна версия {info.version}")
        if self.auto_updates:
            self._update_timer.start(self.UPDATE_INTERVAL_MS)
        if self._open_update_when_checked and not self._closing:
            self._open_update_when_checked = False
            QTimer.singleShot(0, self._show_update_dialog)
        elif newly_found and self.settings_dialog is None and not self._closing:
            self._notify_update(info)

    def _update_up_to_date(self) -> None:
        self.settings.remove("available_update_version")
        self.update_info = None
        self._set_update_badge("")
        self._set_update_status("current", "Установлена последняя версия")
        if self._open_update_when_checked and self.settings_dialog is None:
            self.toast.show_message("Установлена последняя версия")
        self._open_update_when_checked = False
        if self.auto_updates:
            self._update_timer.start(self.UPDATE_INTERVAL_MS)

    def _update_check_failed(self, message: str) -> None:
        self._set_update_badge(self._known_update)
        self._set_update_status("failed", "Не удалось проверить обновления", message)
        if self._open_update_when_checked and self.settings_dialog is None:
            self.toast.show_message("Не удалось проверить обновление. Попробуйте ещё раз.")
        self._open_update_when_checked = False
        if self.auto_updates:
            self._update_timer.start(self.UPDATE_RETRY_MS)

    def _notify_update(self, info: UpdateInfo) -> None:
        if not QSystemTrayIcon.isSystemTrayAvailable():
            return
        tray = QSystemTrayIcon(self.windowIcon(), self)
        tray.setToolTip("CFORMA")
        tray.messageClicked.connect(self._show_update_dialog)
        tray.show()
        tray.showMessage(
            "Доступно обновление",
            f"CFORMA {info.version} готов к установке.",
            QSystemTrayIcon.MessageIcon.Information,
            6500,
        )
        self._update_tray = tray
        QTimer.singleShot(8000, self._hide_update_tray)

    def _hide_update_tray(self) -> None:
        if self._update_tray is not None:
            self._update_tray.hide()
            self._update_tray.deleteLater()
            self._update_tray = None

    def _show_update_dialog(self) -> None:
        if self._closing or self.update_dialog is not None:
            return
        if self.update_info is None:
            if self._known_update:
                self._open_update_when_checked = True
                self.update_button.setText("Проверяем…")
                self.update_button.setEnabled(False)
                self._check_for_updates()
            return
        dialog = UpdateDialog(self.update_info, self.settings_dialog or self)
        dialog.installRequested.connect(self._start_update_download)
        self.update_dialog = dialog
        self._refresh_install_state()
        self._install_timer.start()
        try:
            dialog.exec()
        finally:
            self._install_timer.stop()
            self.update_dialog = None
            dialog.deleteLater()

    def _media_busy(self) -> bool:
        return self._pending_download_after_runtime or self._queued_retry is not None or any(
            worker.isRunning() for worker in self.findChildren(QThread)
            if worker not in (self.update_check_worker, self.update_download_worker)
        )

    def _refresh_install_state(self) -> None:
        dialog = self.update_dialog
        if dialog is None or self._closing:
            return
        busy = self._media_busy()
        dialog.set_media_busy(busy)
        if self._ready_update is None:
            return
        if busy:
            dialog.set_status("Пакет скачан. Ждём завершения текущей операции…")
            return
        if any(worker.isRunning() for worker in self.findChildren(QThread)):
            return
        path, self._ready_update = self._ready_update, None
        try:
            launch_self_update(path, dialog.info.version)
        except Exception as exc:
            permission_denied = isinstance(exc, PermissionError) or isinstance(exc.__cause__, PermissionError)
            dialog.set_error(str(exc), offer_installer=permission_denied)
            return
        self._install_timer.stop()
        self._update_timer.stop()
        dialog.accept()
        if self.settings_dialog is not None:
            self.settings_dialog.accept()
        self._closing = True
        self.close()

    def _start_update_download(self) -> None:
        if self.update_dialog is None or self._media_busy():
            self._refresh_install_state()
            return
        if not can_self_update():
            self.update_dialog.set_error("Самообновление доступно в установленной Windows-версии")
            return
        if self.update_download_worker and self.update_download_worker.isRunning():
            return

        self.update_dialog.set_downloading(True)
        worker = UpdateDownloadWorker(self.update_dialog.info, self)
        worker.progress.connect(self.update_dialog.set_progress)
        worker.status.connect(self.update_dialog.set_status)
        worker.succeeded.connect(self._update_downloaded)
        worker.failed.connect(self._update_download_failed)
        worker.finished.connect(self._update_transfer_finished)
        worker.finished.connect(worker.deleteLater)
        self.update_download_worker = worker
        worker.start()

    def _update_downloaded(self, zip_path: str) -> None:
        self._ready_update = zip_path
        self._refresh_install_state()

    def _update_download_failed(self, message: str) -> None:
        if self.update_dialog:
            self.update_dialog.set_error(message)

    def _update_transfer_finished(self) -> None:
        if self.update_download_worker is self.sender():
            self.update_download_worker = None
        self._refresh_install_state()

    # -------------------------------------------------------------- input

    def _source_edited(self) -> None:
        if not self.media:
            return
        self.media = None
        self.thumbnail_worker = None
        self._pending_download_after_runtime = False
        self.preview.clear_source()
        self.media_stack.setCurrentIndex(0)
        self._refresh_quality_for_mode()
        self._set_state_page(0)
        self.ready_title.setText("Папка загрузок")
        self.download_button.setText("Скачать")
        self.download_button.setEnabled(False)
        self.analyze_button.setText("Анализировать")
        self._set_primary_step("analyze")

    def paste_clipboard(self) -> None:
        if not self.url_input.isEnabled():
            return
        text = QApplication.clipboard().text().strip()
        if text:
            self.url_input.setText(text)
            self.url_input.setFocus()

    def dragEnterEvent(self, event) -> None:
        if self.url_input.isEnabled() and event.mimeData().hasText():
            event.acceptProposedAction()

    def dropEvent(self, event) -> None:
        if not self.url_input.isEnabled():
            return
        text = event.mimeData().text().strip()
        if text:
            self.url_input.setText(text)
            event.acceptProposedAction()
            self.analyze_url()

    # -------------------------------------------------------------- analyze

    def analyze_url(self) -> None:
        if not self.url_input.isEnabled():
            return
        url = self.url_input.text().strip()
        if not url:
            self._show_error("Нужна ссылка", "Вставьте ссылку на видео и повторите попытку.")
            return
        if self.extract_worker and self.extract_worker.isRunning():
            return

        self.media = None
        self.thumbnail_worker = None
        self._pending_download_after_runtime = False
        self.download_button.setText("Скачать")
        self._set_primary_step("analyze")
        self.media_stack.setCurrentIndex(0)
        self.download_button.setEnabled(False)
        self.empty_title.setText("Читаем страницу")
        self.empty_hint.setText("Получаем сведения о медиа и доступные форматы.")
        self.ready_title.setText("Папка загрузок")
        self._set_state_page(0)
        self.quality_combo.clear()
        self.quality_combo.addItem("Анализируем…", None)
        self.quality_combo.setEnabled(False)

        self.analyze_button.setEnabled(False)
        self.analyze_button.setText("Анализируем…")
        self.url_input.setEnabled(False)
        self.paste_button.setEnabled(False)

        worker = ExtractWorker(url, parent=self)
        worker.succeeded.connect(self._on_extract_success)
        worker.failed.connect(self._on_extract_failed)
        worker.finished.connect(self._on_extract_finished)
        self.extract_worker = worker
        worker.start()

    def _on_extract_success(self, media: MediaInfo) -> None:
        self.media = media
        self.media_stack.setCurrentIndex(1)
        self.video_title.setText(media.title)
        compact_meta = [media.extractor, format_duration(media.duration)]
        if media.uploader and media.uploader.strip() and media.uploader.strip().lower() != media.title.strip().lower():
            compact_meta.append(media.uploader.strip())
        self.video_meta.setText("  ·  ".join(part for part in compact_meta if part and part != "—"))
        self._refresh_quality_for_mode()

        self.ready_title.setText("Папка загрузок")
        self._set_state_page(0)
        self.download_button.setEnabled(True)
        self._set_primary_step("download")

        self.preview.clear_source()
        self.preview.setText("Загрузка превью…")
        if media.thumbnail and not self._closing:
            thumb = ThumbnailWorker(media.thumbnail, self)
            thumb.succeeded.connect(self._set_thumbnail)
            thumb.failed.connect(self._on_thumbnail_failed)
            thumb.finished.connect(thumb.deleteLater)
            self.thumbnail_worker = thumb
            thumb.start()
        else:
            self.preview.setText("Превью недоступно")

    def _on_extract_failed(self, message: str) -> None:
        self._set_state_page(0)
        self.ready_title.setText("Папка загрузок")
        self._refresh_quality_for_mode()
        self._show_error("Не удалось обработать ссылку", self._short_error(message))

    def _on_extract_finished(self) -> None:
        self.empty_title.setText("Добавьте ссылку")
        self.empty_hint.setText("Можно перетащить её прямо в окно.")
        self.analyze_button.setEnabled(True)
        self.analyze_button.setText("Обновить" if self.media else "Анализировать")
        self.url_input.setEnabled(True)
        self.paste_button.setEnabled(True)
        if self.media:
            self._set_primary_step("download")
        else:
            self._set_primary_step("analyze")

    def _on_thumbnail_failed(self) -> None:
        if self.sender() is self.thumbnail_worker:
            self.preview.setText("Превью недоступно")

    def _set_thumbnail(self, data: bytes) -> None:
        if self.sender() is not self.thumbnail_worker:
            return
        pixmap = QPixmap()
        if not pixmap.loadFromData(data):
            self.preview.setText("Превью недоступно")
            return
        self.preview.setText("")
        self.preview.set_source_pixmap(pixmap)

    def _refresh_quality_for_mode(self) -> None:
        mode = self.mode_selector.mode()
        self.quality_combo.clear()

        if not self.media:
            self.quality_combo.addItem("Доступно после анализа", None)
            self.quality_combo.setEnabled(False)
            return

        self.quality_combo.setEnabled(True)
        if mode == "video":
            self.quality_combo.addItem("Лучшее доступное", None)
            seen: set[int] = set()
            for fmt in self.media.formats:
                if not fmt.height or fmt.height in seen:
                    continue
                seen.add(fmt.height)
                fps = f" · до {int(fmt.fps)} FPS" if fmt.fps else ""
                self.quality_combo.addItem(f"{fmt.height}p{fps}", fmt.height)
        elif mode == "mp3":
            self.quality_combo.addItem("320 кбит/с", "320")
            self.quality_combo.addItem("256 кбит/с", "256")
            self.quality_combo.addItem("192 кбит/с", "192")
            self.quality_combo.addItem("128 кбит/с", "128")
        else:
            self.quality_combo.addItem("Исходная частота · 16 бит", "source")
            self.quality_combo.addItem("48 кГц · 24 бит", "48k24")
            self.quality_combo.addItem("48 кГц · 16 бит", "48k16")
            self.quality_combo.addItem("44,1 кГц · 16 бит", "44k16")

    # ------------------------------------------------------------- download

    def _on_mode_changed(self, mode: str) -> None:
        self.settings.setValue("mode", mode)
        self._refresh_quality_for_mode()

    def _quality_changed(self, _index: int) -> None:
        if self.media and self.state_stack.currentIndex() == 2:
            self._set_state_page(0)
            self.ready_title.setText("Папка загрузок")
            self.download_button.setText("Скачать")

    def _selection_summary(self) -> str:
        mode = self.mode_selector.mode()
        mode_title = {"video": "Видео", "mp3": "MP3", "wav": "WAV"}.get(mode, "Файл")
        quality = self.quality_combo.currentText().strip()
        if not quality or quality.startswith("Сначала"):
            return f"{mode_title}"
        return f"{mode_title}  ·  {quality}"

    def _set_primary_step(self, step: str) -> None:
        """Only one action should look primary at a time."""
        analyze_is_primary = step == "analyze"
        self.analyze_button.setObjectName("Primary" if analyze_is_primary else "Secondary")
        self.download_button.setObjectName("Secondary" if analyze_is_primary else "Primary")
        self.analyze_button.set_glow_enabled(analyze_is_primary)
        self.download_button.set_glow_enabled(not analyze_is_primary)
        for button in (self.analyze_button, self.download_button):
            button.style().unpolish(button)
            button.style().polish(button)
            button.update()

    def choose_output_dir(self) -> None:
        directory = QFileDialog.getExistingDirectory(self, "Куда сохранять файлы", str(self.output_dir))
        if directory:
            self._set_output_dir(directory)

    def _retry_download(self, direct_connection: bool) -> None:
        if self.action_stack.currentWidget() is self.cancel_button:
            self._queued_retry = direct_connection
        else:
            self.start_download(direct_connection)

    def start_download(self, direct_connection: bool = False) -> None:
        if self._closing:
            return
        if not self.media:
            self._show_error("Сначала проанализируйте ссылку", "Нажмите «Анализировать», чтобы получить доступные форматы и качество.")
            return
        if self._pending_download_after_runtime or (self.download_worker and self.download_worker.isRunning()):
            return
        self._direct_connection = direct_connection
        self._download_directory = self.output_dir
        self._set_download_active(True)
        self.last_download_path = None
        self._set_state_page(1)
        if find_ffmpeg_dir() is None:
            self._pending_download_after_runtime = True
            self._bootstrap_media_runtime()
        else:
            self._begin_download()

    def _set_download_active(self, active: bool) -> None:
        self._cancel_requested = False
        for widget in (self.analyze_button, self.url_input, self.paste_button, self.mode_selector, self.folder_button):
            widget.setEnabled(not active)
        self.quality_combo.setEnabled(not active and self.media is not None)
        self.download_button.setEnabled(not active and self.media is not None)
        self.cancel_button.setText("Отменить загрузку")
        self.cancel_button.setEnabled(True)
        self.action_stack.setCurrentWidget(self.cancel_button if active else self.download_button)

    def _begin_download(self) -> None:
        if not self.media or self._closing or (self.download_worker and self.download_worker.isRunning()):
            return

        mode = self.mode_selector.mode()
        selected_quality = self.quality_combo.currentData()
        height = selected_quality if mode == "video" else None
        audio_quality = str(selected_quality) if mode in {"mp3", "wav"} and selected_quality is not None else None

        self._on_download_status("Запускаем загрузку…")

        worker = DownloadWorker(
            url=self.media.url,
            media_info=self.media.raw,
            output_dir=self._download_directory,
            mode=mode,
            height=height,
            audio_quality=audio_quality,
            direct_connection=self._direct_connection,
            parent=self,
        )
        worker.progress.connect(self._on_download_progress)
        worker.status.connect(self._on_download_status)
        worker.succeeded.connect(self._on_download_success)
        worker.failed.connect(self._on_download_failed)
        worker.proxy_failed.connect(self._on_proxy_failed)
        worker.cancelled.connect(self._on_download_cancelled)
        worker.finished.connect(self._on_download_finished)
        self.download_worker = worker
        worker.start()

    def _on_download_status(self, text: str) -> None:
        if self._cancel_requested:
            return
        self._show_activity(text, self._selection_summary())

    def _show_activity(self, text: str, detail: str) -> None:
        self.status_label.setText(text)
        self.stats_label.setText(detail)
        self._show_transfer_progress(0, None)

    def _show_transfer_progress(self, downloaded: int, total: int | None, estimate: bool = False) -> None:
        if total:
            self.activity_spinner.stop()
            percent = max(0, min(100, int((downloaded or 0) * 100 / total)))
            self.progress.setRange(0, 100)
            self.progress.setValue(percent)
            self.progress.show()
            self.percent_label.setText(f"{'≈ ' if estimate else ''}{percent}%")
            self.percent_label.show()
        else:
            self.progress.hide()
            self.percent_label.hide()
            self.percent_label.clear()
            self.activity_spinner.start()

    def _on_download_progress(self, data: dict) -> None:
        if self._cancel_requested:
            return
        downloaded = data.get("downloaded") or 0
        total = data.get("total")
        estimate = bool(data.get("total_estimated"))
        self._show_transfer_progress(downloaded, total, estimate)
        size = human_bytes(downloaded)
        if total:
            size += f" из {'≈ ' if estimate else ''}{human_bytes(total)}"
        details = [size]
        if data.get("speed"):
            details.append(human_speed(data["speed"]))
        if data.get("eta") is not None:
            details.append(f"Осталось {format_eta(data['eta'])}")
        self.status_label.setText(data.get("title") or "Скачиваем файл")
        self.stats_label.setText("  ·  ".join(details))

    def _on_download_success(self, path: str) -> None:
        self.last_download_path = Path(path)

        size = human_bytes(self.last_download_path.stat().st_size) if self.last_download_path.exists() else ""
        ext = self.last_download_path.suffix.lstrip(".").upper()
        meta = " · ".join(part for part in (size, ext) if part)
        self.success_filename.setText(self.last_download_path.name)
        self.success_meta.setText("  ·  ".join(part for part in ("Сохранено", meta) if part))
        self._set_state_page(2)
        self._set_primary_step("download")
        self.download_button.setText("Скачать ещё раз")

    def _on_proxy_failed(self, message: str) -> None:
        self._on_download_failed(message + " Можно подключиться напрямую только для этой загрузки.", offer_direct_retry=True)

    def _on_download_failed(self, message: str, *, offer_direct_retry: bool = False) -> None:
        self._set_state_page(0)
        self.download_button.setText("Повторить")
        self.ready_title.setText("Загрузка не завершена")
        self._show_error("Не удалось скачать файл", self._short_error(message), offer_direct_retry=offer_direct_retry)

    def _on_download_cancelled(self) -> None:
        self._set_state_page(0)
        self.download_button.setText("Скачать")
        self.ready_title.setText("Загрузка отменена")

    def _on_download_finished(self) -> None:
        self._set_download_active(False)
        if self._queued_retry is not None:
            direct_connection = self._queued_retry
            self._queued_retry = None
            self.start_download(direct_connection)

    def cancel_download(self) -> None:
        worker = self.runtime_bootstrap_worker if self._pending_download_after_runtime else self.download_worker
        if not worker or (not self._pending_download_after_runtime and not worker.isRunning()):
            return
        self._cancel_requested = True
        self._show_activity("Отменяем загрузку…", self._selection_summary())
        self.cancel_button.setEnabled(False)
        self.cancel_button.setText("Отменяем…")
        if self._pending_download_after_runtime:
            worker.requestInterruption()
        else:
            worker.cancel()

    def open_downloaded_file(self) -> None:
        if not self.last_download_path:
            return
        if not self.last_download_path.exists():
            self.toast.show_message("Файл был перемещён или удалён")
            return
        open_path(self.last_download_path)

    def open_download_folder(self) -> None:
        open_path(self.last_download_path.parent if self.last_download_path else self.output_dir)

    # -------------------------------------------------------------- helpers

    def _show_error(self, title: str, message: str, *, offer_direct_retry: bool = False) -> None:
        if not self._closing:
            self.bottom_sheet.show_error(title, message, offer_direct_retry=offer_direct_retry)

    @staticmethod
    def _short_error(message: str) -> str:
        first = message.strip().split("\n\n", 1)[0].strip()
        return first if len(first) <= 360 else first[:357] + "…"

    def closeEvent(self, event) -> None:
        # Keep network and FFmpeg threads alive until their files are closed.
        if any(worker.isRunning() for worker in self.findChildren(QThread)):
            event.ignore()
            if not self._closing:
                self._closing = True
                self.cancel_download()
                if self.runtime_bootstrap_worker and self.runtime_bootstrap_worker.isRunning():
                    self.runtime_bootstrap_worker.requestInterruption()
                self._pending_download_after_runtime = False
                self.centralWidget().setEnabled(False)
                self.toast.show_message("Завершаем операции перед выходом…", 60000)
                self._close_timer.start()
            return
        self._close_timer.stop()
        super().closeEvent(event)

    def _fit_workspace(self) -> None:
        compact = self.height() < 610
        self.empty_artwork.setMinimumHeight(65 if compact else 140)
        self.preview.setMinimumHeight(65 if compact else 140)
        self.masthead.setFixedHeight(48 if compact else 68)
        self.action_bar.setFixedHeight(78 if compact else 86)
        self.page_title.setVisible(not compact)
        self.page_intro.setVisible(not compact)
        margin = 14 if compact else 28
        self.content_layout.setContentsMargins(margin, 8 if compact else 16, margin, 10 if compact else 18)
        self.content_layout.setSpacing(6 if compact else 10)
        self.form.setRowWrapPolicy(QFormLayout.DontWrapRows if compact else QFormLayout.WrapAllRows)
        self.panel_layout.setStretch(0, 2 if compact else 3)

    def resizeEvent(self, event) -> None:
        super().resizeEvent(event)
        if hasattr(self, "action_bar"):
            self._fit_workspace()
        if hasattr(self, "toast") and self.toast.isVisible():
            self.toast.show_message(self.toast.text())
        if hasattr(self, "bottom_sheet") and self.bottom_sheet.isVisible():
            self.bottom_sheet.setGeometry(self.centralWidget().rect())

    def _setting_bool(self, key: str, default: bool) -> bool:
        value = self.settings.value(key, default)
        if isinstance(value, bool):
            return value
        return str(value).strip().lower() in {"1", "true", "yes", "on"}
