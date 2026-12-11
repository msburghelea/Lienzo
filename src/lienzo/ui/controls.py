"""Small hand-painted controls for the control panel: switch, colour dot and style card."""

from __future__ import annotations

from datetime import datetime
from dataclasses import replace

from PySide6.QtCore import QEasingCurve, QPointF, QRectF, QSize, Qt, QVariantAnimation
from PySide6.QtGui import QColor, QFont, QLinearGradient, QPainter, QPainterPath, QPen
from PySide6.QtWidgets import QAbstractButton, QBoxLayout, QWidget

from ..core.color import RGB, readable_on
from ..core.palette import Palette
from ..core.style import Style, resolve
from ..core.textos import hora
from . import fonts
from .painting import qcolor
from .surface import paint_panel


class ToggleSwitch(QAbstractButton):
    """An on/off switch that slides."""

    def __init__(self, accent: RGB = (242, 197, 110), track: RGB = (90, 90, 90)) -> None:
        super().__init__()
        self.setCheckable(True)
        self.setCursor(Qt.PointingHandCursor)
        self.setFixedSize(40, 22)
        self.accent, self.track = accent, track
        self._position = 0.0
        self._animation = QVariantAnimation(self, duration=140, easingCurve=QEasingCurve.OutCubic)
        self._animation.valueChanged.connect(self._on_step)
        self.toggled.connect(self._animate)

    def set_colors(self, accent: RGB, track: RGB) -> None:
        self.accent, self.track = accent, track
        self.update()

    def setChecked(self, checked: bool) -> None:  # noqa: N802  (no animation when set from code)
        super().setChecked(checked)
        self._animation.stop()
        self._position = 1.0 if checked else 0.0
        self.update()

    def _animate(self, checked: bool) -> None:
        self._animation.stop()
        self._animation.setStartValue(self._position)
        self._animation.setEndValue(1.0 if checked else 0.0)
        self._animation.start()

    def _on_step(self, value) -> None:  # noqa: ANN001
        if value is not None:
            self._position = float(value)
            self.update()

    def sizeHint(self) -> QSize:  # noqa: N802
        return QSize(40, 22)

    def paintEvent(self, _event) -> None:  # noqa: N802
        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing)
        painter.setPen(Qt.NoPen)
        alpha = 1.0 if self.isEnabled() else 0.4
        track = QColor(qcolor(self.track, alpha))
        on = qcolor(self.accent, alpha)
        mixed = QColor(
            round(track.red() + (on.red() - track.red()) * self._position),
            round(track.green() + (on.green() - track.green()) * self._position),
            round(track.blue() + (on.blue() - track.blue()) * self._position),
            round(255 * alpha),
        )
        painter.setBrush(mixed)
        painter.drawRoundedRect(QRectF(self.rect()), 11, 11)
        knob = 16
        x = 3 + (self.width() - knob - 6) * self._position
        painter.setBrush(qcolor(readable_on(self.accent) if self._position > 0.5 else (245, 245, 245), alpha))
        painter.drawEllipse(QRectF(x, (self.height() - knob) / 2, knob, knob))


class ColorDot(QAbstractButton):
    """A round swatch; a ring shows the one in use."""

    def __init__(self, color: RGB, ring: RGB = (255, 255, 255), tooltip: str = "") -> None:
        super().__init__()
        self.color, self.ring = color, ring
        self.setCheckable(True)
        self.setCursor(Qt.PointingHandCursor)
        self.setFixedSize(34, 34)
        self.setToolTip(tooltip)

    def set_color(self, color: RGB) -> None:
        self.color = color
        self.update()

    def paintEvent(self, _event) -> None:  # noqa: N802
        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing)
        rect = QRectF(self.rect()).adjusted(5, 5, -5, -5)
        painter.setPen(Qt.NoPen)
        painter.setBrush(qcolor(self.color))
        painter.drawEllipse(rect)
        if self.isChecked() or self.underMouse():
            painter.setPen(QPen(qcolor(self.ring, 0.95 if self.isChecked() else 0.4), 2))
            painter.setBrush(Qt.NoBrush)
            painter.drawEllipse(QRectF(self.rect()).adjusted(1.5, 1.5, -1.5, -1.5))


