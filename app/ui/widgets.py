from __future__ import annotations

from math import exp, sin

from PySide6.QtCore import QEasingCurve, QEvent, QPoint, QPointF, QPropertyAnimation, QRectF, Qt, Signal, QTimer, QVariantAnimation
from PySide6.QtGui import QColor, QLinearGradient, QPainter, QPainterPath, QPen, QPixmap, QPolygonF
from PySide6.QtWidgets import (
    QAbstractButton,
    QButtonGroup,
    QComboBox,
    QFrame,
    QGraphicsDropShadowEffect,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QSizePolicy,
    QStyle,
    QVBoxLayout,
    QWidget,
)


class GlowButton(QPushButton):
    """Restrained primary/secondary button with a soft hover glow."""

    def __init__(self, text: str = "", parent=None, *, glow: bool = False) -> None:
        super().__init__(text, parent)
        self.setCursor(Qt.PointingHandCursor)
        self._glow_enabled = glow
        self._shadow: QGraphicsDropShadowEffect | None = None
        self._animation: QPropertyAnimation | None = None

        if glow:
            self._shadow = QGraphicsDropShadowEffect(self)
            self._shadow.setBlurRadius(0)
            self._shadow.setOffset(0, 0)
            self._shadow.setColor(QColor(130, 139, 218, 66))
            self.setGraphicsEffect(self._shadow)

            self._animation = QPropertyAnimation(self._shadow, b"blurRadius", self)
            self._animation.setDuration(150)
            self._animation.setEasingCurve(QEasingCurve.OutCubic)

    def enterEvent(self, event: QEvent) -> None:
        if self.isEnabled():
            self._animate_glow(10)
        super().enterEvent(event)

    def leaveEvent(self, event: QEvent) -> None:
        self._animate_glow(0)
        super().leaveEvent(event)

    def set_glow_enabled(self, enabled: bool) -> None:
        self._glow_enabled = bool(enabled)
        if not self._glow_enabled and self._shadow is not None:
            self._shadow.setBlurRadius(0)

    def _animate_glow(self, target: float) -> None:
        if not self._glow_enabled or self._animation is None or self._shadow is None:
            return
        self._animation.stop()
        self._animation.setStartValue(self._shadow.blurRadius())
        self._animation.setEndValue(target)
        self._animation.start()


class SettingsButton(QPushButton):
    """Painted line icon button; avoids platform emoji rendering."""

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self.setObjectName("IconButton")
        self.setCursor(Qt.PointingHandCursor)
        self.setFixedSize(36, 36)
        self.setToolTip("Настройки")
        self.setAccessibleName("Настройки")

    def paintEvent(self, event) -> None:
        super().paintEvent(event)
        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing, True)
        color = self.palette().buttonText().color()
        if not self.isEnabled():
            color.setAlpha(90)
        pen = QPen(color, 1.7, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin)
        painter.setPen(pen)
        painter.setBrush(Qt.NoBrush)

        # Horizontal sliders keep the settings affordance readable at 100–200% DPI.
        for y, stop in ((12, 16), (18, 22), (24, 14)):
            painter.drawLine(9, y, stop - 3, y)
            painter.drawLine(stop + 3, y, 27, y)
            painter.drawEllipse(QPoint(stop, y), 2, 2)


class ChevronComboBox(QComboBox):
    """QComboBox with an explicit painted chevron so it always looks clickable."""

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self.setCursor(Qt.PointingHandCursor)

    def paintEvent(self, event) -> None:
        super().paintEvent(event)
        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing, True)
        color = self.palette().text().color()
        if not self.isEnabled():
            color.setAlpha(90)
        pen = QPen(color, 1.6, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin)
        painter.setPen(pen)
        x = self.width() - 18
        y = self.height() // 2 - 2
        painter.drawLine(x - 4, y, x, y + 4)
        painter.drawLine(x, y + 4, x + 4, y)


class ElideLabel(QLabel):
    """Single-line label that safely elides long text in the middle."""

    def __init__(self, text: str = "", parent=None) -> None:
        super().__init__(parent)
        self._full_text = text
        self.setTextFormat(Qt.PlainText)
        self.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Preferred)
        self.setToolTip(text)
        self._update_elided()

    def setText(self, text: str) -> None:  # noqa: N802
        self._full_text = text
        self.setToolTip(text)
        self._update_elided()

    def fullText(self) -> str:  # noqa: N802
        return self._full_text

    def resizeEvent(self, event) -> None:
        super().resizeEvent(event)
        self._update_elided()

    def _update_elided(self) -> None:
        fm = self.fontMetrics()
        available = max(24, self.width() - 6)
        super().setText(fm.elidedText(self._full_text, Qt.ElideMiddle, available))


