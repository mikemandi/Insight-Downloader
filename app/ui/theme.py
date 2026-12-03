from __future__ import annotations

from dataclasses import dataclass

from PySide6.QtCore import QEasingCurve, Qt, QVariantAnimation
from PySide6.QtGui import QGuiApplication, QPainter, QPalette, QPixmap
from PySide6.QtWidgets import QApplication, QDialog, QMainWindow, QStyle, QWidget


@dataclass(frozen=True, slots=True)
class Theme:
    name: str
    bg: str
    surface: str
    surface_alt: str
    field: str
    border: str
    border_hover: str
    text: str
    text_soft: str
    muted: str
    accent: str
    accent_hover: str
    accent_2: str
    accent_text: str
    success: str
    warning: str
    danger: str
    progress: str
    selection: str
    overlay: str
    divider: str


DARK = Theme(
    name="dark",
    bg="#10121D",
    surface="#1B2032",
    surface_alt="#252B42",
    field="#161A29",
    border="#343C55",
    border_hover="#626C8F",
    text="#F4F4FC",
    text_soft="#D4DAEA",
    muted="#B3BCD2",
    accent="#C2C5FF",
    accent_hover="#D3D6FF",
    accent_2="#C2C5FF",
    accent_text="#202541",
    success="#A8DFCE",
    warning="#F3BF62",
    danger="#FF6B7A",
    progress="#2C334B",
    selection="#303853",
    overlay="#20263A",
    divider="#333A50",
)

LIGHT = Theme(
    name="light",
    bg="#F2F3F8",
    surface="#FFFFFF",
    surface_alt="#EBEDF5",
    field="#F6F7FC",
    border="#D6DAE6",
    border_hover="#979FBA",
    text="#1A2033",
    text_soft="#424D65",
    muted="#5C6780",
    accent="#454C95",
    accent_hover="#363D82",
    accent_2="#454C95",
    accent_text="#FFFFFF",
    success="#1C6C54",
    warning="#9B6C19",
    danger="#CF5162",
    progress="#DFE3F0",
    selection="#E3E5F4",
    overlay="#FFFFFF",
    divider="#DADEE9",
)


def system_theme_name() -> str:
    app = QApplication.instance()
    if app is None:
        return "dark"
    try:
        scheme = QGuiApplication.styleHints().colorScheme()
        if scheme == Qt.ColorScheme.Dark:
            return "dark"
        if scheme == Qt.ColorScheme.Light:
            return "light"
    except Exception:
        pass
    color = app.palette().color(QPalette.Window)
    return "dark" if color.lightness() < 128 else "light"


def resolve_theme(mode: str) -> Theme:
    selected = system_theme_name() if mode == "system" else mode
    return DARK if selected == "dark" else LIGHT


class _ThemeFade(QWidget):
    """Fade a single cached frame; apply the new style only once."""

    def __init__(self, window: QWidget, snapshot: QPixmap) -> None:
        super().__init__(window)
        self.snapshot = snapshot
        self.opacity = 1.0
        self.setAttribute(Qt.WA_TransparentForMouseEvents)
        self.setAttribute(Qt.WA_NoSystemBackground)
        self.setGeometry(window.rect())
        self.animation = QVariantAnimation(self)
        self.animation.setDuration(190)
        self.animation.setStartValue(1.0)
        self.animation.setEndValue(0.0)
        self.animation.setEasingCurve(QEasingCurve.OutCubic)
        self.animation.valueChanged.connect(self._step)
        self.animation.finished.connect(self.deleteLater)
        self.show()
        self.raise_()
        self.animation.start()

    def _step(self, opacity: float) -> None:
        self.opacity = opacity
        self.update()

    def paintEvent(self, event) -> None:
        painter = QPainter(self)
        painter.setOpacity(self.opacity)
        painter.drawPixmap(0, 0, self.snapshot)


def apply_theme(theme: Theme, animate: bool) -> None:
    app = QApplication.instance()
    snapshots = []
    if animate and app.style().styleHint(QStyle.SH_Widget_Animate):
        for window in app.topLevelWidgets():
            if isinstance(window, (QMainWindow, QDialog)) and window.isVisible():
                snapshots.append((window, window.grab()))
                for fade in window.findChildren(_ThemeFade, options=Qt.FindDirectChildrenOnly):
                    fade.hide()
                    fade.deleteLater()
    app.setStyleSheet(stylesheet(theme))
    for window, snapshot in snapshots:
        _ThemeFade(window, snapshot)