class StyleCard(QAbstractButton):
    """A miniature of the desktop in one style, with the wallpaper's own colours."""

    WIDTH, HEIGHT = 136, 118

    def __init__(self, style: Style, scale: float = 1.0) -> None:
        super().__init__()
        self.style_ = style
        self.scale = scale
        self.palette_ = Palette()
        self.accent: RGB = (242, 197, 110)
        self.text_color: RGB = (240, 240, 240)
        self.setCheckable(True)
        self.setCursor(Qt.PointingHandCursor)
        self.setFixedSize(round(self.WIDTH * scale), round(self.HEIGHT * scale))
        self.setToolTip(style.name)

    def set_style(self, style: Style) -> None:
        self.style_ = style
        self.setToolTip(style.name)
        self.update()

    def set_palette(self, palette: Palette, accent: RGB, text: RGB) -> None:
        self.palette_, self.accent, self.text_color = palette, accent, text
        self.update()

    def paintEvent(self, _event) -> None:  # noqa: N802
        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing)
        painter.scale(self.scale, self.scale)  # drawn at the normal size, then enlarged
        preview = QRectF(2, 2, self.WIDTH - 4, 84)
        clip = QPainterPath()
        clip.addRoundedRect(preview, 12, 12)
        painter.setClipPath(clip)

        # a little wallpaper: the shadows of the real one fading into its brightest zone
        sky = QLinearGradient(preview.topLeft(), preview.bottomLeft())
        sky.setColorAt(0.0, qcolor(self.palette_.panel))
        sky.setColorAt(1.0, qcolor(self.palette_.bright))
        painter.fillPath(clip, sky)

        theme = resolve(self.style_, self.palette_)
        clock = theme.for_kind("reloj")
        tile = QRectF(preview.x() + 12, preview.y() + 12, 74, 40)
        radius = min(clock.radius * 0.45, 12)
        if clock.panel_alpha > 0:
            clock = replace(clock, panel_alpha=max(clock.panel_alpha, 0.55))
            tile = paint_panel(painter, tile, clock, radius, scale=0.45)
        painter.setPen(qcolor(clock.text))
        painter.setFont(fonts.make(theme.style.display_fonts, 17, QFont.Bold if theme.style.display_bold else QFont.Medium))
        painter.drawText(tile.adjusted(8, 0, 0, 0), Qt.AlignLeft | Qt.AlignVCenter, hora(datetime(2026, 1, 1, 21, 10)))

        side = theme.for_kind("sistema")
        small = QRectF(tile.right() + 8, tile.y(), preview.right() - tile.right() - 20, 40)
        if side.panel_alpha > 0:
            side = replace(side, panel_alpha=max(side.panel_alpha, 0.55))
            small = paint_panel(painter, small, side, radius, scale=0.45)
        for row in range(2):
            y = small.y() + 13 + row * 12
            painter.setPen(Qt.NoPen)
            painter.setBrush(qcolor(side.text, 0.25))
            painter.drawRoundedRect(QRectF(small.x() + 7, y, small.width() - 14, 4), 2, 2)
            painter.setBrush(qcolor(side.accent))
            painter.drawRoundedRect(QRectF(small.x() + 7, y, (small.width() - 14) * (0.4 + 0.3 * row), 4), 2, 2)

        bar = QRectF(preview.center().x() - 34, preview.bottom() - 18, 68, 12)
        painter.setPen(Qt.NoPen)
        painter.setBrush(qcolor(theme.panel, max(theme.panel_alpha, 0.6)))
        painter.drawRoundedRect(bar, 6, 6)
        for index in range(4):
            painter.setBrush(qcolor(theme.accent if index == 1 else theme.text, 0.85))
            painter.drawEllipse(QPointF(bar.x() + 14 + index * 13, bar.center().y()), 3, 3)
        painter.setClipping(False)

        if self.isChecked() or self.underMouse():
            painter.setPen(QPen(qcolor(self.accent, 1.0 if self.isChecked() else 0.45), 2))
            painter.setBrush(Qt.NoBrush)
            painter.drawRoundedRect(preview.adjusted(-1, -1, 1, 1), 13, 13)

        painter.setPen(qcolor(self.text_color, 1.0 if self.isChecked() else 0.75))
        painter.setFont(fonts.make(theme.style.ui_fonts, 12, QFont.DemiBold if self.isChecked() else QFont.Normal))
        painter.drawText(QRectF(0, 90, self.WIDTH, 26), Qt.AlignCenter, painter.fontMetrics().elidedText(self.style_.name, Qt.ElideRight, self.WIDTH - 6))

    def enterEvent(self, event) -> None:  # noqa: N802
        self.update()
        super().enterEvent(event)

    def leaveEvent(self, event) -> None:  # noqa: N802
        self.update()
        super().leaveEvent(event)


class WrapRow(QWidget):
    """A row of buttons that becomes a column when there is no room for them side by side."""

    def __init__(self, *widgets: QWidget, spacing: int = 8) -> None:
        super().__init__()
        self.items = list(widgets)
        self.box = QBoxLayout(QBoxLayout.LeftToRight, self)
        self.box.setContentsMargins(0, 0, 0, 0)
        self.box.setSpacing(spacing)
        for widget in self.items:
            self.box.addWidget(widget, 0, Qt.AlignLeft)
        self.box.addStretch(1)

    def needed(self) -> int:
        return sum(w.sizeHint().width() for w in self.items if not w.isHidden()) + self.box.spacing() * max(0, len(self.items) - 1)

    def minimumSizeHint(self) -> QSize:  # noqa: N802
        widest = max((w.minimumSizeHint().width() for w in self.items), default=0)
        return QSize(widest, self.box.minimumSize().height())

    def sizeHint(self) -> QSize:  # noqa: N802
        return QSize(self.needed(), self.box.sizeHint().height())

    def resizeEvent(self, event) -> None:  # noqa: N802
        direction = QBoxLayout.LeftToRight if self.width() >= self.needed() else QBoxLayout.TopToBottom
        if self.box.direction() != direction:
            self.box.setDirection(direction)
            self.box.invalidate()
            self.updateGeometry()  # taller or shorter now: the page lays out again
        super().resizeEvent(event)


