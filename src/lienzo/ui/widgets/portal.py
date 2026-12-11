"""A portal: a folder on the desktop that unfolds to show what is inside.

Closed, it is a small tile with the folder's name. A click opens it with a
quick animation, growing away from the screen edges; inside you can open
files, enter subfolders, search, drag files out to any program and drop
files in. A click on the tile, Esc or a click anywhere else closes it.
Files dropped on the closed tile go into the folder too.
"""

from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import QEasingCurve, QPropertyAnimation, QRect, Qt, Signal
from PySide6.QtGui import QFont, QKeySequence, QShortcut
from PySide6.QtWidgets import (
    QApplication,
    QFileDialog,
    QFileIconProvider,
    QHBoxLayout,
    QLabel,
    QLayout,
    QMenu,
    QSizeGrip,
    QVBoxLayout,
    QWidget,
)

from ...core.geometry import open_rect
from ...core.layouts import PORTAL, SIZES
from ...core.listing import drop_into, list_folder
from .. import fonts
from ..folder_view import FolderView, open_folder
from ..menu import round_corners
from ..painting import css
from ..panel import WidgetWindow

OPEN_MS, CLOSE_MS = 190, 140
DEFAULT_OPEN = (440, 360)
MAX_WIDGET = 16_777_215  # Qt's "no limit"


