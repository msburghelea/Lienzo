"""The picture behind the glass.

Real "blur what is behind the window" needs undocumented Windows calls that
cannot be given rounded corners. Lienzo does it the way desktop skins do: it
takes one screenshot of the clean desktop, blurs it, and each widget paints the
piece that falls behind it. The same screenshot gives the colours.
"""

from __future__ import annotations

from PySide6.QtCore import QPoint, QRect, QRectF, QSize, Qt
from PySide6.QtGui import QColor, QGuiApplication, QImage, QPainter, QPixmap, QScreen
from PySide6.QtWidgets import QGraphicsBlurEffect, QGraphicsPixmapItem, QGraphicsScene

from ..core.color import RGB, luminance
from ..core.geometry import Rect
from ..core.windows import covers

SHRINK = 4  # the blur is computed on a picture 4x smaller: faster and softer
BLUR_RADIUS = 9  # on the small picture: about 36 px on screen
SAMPLE_COLS, SAMPLE_ROWS = 96, 54


class Backdrop:
    """A blurred copy of one screen, addressed in that screen's logical pixels."""

    def __init__(self, blurred: QImage, screen_rect: QRect) -> None:
        self.image = blurred
        self.screen_rect = QRect(screen_rect)

    def paint(self, painter: QPainter, target: QRectF, where: QRect) -> None:
        """Paint into ``target`` the part of the desktop that lies under ``where`` (screen coords)."""
        sx = self.image.width() / max(1, self.screen_rect.width())
        sy = self.image.height() / max(1, self.screen_rect.height())
        source = QRectF(
            (where.x() - self.screen_rect.x()) * sx,
            (where.y() - self.screen_rect.y()) * sy,
            where.width() * sx,
            where.height() * sy,
        )
        painter.drawImage(target, self.image, source)

    def covers(self, where: QRect) -> bool:
        return self.screen_rect.contains(where.center())

    def extreme(self, where: QRect, *, brightest: bool = True) -> RGB | None:
        """The brightest (or darkest) spot of the desktop under ``where``; ``None`` if it is on another screen."""
        if not self.covers(where):
            return None
        sx = self.image.width() / max(1, self.screen_rect.width())
        sy = self.image.height() / max(1, self.screen_rect.height())
        found: RGB | None = None
        cols, rows = 8, 5
        for row in range(rows):
            y = int((where.y() - self.screen_rect.y() + (row + 0.5) * where.height() / rows) * sy)
            for col in range(cols):
                x = int((where.x() - self.screen_rect.x() + (col + 0.5) * where.width() / cols) * sx)
                if not (0 <= x < self.image.width() and 0 <= y < self.image.height()):
                    continue
                color = self.image.pixelColor(x, y)
                rgb = (color.red(), color.green(), color.blue())
                if found is None or (luminance(rgb) > luminance(found)) == brightest:
                    found = rgb
        return found


def grab_screen(screen: QScreen | None = None) -> QImage | None:
    """Screenshot of ``screen`` (the primary one by default), or ``None`` if it fails."""
    screen = screen or QGuiApplication.primaryScreen()
    if screen is None:
        return None
    pixmap = screen.grabWindow(0)
    if pixmap.isNull():
        return None
    return pixmap.toImage()


def blur(image: QImage, *, shrink: int = SHRINK, radius: int = BLUR_RADIUS) -> QImage:
    """A small, heavily blurred copy of ``image``."""
    size = QSize(max(1, image.width() // shrink), max(1, image.height() // shrink))
    small = image.scaled(size, Qt.IgnoreAspectRatio, Qt.SmoothTransformation)

    # The blur effect fades towards transparent at the borders. Painting the picture
    # on a larger canvas (filled with a stretched copy of itself) keeps the edges solid.
    pad = radius * 2
    canvas = QImage(size.width() + 2 * pad, size.height() + 2 * pad, QImage.Format_ARGB32_Premultiplied)
    painter = QPainter(canvas)
    painter.drawImage(canvas.rect(), small)
    painter.drawImage(QPoint(pad, pad), small)
    painter.end()

    scene = QGraphicsScene()
    item = QGraphicsPixmapItem(QPixmap.fromImage(canvas))
    effect = QGraphicsBlurEffect()
    effect.setBlurRadius(radius)
    effect.setBlurHints(QGraphicsBlurEffect.QualityHint)
    item.setGraphicsEffect(effect)
    scene.addItem(item)

    blurred = QImage(canvas.size(), QImage.Format_ARGB32_Premultiplied)
    blurred.fill(QColor(0, 0, 0))
    painter = QPainter(blurred)
    scene.render(painter, QRectF(blurred.rect()), QRectF(canvas.rect()))
    painter.end()
    return blurred.copy(pad, pad, size.width(), size.height())


def sample(image: QImage, exclude: list[Rect] | None = None) -> tuple[list[RGB], float]:
    """Colours on a grid over ``image``, skipping the ``exclude`` rectangles (image pixels).

    Returns the samples and the share of the picture (0-1) that was skipped.
    """
    exclude = exclude or []
    width, height = image.width(), image.height()
    if width <= 0 or height <= 0:
        return [], 1.0
    samples: list[RGB] = []
    skipped = 0
    for row in range(SAMPLE_ROWS):
        y = int((row + 0.5) * height / SAMPLE_ROWS)
        for col in range(SAMPLE_COLS):
            x = int((col + 0.5) * width / SAMPLE_COLS)
            if covers(exclude, x, y):
                skipped += 1
                continue
            color = image.pixelColor(x, y)
            samples.append((color.red(), color.green(), color.blue()))
    return samples, skipped / (SAMPLE_COLS * SAMPLE_ROWS)