def stylesheet(t: Theme) -> str:
    return f"""
QWidget {{
    color: {t.text};
    font-family: 'Onest', 'Segoe UI Variable', 'Segoe UI';
    font-size: 13px;
    background: transparent;
}}

QMainWindow, QWidget#Root, QWidget#Canvas, QScrollArea {{ background: {t.bg}; }}
QFrame#Masthead {{ background: {t.surface}; border-bottom: 1px solid {t.divider}; }}
QFrame#WorkspacePanel {{ background: {t.surface}; border: 1px solid {t.border}; border-radius: 22px; }}
QFrame#ModeSelector {{ background: {t.field}; border: 1px solid {t.border}; border-radius: 14px; }}
QLabel#Descriptor {{ color: {t.muted}; font-size: 9px; font-weight: 650; }}

QLabel#Brand {{ font-size: 22px; font-weight: 800; color: {t.text}; }}
QLabel#PageTitle {{ font-size: 32px; font-weight: 800; color: {t.text}; }}
QLabel#ShellTitle, QLabel#DialogTitle {{ font-size: 24px; font-weight: 750; color: {t.text}; }}
QLabel#SectionTitle {{ font-size: 18px; font-weight: 725; color: {t.text}; }}
QLabel#MediaTitle {{ font-size: 19px; font-weight: 725; color: {t.text}; }}
QLabel#Strong {{ font-size: 13px; font-weight: 600; color: {t.text}; }}
QLabel#Muted {{ color: {t.muted}; }}
QWidget#ActivitySpinner {{ color: {t.accent}; }}
QLabel#Soft {{ color: {t.text_soft}; }}
QLabel#Tiny {{ font-size: 11px; color: {t.muted}; }}
QLabel#FieldLabel {{ font-size: 13px; font-weight: 650; color: {t.text_soft}; }}
QLabel#SuccessText {{ color: {t.success}; font-weight: 600; }}
QLabel#WarningText {{ color: {t.warning}; font-weight: 600; }}
QLabel#DangerText {{ color: {t.danger}; font-weight: 600; }}
QLabel#AboutTitle {{ font-size: 15px; font-weight: 650; color: {t.text}; }}
QLabel#AboutMeta {{ font-size: 12px; color: {t.muted}; }}
QLabel#SheetTitle {{ font-size: 15px; font-weight: 650; color: {t.text}; }}
QLabel#SheetMessage {{ color: {t.text_soft};  }}

QFrame#HeaderDivider,
QFrame#PaneDivider,
QFrame#SettingsDivider {{
    background: {t.divider};
    border: none;
}}

QFrame#PreviewSurface {{
    background: {t.surface};
    border: none;
    border-radius: 12px;
}}

QFrame#InfoStrip {{
    background: {t.surface_alt};
    border: none;
    border-radius: 13px;
}}

QFrame#DownloadState {{
    background: transparent;
    border: none;
}}

QFrame#SuccessState {{
    background: {t.surface_alt};
    border: none;
    border-radius: 13px;
}}

QFrame#SettingsPanel {{
    background: {t.surface};
    border: 1px solid {t.border};
    border-radius: 14px;
}}

QFrame#DiagnosticsPanel {{
    background: {t.surface_alt};
    border: none;
    border-radius: 13px;
}}
QLabel#StatusDotReady, QLabel#StatusReady {{ color: {t.success}; }}
QLabel#StatusDotMissing, QLabel#StatusMissing {{ color: {t.warning}; }}
QLabel#StatusReady, QLabel#StatusMissing {{ font-size: 12px; font-weight: 600; }}

QLineEdit {{
    min-height: 42px;
    background: {t.field};
    color: {t.text};
    border: 1px solid {t.border};
    border-radius: 13px;
    padding: 0 13px;
    selection-background-color: {t.selection};
}}
QLineEdit:hover {{ border-color: {t.border_hover}; }}
QLineEdit:focus {{ border-color: {t.accent}; }}
QLineEdit:disabled {{ color: {t.muted}; background: {t.surface_alt}; }}

QComboBox {{
    min-height: 40px;
    background: {t.field};
    color: {t.text};
    border: 1px solid {t.border};
    border-radius: 13px;
    padding: 0 34px 0 12px;
}}
QComboBox:hover {{ border-color: {t.border_hover}; }}
QComboBox:focus {{ border-color: {t.accent}; }}
QComboBox:disabled {{ color: {t.muted}; background: {t.surface_alt}; }}
QComboBox::drop-down {{ border: none; width: 30px; }}
QComboBox::down-arrow {{ image: none; }}
QComboBox QAbstractItemView {{
    background: {t.surface};
    color: {t.text};
    border: 1px solid {t.border_hover};
    selection-background-color: {t.selection};
    selection-color: {t.text};
    outline: 0;
    padding: 5px;
}}

QPushButton {{
    min-height: 38px;
    padding: 0 13px;
    border-radius: 13px;
    background: {t.surface_alt};
    color: {t.text};
    border: 1px solid {t.border};
    font-weight: 600;
}}
QPushButton:hover {{ background: {t.selection}; border-color: {t.border_hover}; }}
QPushButton:pressed {{ background: {t.surface_alt}; border-color: {t.accent}; }}
QPushButton:disabled {{ color: {t.muted}; border-color: {t.border}; background: {t.surface_alt}; }}

QPushButton#Primary {{
    border-radius: 21px;
    min-height: 42px;
    color: {t.accent_text};
    border: none;
    background: {t.accent};
}}
QPushButton#Primary:hover {{
    border: none;
    background: {t.accent_hover};
}}
QPushButton#Primary:pressed {{ border: none; background: {t.accent}; }}
QPushButton#Primary:disabled {{
    border: 1px solid {t.border};
    color: {t.muted};
    background: {t.field};
}}

QPushButton#Secondary {{
    border-radius: 21px;
    min-height: 40px;
    background: transparent;
    border: 1px solid {t.border};
    color: {t.text_soft};
}}
QPushButton#Secondary:hover {{
    background: {t.selection};
    border-color: {t.border_hover};
    color: {t.text};
}}
QPushButton#Secondary:disabled {{
    background: {t.field};
    border: 1px solid {t.border};
    color: {t.muted};
}}
QPushButton#GhostButton {{
    min-height: 34px;
    background: transparent;
    border: none;
    color: {t.text_soft};
    padding: 0 8px;
}}
QPushButton#GhostButton:hover {{ background: {t.selection}; color: {t.text}; border: none; }}
QPushButton#TextButton {{
    min-height: 28px;
    background: transparent;
    border: none;
    color: {t.text_soft};
    padding: 0 4px;
}}
QPushButton#TextButton:hover {{ color: {t.accent}; background: transparent; border: none; }}
QPushButton#LinkButton {{
    min-height: 28px;
    background: transparent;
    border: none;
    color: {t.text_soft};
    padding: 0 2px;
    font-weight: 500;
}}
QPushButton#LinkButton:hover {{ color: {t.accent_2}; background: transparent; border: none; }}
QPushButton#LinkButton:pressed {{ color: {t.accent}; background: transparent; border: none; }}
QPushButton#DisclosureButton {{
    min-height: 30px;
    background: transparent;
    border: none;
    color: {t.text_soft};
    padding: 0 2px;
    font-weight: 600;
}}
QPushButton#DisclosureButton:hover {{ color: {t.text}; background: transparent; border: none; }}
QPushButton#Danger {{ color: {t.danger}; background: transparent; border: none; }}

QPushButton#PasteButton {{ min-height: 42px; border-radius: 19px; }}
QPushButton#IconButton {{
    min-height: 36px; max-height: 36px;
    min-width: 36px; max-width: 36px;
    padding: 0;
    border-radius: 13px;
    background: transparent;
    border: none;
    color: {t.muted};
}}
QPushButton:focus, QPushButton#SegmentButton:focus, QPushButton#IconButton:focus {{ border: 2px solid {t.accent}; }}
QPushButton#Primary:focus {{ border: 2px solid {t.text}; }}
QPushButton#IconButton:hover {{ background: {t.selection}; color: {t.text}; border: none; }}
QPushButton#IconButton:pressed {{ background: {t.surface_alt}; border: none; }}

QPushButton#UpdateButton {{
    min-height: 32px;
    padding: 0 11px;
    border-radius: 9px;
    background: {t.selection};
    border-color: {t.border_hover};
    color: {t.text};
}}

QPushButton#SegmentButton {{
    padding: 0 6px;
    min-height: 32px;
    border-radius: 9px;
    background: transparent;
    color: {t.muted};
    border: none;
}}
QPushButton#SegmentButton:checked, QPushButton#SegmentButton:checked:hover {{
    color: {t.accent_text};
    background: {t.accent};
    border: none;
}}
QPushButton#SegmentButton:hover {{ color: {t.text}; background: {t.selection}; border: none; }}
QPushButton#SegmentButton:checked:hover {{ background: {t.accent_hover}; color: {t.accent_text}; }}

QLabel#Preview {{
    color: {t.muted};
    background: {t.surface};
    border: none;
    border-radius: 12px;
}}


QCheckBox::indicator {{
    width: 36px;
    height: 20px;
    border-radius: 13px;
    background: {t.progress};
    border: 1px solid {t.border};
}}
QCheckBox::indicator:checked {{
    background: {t.accent};
    border-color: {t.accent};
}}

QProgressBar {{
    min-height: 6px; max-height: 6px;
    border: none;
    border-radius: 3px;
    background: {t.progress};
}}
QProgressBar::chunk {{
    border-radius: 3px;
    background: {t.accent};
}}

QLabel#Percent {{
    color: {t.text_soft};
    background: transparent;
    border: none;
    font-size: 12px;
    font-weight: 600;
}}

QLabel#Toast {{
    background: {t.overlay};
    color: {t.text};
    border: 1px solid {t.border_hover};
    border-radius: 11px;
    padding: 0 14px;
    font-weight: 600;
}}

QWidget#BottomSheetOverlay {{ background: rgba(10,12,22,145); }}
QFrame#BottomSheet {{
    background: {t.overlay};
    border: 1px solid {t.border_hover};
    border-radius: 14px;
}}

QDialog {{ background: {t.bg}; }}
QTextBrowser#ReleaseNotes {{
    background: {t.surface};
    border: 1px solid {t.border};
    border-radius: 13px;
    padding: 8px;
}}
QToolTip {{
    color: {t.text};
    background: {t.overlay};
    border: 1px solid {t.border_hover};
    padding: 6px;
}}
"""