class TemplateCard(QAbstractButton):
    """A template: a miniature of the desktop it makes, its name and what it is for."""

    WIDTH, HEIGHT = 250, 214
    PREVIEW_H = 132

    def __init__(self, template, style: Style) -> None:  # noqa: ANN001 - core.templates.Template
        super().__init__()
        self.template = template
        self.style_ = style
        self.palette_ = Palette()
        self.accent: RGB = (242, 197, 110)
        self.text_color: RGB = (240, 240, 240)
        self.setCursor(Qt.PointingHandCursor)
        self.setFixedSize(self.WIDTH, self.HEIGHT)
        self.setToolTip(f"Aplicar «{template.name}»")

    def set_palette(self, palette: Palette, accent: RGB, text: RGB) -> None:
        self.palette_, self.accent, self.text_color = palette, accent, text
        self.update()

    def paintEvent(self, _event) -> None:  # noqa: N802
        from ..core.layouts import SIZES
        from ..core.templates import arrange

        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing)
        preview = QRectF(1, 1, self.WIDTH - 2, self.PREVIEW_H)
        clip = QPainterPath()
        clip.addRoundedRect(preview, 12, 12)
        painter.setClipPath(clip)
        sky = QLinearGradient(preview.topLeft(), preview.bottomLeft())
        sky.setColorAt(0.0, qcolor(self.palette_.panel))
        sky.setColorAt(1.0, qcolor(self.palette_.bright))
        painter.fillPath(clip, sky)
        theme = resolve(self.style_, self.palette_)
        screen = (0, 0, 1920, 1032)
        scale = preview.width() / 1920
        places = self.template.places or arrange(self.template.widgets, screen)
        for kind in self.template.widgets:
            if kind not in places or kind not in SIZES:
                continue
            x, y = places[kind]
            w, h = SIZES[kind]
            rect = QRectF(preview.x() + x * scale, preview.y() + y * scale, w * scale, h * scale)
            piece = theme.for_kind(kind)
            piece = replace(piece, panel_alpha=max(piece.panel_alpha, 0.55))
            body = paint_panel(painter, rect, piece, max(2.0, theme.radius * scale), scale=scale * 0.6)
            painter.setPen(Qt.NoPen)
            painter.setBrush(qcolor(piece.text, 0.55))
            painter.drawRoundedRect(QRectF(body.x() + 4, body.y() + 4, max(4.0, body.width() * 0.45), 3), 1.5, 1.5)
            painter.setBrush(qcolor(piece.accent, 0.9))
            painter.drawRoundedRect(QRectF(body.x() + 4, body.y() + 10, max(4.0, body.width() * 0.3), 3), 1.5, 1.5)
        bar = QRectF(preview.center().x() - 50, preview.bottom() - 12, 100, 8)
        painter.setPen(Qt.NoPen)
        painter.setBrush(qcolor(theme.panel, max(theme.panel_alpha, 0.7)))
        painter.drawRoundedRect(bar, 4, 4)
        painter.setClipping(False)
        if self.underMouse() or self.isDown():
            painter.setPen(QPen(qcolor(self.accent), 2))
            painter.setBrush(Qt.NoBrush)
            painter.drawRoundedRect(preview.adjusted(-0.5, -0.5, 0.5, 0.5), 12, 12)
        painter.setPen(qcolor(self.text_color))
        painter.setFont(fonts.make(("Inter", "Segoe UI"), 14, QFont.DemiBold))
        painter.drawText(QRectF(4, self.PREVIEW_H + 8, self.WIDTH - 8, 22), Qt.AlignLeft | Qt.AlignVCenter, self.template.name)
        painter.setPen(qcolor(self.text_color, 0.7))
        painter.setFont(fonts.make(("Inter", "Segoe UI"), 11))
        painter.drawText(QRectF(4, self.PREVIEW_H + 30, self.WIDTH - 8, 46), Qt.AlignLeft | Qt.AlignTop | Qt.TextWordWrap, self.template.description)

    def enterEvent(self, event) -> None:  # noqa: N802
        self.update()
        super().enterEvent(event)

    def leaveEvent(self, event) -> None:  # noqa: N802
        self.update()
        super().leaveEvent(event)