class MediaArtwork(QWidget):
    """Resolution-independent illustration for an empty media preview."""

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self.setMinimumHeight(140)

    def paintEvent(self, event) -> None:
        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing)
        bounds = QRectF(self.rect())
        mask = QPainterPath()
        mask.addRoundedRect(bounds, 16, 16)
        painter.setClipPath(mask)
        background = QLinearGradient(bounds.topLeft(), bounds.bottomRight())
        background.setColorAt(0, QColor("#172239"))
        background.setColorAt(1, QColor("#272840"))
        painter.fillPath(mask, background)

        # A static waveform across the canvas, with fine grid points for scale.
        center = bounds.center()
        painter.setPen(QPen(QColor("#3A4259"), 1.6, Qt.SolidLine, Qt.RoundCap))
        for x in range(14, self.width(), 22):
            for y in range(14, self.height(), 22):
                painter.drawPoint(x, y)
        amplitude = min(58, self.height() * 0.21)
        for x in range(0, self.width() + 1, 7):
            t = x / max(1, self.width())
            envelope = exp(-24 * (t - 0.2) ** 2) + 0.85 * exp(-28 * (t - 0.83) ** 2)
            signal = abs(sin(29 * t + 0.3) * sin(11 * t) + 0.19 * sin(89 * t))
            h = max(1.7, amplitude * envelope * signal)
            color = QColor("#88D9C2" if t < 0.5 else "#BCBCF2")
            color.setAlphaF(0.45 + 0.3 * min(1.0, signal))
            painter.setPen(QPen(color, 2.8, Qt.SolidLine, Qt.RoundCap))
            painter.drawLine(QPointF(x, center.y() - h), QPointF(x, center.y() + h))

        painter.translate(center)
        scale = min(1.35, self.width() / 415, self.height() / 195)
        painter.scale(scale, scale)
        tile = QRectF(-51, -38, 102, 76)
        painter.setPen(Qt.NoPen)
        for angle, x, y, color in ((-18, -12, -6, "#83D3BD"), (12, 12, 4, "#8993DA")):
            painter.save()
            painter.translate(x, y)
            painter.rotate(angle)
            painter.setBrush(QColor(color))
            painter.drawRoundedRect(tile, 12, 12)
            painter.restore()
        painter.rotate(-4)
        painter.setBrush(QColor("#CDD0FF"))
        painter.drawRoundedRect(tile, 12, 12)
        painter.setBrush(QColor("#29334C"))
        painter.drawPolygon(QPolygonF([QPointF(-8, -14), QPointF(16, 0), QPointF(-8, 14)]))


class PreviewLabel(QLabel):
    """Thumbnail view with a restrained backdrop and aspect-ratio-safe content.

    Wide thumbnails fill the surface naturally. Portrait/square media is contained
    instead of being aggressively cropped; a dimmed copy of the same thumbnail is
    used as the backdrop so the preview still feels intentional.
    """

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self._source = QPixmap()
        self._placeholder = ""
        self.setAlignment(Qt.AlignCenter)

    def setText(self, text: str) -> None:  # noqa: N802
        self._placeholder = text
        if self._source.isNull():
            super().setText(text)

    def set_source_pixmap(self, pixmap: QPixmap) -> None:
        self._source = pixmap
        super().setText("")
        self.update()

    def clear_source(self) -> None:
        self._source = QPixmap()
        self.setPixmap(QPixmap())
        super().setText(self._placeholder)
        self.update()

    def paintEvent(self, event) -> None:
        if self._source.isNull():
            super().paintEvent(event)
            return

        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing, True)
        clip = QPainterPath()
        clip.addRoundedRect(self.rect(), 10, 10)
        painter.setClipPath(clip)

        # Soft full-bleed backdrop. It gives portrait thumbnails a deliberate
        # presentation without stretching or cutting away most of the image.
        painter.setRenderHint(QPainter.SmoothPixmapTransform)
        for aspect_mode, opacity in ((Qt.KeepAspectRatioByExpanding, 0.20), (Qt.KeepAspectRatio, 1.0)):
            size = self._source.size().scaled(self.size(), aspect_mode)
            target = QRectF(0, 0, size.width(), size.height())
            target.moveCenter(QRectF(self.rect()).center())
            painter.setOpacity(opacity)
            painter.drawPixmap(target, self._source, QRectF(self._source.rect()))
            if aspect_mode == Qt.KeepAspectRatioByExpanding:
                painter.setOpacity(1.0)
                painter.fillRect(self.rect(), QColor(5, 8, 13, 118))