class PortalWidget(WidgetWindow):
    kind = PORTAL
    room_for_effects = False  # thin: a shadow or glow would push its content out of the panel
    remove_requested = Signal(object)

    def build(self) -> None:
        self.setMinimumSize(0, 0)  # the base class fixes the size; a portal grows and shrinks
        self.setMaximumSize(MAX_WIDGET, MAX_WIDGET)
        self.is_open = False
        self._animation: QPropertyAnimation | None = None
        self.setAcceptDrops(True)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)
        layout.setSizeConstraint(QLayout.SetNoConstraint)  # the animation sets the size, not the content
        layout.addWidget(self._build_tile())
        self.view = FolderView(self.folder)
        self.view.status.connect(self.message)
        self.view.navigated.connect(lambda _path: self._refresh_tile())
        self.view.hide()
        self.view.setMinimumSize(0, 0)
        layout.addWidget(self.view, 1)
        grip_row = QHBoxLayout()
        grip_row.setContentsMargins(0, 0, 4, 4)
        grip_row.addStretch(1)
        self.grip = QSizeGrip(self)
        self.grip.setToolTip("Arrastra para cambiar el tamaño")
        self.grip.hide()
        grip_row.addWidget(self.grip)
        layout.addLayout(grip_row)

        QShortcut(QKeySequence(Qt.Key_Escape), self, self.close_portal)
        self._refresh_tile()
        self.resize(*SIZES[PORTAL])

    def _build_tile(self) -> QWidget:
        self.tile = QWidget()
        self.tile.setFixedHeight(SIZES[PORTAL][1])
        self.tile.setCursor(Qt.PointingHandCursor)
        row = QHBoxLayout(self.tile)
        row.setContentsMargins(16, 10, 14, 10)
        row.setSpacing(12)
        self.icon = QLabel()
        self.icon.setPixmap(QFileIconProvider().icon(QFileIconProvider.Folder).pixmap(32, 32))
        texts = QVBoxLayout()
        texts.setSpacing(1)
        self.name = QLabel()
        self.detail = QLabel()
        texts.addWidget(self.name)
        texts.addWidget(self.detail)
        self.chevron = QLabel("▾")
        row.addWidget(self.icon)
        row.addLayout(texts, 1)
        row.addWidget(self.chevron)
        return self.tile

    # ------------------------------------------------------------------ data
    @property
    def folder(self) -> Path:
        return Path(self.cfg.options.get("folder") or "")

    def open_size(self) -> tuple[int, int]:
        width, height = self.cfg.options.get("width"), self.cfg.options.get("height")
        if isinstance(width, int) and isinstance(height, int):
            return width, height
        return DEFAULT_OPEN

    def _refresh_tile(self) -> None:
        name = self.folder.name or str(self.folder) or "Sin carpeta"
        self.name.setText(self.name.fontMetrics().elidedText(name, Qt.ElideRight, 150))
        self.setToolTip(str(self.folder))
        self.setWindowTitle(f"Lienzo · {name}")
        if not self.folder.is_dir():
            self.detail.setText("Carpeta no encontrada")
        else:
            try:
                count = len(list_folder(self.folder))
            except OSError:
                count = 0
            self.detail.setText(f"{count} elemento{'s' if count != 1 else ''}")
        self.chevron.setText("▴" if self.is_open else "▾")

    def apply_theme(self) -> None:
        theme, style = self.theme, self.theme.style
        self.name.setFont(fonts.make(style.ui_fonts, 14, QFont.DemiBold))
        self.name.setStyleSheet(f"color: {css(theme.text)}; background: transparent;")
        missing = not self.folder.is_dir()
        self.detail.setFont(fonts.make(style.ui_fonts, 12))
        self.detail.setStyleSheet(f"color: {css((240, 110, 100) if missing else theme.text, 1.0 if missing else style.dim_alpha)}; background: transparent;")
        self.chevron.setStyleSheet(f"color: {css(theme.text, style.dim_alpha)}; background: transparent; font-size: 12px;")
        self.view.set_theme(theme)

    # ------------------------------------------------------------ open/close
    def tile_rect(self) -> QRect:
        width, height = SIZES[PORTAL]
        return QRect(self.cfg.x, self.cfg.y, width, height)

    def open(self) -> None:
        if self.is_open or self.animating or self.edit_mode or not self.folder.is_dir():
            if not self.folder.is_dir():
                self._refresh_tile()
                self.apply_theme()
            return
        self.is_open = True
        self._refresh_tile()
        self.view.load(self.folder)
        self.view.show()
        x, y, width, height = open_rect((self.cfg.x, self.cfg.y, *SIZES[PORTAL]), self.open_size(), self.area())
        self.raise_()
        self.activateWindow()
        self._animate(QRect(x, y, width, height), OPEN_MS, QEasingCurve.OutCubic, self._opened)

    def _opened(self) -> None:
        self.grip.show()
        self.grip.raise_()
        self.view.items.setFocus()

    def close_portal(self, *, animate: bool = True) -> None:
        if not self.is_open:
            return
        if self._animation is not None:
            self._animation.stop()
            self._animation = None
        self.is_open = False
        self.grip.hide()
        self._refresh_tile()
        if animate:
            self._animate(self.tile_rect(), CLOSE_MS, QEasingCurve.InOutCubic, self._closed)
        else:
            self._closed()

    def _closed(self) -> None:
        self.view.hide()
        self.setGeometry(self.tile_rect())

    def toggle(self) -> None:
        self.close_portal() if self.is_open else self.open()

    @property
    def animating(self) -> bool:
        return self._animation is not None

    def _animate(self, target: QRect, duration: int, curve, done) -> None:  # noqa: ANN001
        animation = QPropertyAnimation(self, b"geometry", self)
        animation.setDuration(duration)
        animation.setStartValue(self.geometry())
        animation.setEndValue(target)
        animation.setEasingCurve(curve)

        def finished() -> None:
            if self._animation is animation:
                self._animation = None
                done()

        animation.finished.connect(finished)
        self._animation = animation
        animation.start(QPropertyAnimation.DeleteWhenStopped)

    def finish_animation(self) -> None:
        """Jump to the end of the current animation (tests, and edit mode)."""
        if self._animation is not None:
            animation = self._animation
            animation.setCurrentTime(animation.duration())

    def set_edit_mode(self, enabled: bool) -> None:
        if enabled:
            self.close_portal(animate=False)  # a portal is moved closed
        super().set_edit_mode(enabled)

    # ------------------------------------------------------------ interaction
    def _on_tile(self, position) -> bool:  # noqa: ANN001
        return self.tile.geometry().contains(position)

    def can_move(self) -> bool:
        return not self.is_open and not self.animating

    def mouseReleaseEvent(self, event) -> None:  # noqa: N802
        if self.finish_drag(event):
            return  # it was moved, not clicked
        if event.button() == Qt.LeftButton and self._on_tile(event.position().toPoint()):
            self.toggle()
        super().mouseReleaseEvent(event)

    def changeEvent(self, event) -> None:  # noqa: N802
        # A click anywhere else closes it, unless one of its own menus or dialogs took the focus
        if event.type() == event.Type.ActivationChange and not self.isActiveWindow() and self.is_open:
            if QApplication.activePopupWidget() is None and QApplication.activeModalWidget() is None:
                self.close_portal()
        super().changeEvent(event)

    def contextMenuEvent(self, event) -> None:  # noqa: N802
        if not self._on_tile(event.pos()):
            return super().contextMenuEvent(event)
        self.tile_menu().exec(event.globalPos())

    def tile_menu(self) -> QMenu:
        menu = QMenu(self)
        round_corners(menu)
        menu.addAction("Abrir en el Explorador", lambda: open_folder(self.folder))
        menu.addAction("Cambiar carpeta…", self.choose_folder)
        menu.addSeparator()
        menu.addAction("Quitar este portal", lambda: self.remove_requested.emit(self))
        return menu

    def choose_folder(self) -> None:
        start = str(self.folder) if self.folder.is_dir() else str(Path.home())
        chosen = QFileDialog.getExistingDirectory(None, "Carpeta del portal", start)
        if chosen:
            self.set_folder(chosen)

    def set_folder(self, folder: str) -> None:
        self.close_portal(animate=False)
        self.cfg.options["folder"] = str(Path(folder))
        self.view.set_root(self.folder)
        self._refresh_tile()
        self.apply_theme()
        self.moved.emit()  # "something to save"

    # dropping files on the closed tile puts them in the folder
    def _dropped_paths(self, event) -> list[Path]:  # noqa: ANN001
        if self.is_open or not event.mimeData().hasUrls() or not self.folder.is_dir():
            return []
        return [Path(url.toLocalFile()) for url in event.mimeData().urls() if url.isLocalFile()]

    def dragEnterEvent(self, event) -> None:  # noqa: N802
        if self._dropped_paths(event):
            event.acceptProposedAction()

    def dropEvent(self, event) -> None:  # noqa: N802
        paths = self._dropped_paths(event)
        if not paths:
            return
        event.acceptProposedAction()
        done, failed = drop_into(paths, self.folder)
        self._refresh_tile()
        if failed:
            self.message.emit(f"No se ha podido mover {failed[0][0].name}: {failed[0][1]}")
        elif done:
            self.message.emit(f"{len(done)} elemento{'s' if len(done) != 1 else ''} en {self.folder.name}")

    def resizeEvent(self, event) -> None:  # noqa: N802
        super().resizeEvent(event)
        if self.is_open and not self.animating and self.grip.isVisible():
            self.cfg.options["width"], self.cfg.options["height"] = self.width(), self.height()
            self.moved.emit()