class ModeSelector(QFrame):
    modeChanged = Signal(str)

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self.setObjectName("ModeSelector")
        layout = QHBoxLayout(self)
        layout.setContentsMargins(4, 4, 4, 4)
        layout.setSpacing(3)

        self._group = QButtonGroup(self)
        self._group.setExclusive(True)
        self._buttons: dict[str, QPushButton] = {}

        for mode, title in (("video", "Видео"), ("mp3", "MP3"), ("wav", "WAV")):
            button = QPushButton(title)
            button.setObjectName("SegmentButton")
            button.setCheckable(True)
            button.setProperty("mode", mode)
            button.setCursor(Qt.PointingHandCursor)
            self._group.addButton(button)
            self._buttons[mode] = button
            layout.addWidget(button, 1)

        self._buttons["video"].setChecked(True)
        self._group.buttonClicked.connect(self._emit_mode)

    def mode(self) -> str:
        checked = self._group.checkedButton()
        return str(checked.property("mode")) if checked else "video"

    def set_mode(self, mode: str) -> None:
        self._buttons.get(mode, self._buttons["video"]).setChecked(True)

    def _emit_mode(self, button: QPushButton) -> None:
        self.modeChanged.emit(str(button.property("mode")))


class ToggleSwitch(QAbstractButton):
    """Small native-looking toggle without platform checkbox chrome."""

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self.setCheckable(True)
        self.setCursor(Qt.PointingHandCursor)
        self.setFixedSize(38, 22)
        self.setAccessibleName("Автоматически проверять обновления")
        self._position = 0.0
        self._slide = QVariantAnimation(self)
        self._slide.setDuration(140)
        self._slide.setEasingCurve(QEasingCurve.OutCubic)
        self._slide.valueChanged.connect(self._move_knob)
        self.toggled.connect(self._slide_knob)

    def _slide_knob(self, checked: bool) -> None:
        self._slide.stop()
        target = float(checked)
        if not self.isVisible() or not self.style().styleHint(QStyle.SH_Widget_Animate):
            self._move_knob(target)
            return
        self._slide.setStartValue(self._position)
        self._slide.setEndValue(target)
        self._slide.start()

    def _move_knob(self, position: float) -> None:
        self._position = position
        self.update()

    def paintEvent(self, event) -> None:
        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing, True)
        rect = self.rect().adjusted(1, 1, -1, -1)
        if self.isChecked():
            track = QColor("#666EA8")
            knob = QColor(255, 255, 255)
        else:
            track = QColor(125, 135, 150, 72)
            knob = QColor(220, 225, 232)
        knob_x = rect.left() + 2 + self._position * (rect.width() - 20)
        painter.setPen(Qt.NoPen)
        painter.setBrush(track)
        painter.drawRoundedRect(rect, 10, 10)
        painter.setBrush(knob)
        painter.drawEllipse(int(knob_x), rect.top() + 2, 16, 16)


class Spinner(QWidget):
    """Tiny paint-based spinner for analysis/runtime setup states."""

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self.setObjectName("ActivitySpinner")
        self.setFixedSize(16, 16)
        self._angle = 0
        self._timer = QTimer(self)
        self._timer.setInterval(55)
        self._timer.timeout.connect(self._tick)
        self.hide()

    def start(self) -> None:
        self.show()
        if not self._timer.isActive() and self.style().styleHint(QStyle.SH_Widget_Animate):
            self._timer.start()

    def stop(self) -> None:
        self._timer.stop()
        self.hide()

    def _tick(self) -> None:
        self._angle = (self._angle + 30) % 360
        self.update()

    def paintEvent(self, event) -> None:
        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing)
        pen = QPen(self.palette().windowText().color())
        pen.setWidth(2)
        pen.setCapStyle(Qt.RoundCap)
        painter.setPen(pen)
        rect = self.rect().adjusted(3, 3, -3, -3)
        painter.drawArc(rect, (90 - self._angle) * 16, -250 * 16)


class Toast(QLabel):
    """Non-blocking feedback bubble shown over the main window."""

    def __init__(self, parent: QWidget) -> None:
        super().__init__(parent)
        self.setObjectName("Toast")
        self.setAlignment(Qt.AlignCenter)
        self.setAttribute(Qt.WA_TransparentForMouseEvents)
        self.hide()
        self._timer = QTimer(self)
        self._timer.setSingleShot(True)
        self._timer.timeout.connect(self.hide)

    def show_message(self, text: str, duration_ms: int = 2400) -> None:
        self.setText(text)
        self.adjustSize()
        width = max(220, min(440, self.width() + 32))
        self.resize(width, 40)
        parent = self.parentWidget()
        if parent:
            x = (parent.width() - width) // 2
            y = max(18, parent.height() - 60)
            self.move(x, y)
        self.raise_()
        self.show()
        self._timer.start(duration_ms)


class BottomSheet(QWidget):
    """Modal, animated bottom sheet for errors and important feedback."""

    opened = Signal(bool)
    downloadRetryRequested = Signal(bool)

    def __init__(self, parent: QWidget) -> None:
        super().__init__(parent)
        self.setObjectName("BottomSheetOverlay")
        self.hide()
        self.setAttribute(Qt.WA_StyledBackground, True)

        self.sheet = QFrame(self)
        self.sheet.setObjectName("BottomSheet")
        layout = QVBoxLayout(self.sheet)
        layout.setContentsMargins(20, 18, 20, 18)
        layout.setSpacing(9)

        header = QHBoxLayout()
        self.title = QLabel("Ошибка")
        self.title.setObjectName("SheetTitle")
        header.addWidget(self.title, 1)
        self.close_button = QPushButton("Закрыть")
        self.close_button.setObjectName("TextButton")
        self.close_button.clicked.connect(self.close_sheet)
        header.addWidget(self.close_button)
        layout.addLayout(header)

        self.message = QLabel()
        self.message.setObjectName("SheetMessage")
        self.message.setTextFormat(Qt.PlainText)
        self.message.setTextInteractionFlags(Qt.TextSelectableByMouse)
        self.message.setWordWrap(True)
        layout.addWidget(self.message)

        self.retry_actions = QWidget()
        actions = QHBoxLayout(self.retry_actions)
        actions.setContentsMargins(0, 5, 0, 0)
        actions.setSpacing(8)
        actions.addStretch()
        self.retry_button = QPushButton("Повторить")
        self.retry_button.setObjectName("Secondary")
        self.retry_button.clicked.connect(lambda: self._choose_retry(False))
        actions.addWidget(self.retry_button)
        self.direct_button = QPushButton("Скачать без прокси")
        self.direct_button.setObjectName("Primary")
        self.direct_button.clicked.connect(lambda: self._choose_retry(True))
        actions.addWidget(self.direct_button)
        layout.addWidget(self.retry_actions)
        self._selected_retry: bool | None = None
        self._closing = False
        self._anim = QPropertyAnimation(self.sheet, b"pos", self)
        self._anim.finished.connect(self._finish_animation)
        self._anim.setDuration(180)
        self._anim.setEasingCurve(QEasingCurve.OutCubic)

    def show_error(self, title: str, message: str, *, offer_direct_retry: bool = False) -> None:
        parent = self.parentWidget()
        if not parent:
            return
        self.setGeometry(parent.rect())
        self.title.setText(title)
        self.message.setText(message)
        self._selected_retry = None
        self.retry_actions.setVisible(offer_direct_retry)
        width = min(620, max(520, parent.width() - 96))
        self.sheet.setFixedWidth(width)
        height = max(118, self.sheet.layout().totalHeightForWidth(width))
        self.sheet.setFixedHeight(height)
        x = (parent.width() - width) // 2
        target_y = parent.height() - height - 22
        self.sheet.move(x, parent.height() + 8)
        self.raise_()
        self.show()
        self.sheet.show()
        self.opened.emit(True)
        self.close_button.setFocus()
        self._closing = False
        self._anim.stop()
        self._anim.setStartValue(QPoint(x, parent.height() + 8))
        self._anim.setEndValue(QPoint(x, target_y))
        self._anim.start()

    def _choose_retry(self, direct_connection: bool) -> None:
        if not self._closing:
            self._selected_retry = direct_connection
            self.close_sheet()

    def close_sheet(self) -> None:
        if not self.isVisible():
            return
        parent = self.parentWidget()
        if not parent:
            self.hide()
            return
        x = self.sheet.x()
        self._anim.stop()
        self._anim.setStartValue(self.sheet.pos())
        self._anim.setEndValue(QPoint(x, parent.height() + 8))
        self._closing = True
        self._anim.start()

    def keyPressEvent(self, event) -> None:
        if event.key() == Qt.Key_Escape:
            self.close_sheet()
            event.accept()
        else:
            super().keyPressEvent(event)

    def _finish_animation(self) -> None:
        if self._closing:
            self.hide()
            self.opened.emit(False)
            self._closing = False
            if self._selected_retry is not None:
                direct_connection = self._selected_retry
                self._selected_retry = None
                self.downloadRetryRequested.emit(direct_connection)

    def resizeEvent(self, event) -> None:
        super().resizeEvent(event)
        if not self.sheet.isVisible():
            return
        width = self.sheet.width()
        x = (self.width() - width) // 2
        y = self.height() - self.sheet.height() - 22
        self.sheet.move(x, y)
