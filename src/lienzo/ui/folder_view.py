"""The inside of an open portal: a folder's content you can use right there.

(Comes from Vistazo, the first prototype of the portals, restyled for Lienzo's themes.)

Double click opens (or enters a folder), drag items out to any app, drop
files in to move them here, type to filter. It refreshes by itself when the
folder changes.
"""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path

from PySide6.QtCore import QFileInfo, QFileSystemWatcher, QMimeData, QObject, QPoint, QSize, Qt, QTimer, QUrl, Signal
from PySide6.QtGui import QDesktopServices, QGuiApplication, QIcon, QKeySequence, QShortcut
from PySide6.QtWidgets import (
    QAbstractItemView,
    QFileIconProvider,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QMenu,
    QToolButton,
    QVBoxLayout,
    QWidget,
)

from ..core import trash
from ..core.listing import Entry, drop_into, filter_entries, human_size, list_folder, new_folder, new_text_file, paste_into, rename
from ..core.peek import LEFT, MIDDLE_BUTTON, matches
from ..core.shortcuts import SHORTCUT_SUFFIXES, display_name
from ..core.style import Theme
from .icons import shortcut_icon, styled_icon
from .menu import round_corners
from .painting import css

PATH_ROLE = Qt.UserRole
_OWN_ICON = {".lnk", ".url", ".exe", ".ico"}


class PeekRequests(QObject):
    """Where every folder view asks for a folder preview: (folder, global point)."""

    requested = Signal(str, QPoint)


_peek_requests: PeekRequests | None = None


def peek_requests() -> PeekRequests:
    global _peek_requests  # noqa: PLW0603 - one for the whole app, like the clipboard
    if _peek_requests is None:
        _peek_requests = PeekRequests()
    return _peek_requests


class ItemList(QListWidget):
    """Icon grid that can drag files out and accept files dropped in."""

    files_dropped = Signal(list)

    def __init__(self) -> None:
        super().__init__()
        self.setObjectName("Items")
        self.setViewMode(QListWidget.IconMode)
        self.setResizeMode(QListWidget.Adjust)
        self.setMovement(QListWidget.Static)
        self.setWordWrap(True)
        self.setIconSize(QSize(40, 40))
        self.setGridSize(QSize(102, 98))  # room for two lines of name
        self.setTextElideMode(Qt.ElideMiddle)  # keep the extension visible: "presupu…mudanza.pdf"
        self.setSpacing(2)
        self.setSelectionMode(QAbstractItemView.ExtendedSelection)
        self.setEditTriggers(QAbstractItemView.NoEditTriggers)  # renaming only with F2 or the menu
        self.setDragDropMode(QAbstractItemView.DragDrop)
        self.setDefaultDropAction(Qt.CopyAction)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)

    def mousePressEvent(self, event) -> None:  # noqa: N802
        """The preview gesture on a folder shows it in a small window instead of selecting it."""
        buttons = {Qt.LeftButton: LEFT, Qt.MiddleButton: MIDDLE_BUTTON}
        mods = event.modifiers()
        item = self.itemAt(event.position().toPoint())
        if item is not None and matches(FolderView.peek_gesture, buttons.get(event.button(), ""), ctrl=bool(mods & Qt.ControlModifier),
                                        alt=bool(mods & Qt.AltModifier), shift=bool(mods & Qt.ShiftModifier)):  # fmt: skip
            path = Path(item.data(PATH_ROLE))
            if path.is_dir():
                event.accept()
                peek_requests().requested.emit(str(path), event.globalPosition().toPoint())
                return
        super().mousePressEvent(event)

    # dragging out: hand other apps real files
    def mimeData(self, items) -> QMimeData:  # noqa: N802 (Qt naming)
        data = QMimeData()
        data.setUrls([QUrl.fromLocalFile(item.data(PATH_ROLE)) for item in items])
        return data

    def mimeTypes(self) -> list[str]:  # noqa: N802
        return ["text/uri-list"]

    def supportedDropActions(self):  # noqa: N802
        return Qt.CopyAction | Qt.MoveAction

    # dropping in: files from Explorer or another portal
    def _local_paths(self, event) -> list[Path]:
        if event.source() is self or not event.mimeData().hasUrls():
            return []
        return [Path(u.toLocalFile()) for u in event.mimeData().urls() if u.isLocalFile()]

    def dragEnterEvent(self, event) -> None:  # noqa: N802
        event.acceptProposedAction() if self._local_paths(event) else event.ignore()

    def dragMoveEvent(self, event) -> None:  # noqa: N802
        event.acceptProposedAction() if self._local_paths(event) else event.ignore()

    def dropEvent(self, event) -> None:  # noqa: N802
        paths = self._local_paths(event)
        if paths:
            event.acceptProposedAction()
            self.files_dropped.emit(paths)


class FolderView(QWidget):
    peek_gesture: str | None = None  # the folder preview gesture for every view (None = off); set by the app

    navigated = Signal(object)  # Path now shown
    status = Signal(str)
    portal_requested = Signal(str)  # "make a portal of this folder" (offered when offer_portals is on)

    def __init__(self, root: Path, parent: QWidget | None = None, *, extra_roots: list[Path] | None = None,
                 icon_size: int = 40, offer_portals: bool = False) -> None:  # fmt: skip
        super().__init__(parent)
        self.setObjectName("FolderView")
        self.root = Path(root)
        # At the top level the content of these folders is shown too (the desktop is the
        # user's Desktop folder plus the Public one); what is dropped in goes to ``root``.
        self.extra_roots = [Path(p) for p in extra_roots or []]
        self.offer_portals = offer_portals
        self.current = self.root
        self._entries: list[Entry] = []
        self._icons = QFileIconProvider()
        self._icon_cache: dict[str, QIcon] = {}
        self._theme: Theme | None = None

        layout = QVBoxLayout(self)
        layout.setContentsMargins(10, 0, 10, 8)
        layout.setSpacing(6)

        bar = QHBoxLayout()
        bar.setSpacing(4)
        self.back = QToolButton()
        self.back.setText("←")
        self.back.setToolTip("Volver")
        self.back.clicked.connect(self.go_back)
        self.where = QLabel()
        self.where.setObjectName("Muted")
        self.search = QLineEdit()
        self.search.setObjectName("Search")
        self.search.setPlaceholderText("Buscar…")
        self.search.setClearButtonEnabled(True)
        self.search.setFixedWidth(130)
        self.search.textChanged.connect(self._fill)
        bar.addWidget(self.back)
        bar.addWidget(self.where, 1)
        bar.addWidget(self.search)
        layout.addLayout(bar)

        self.items = ItemList()
        if icon_size != 40:
            self.items.setIconSize(QSize(icon_size, icon_size))
            self.items.setGridSize(QSize(icon_size + 62, icon_size + 58))
        self.items.itemActivated.connect(self._activate)
        self.items.files_dropped.connect(self._receive)
        self.items.setContextMenuPolicy(Qt.CustomContextMenu)
        self.items.customContextMenuRequested.connect(self._menu)
        layout.addWidget(self.items, 1)

        self.footer = QLabel()
        self.footer.setObjectName("Muted")
        layout.addWidget(self.footer)

        QShortcut(QKeySequence(Qt.Key_Backspace), self.items, self.go_back)
        for keys, action in (
            (QKeySequence.Delete, self.delete_selected),
            (QKeySequence(Qt.Key_F2), self.rename_selected),
            (QKeySequence("Ctrl+Shift+N"), self.create_folder),
            (QKeySequence.Copy, self.copy_selected),
            (QKeySequence.Paste, self.paste),
            (QKeySequence(Qt.Key_F5), self.reload),
        ):
            QShortcut(keys, self.items, action, context=Qt.WidgetWithChildrenShortcut)
        self.items.itemChanged.connect(self._renamed)
        self._renaming: QListWidgetItem | None = None

        self._watcher = QFileSystemWatcher(self)
        self._watcher.directoryChanged.connect(lambda _path: self._reload_timer.start())
        self._reload_timer = QTimer(self, singleShot=True, interval=250, timeout=self.reload)
        self.load(self.root)

    # ------------------------------------------------------------ navigation
    def load(self, folder: Path) -> None:
        self.current = Path(folder)
        self.search.blockSignals(True)
        self.search.clear()
        self.search.blockSignals(False)
        if self._watcher.directories():
            self._watcher.removePaths(self._watcher.directories())
        watched = [self.current, *(self.extra_roots if self.current == self.root else [])]
        for folder in watched:
            if folder.is_dir():
                self._watcher.addPath(str(folder))
        self.reload()
        self.navigated.emit(self.current)

    def reload(self) -> None:
        try:
            self._entries = list_folder(self.current)
            error = ""
        except OSError as exc:
            self._entries, error = [], f"No se puede abrir: {exc.strerror or exc}"
        if self.current == self.root and self.extra_roots:
            seen = {entry.name.lower() for entry in self._entries}
            for folder in self.extra_roots:
                try:
                    extra = list_folder(folder)
                except OSError:
                    continue
                for entry in extra:
                    if entry.name.lower() not in seen:
                        seen.add(entry.name.lower())
                        self._entries.append(entry)
            self._entries.sort(key=lambda e: (not e.is_dir, e.name.lower()))
        inside = self.current != self.root
        self.back.setVisible(inside)
        self.where.setText(self.current.name if inside else "")
        self.where.setToolTip(str(self.current))
        self._fill()
        if error:
            self.footer.setText(error)

    def set_theme(self, theme: Theme) -> None:
        """Colours of the list, the search box and the texts, from the theme of the portal."""
        look = (theme.text, theme.accent, theme.panel, theme.icons)
        if look != getattr(self, "_icon_look", None):
            self._icon_look = look
            self._theme = theme
            self._icon_cache = {}  # icons follow the style: draw them again
            if self._entries:
                self._fill()
        self._theme = theme
        text, accent, dim = theme.text, theme.accent, theme.style.dim_alpha
        if getattr(self, "_theme_key", None) == (text, accent, dim):
            return  # re-applying a style sheet repaints every item: only when it changes
        self._theme_key = (text, accent, dim)
        self.setStyleSheet(
            f"""
            QWidget#FolderView, QWidget#FolderView QLabel {{ background: transparent; }}
            QLabel#Muted {{ color: {css(text, dim)}; font-size: 12px; }}
            QListWidget#Items {{ background: transparent; border: none; outline: 0; color: {css(text)}; font-size: 12px; }}
            QListWidget#Items::item {{ border-radius: 8px; padding: 4px; color: {css(text)}; }}
            QListWidget#Items::item:hover {{ background: {css(text, 0.10)}; }}
            QListWidget#Items::item:selected {{ background: {css(accent, 0.30)}; border: 1px solid {css(accent, 0.6)}; color: {css(text)}; }}
            QLineEdit#Search {{ background: {css(text, 0.08)}; color: {css(text)}; border: 1px solid {css(text, 0.14)};
                border-radius: 8px; padding: 4px 8px; font-size: 12px; selection-background-color: {css(accent)}; }}
            QLineEdit#Search:focus {{ border-color: {css(accent)}; }}
            QToolButton {{ background: transparent; border: none; border-radius: 6px; padding: 3px 8px; color: {css(text, dim)}; font-size: 14px; }}
            QToolButton:hover {{ background: {css(text, 0.10)}; color: {css(text)}; }}
            QScrollBar:vertical {{ background: transparent; width: 6px; margin: 2px 0; }}
            QScrollBar::handle:vertical {{ background: {css(text, 0.25)}; border-radius: 3px; min-height: 24px; }}
            QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical {{ height: 0; }}
            QScrollBar::add-page:vertical, QScrollBar::sub-page:vertical {{ background: transparent; }}
            """
        )

    def go_back(self) -> None:
        if self.current != self.root:
            self.load(self.current.parent)

    def set_root(self, root: Path) -> None:
        self.root = Path(root)
        self.load(self.root)

    # --------------------------------------------------------------- content
    def _fill(self) -> None:
        shown = filter_entries(self._entries, self.search.text())
        self.items.clear()
        for entry in shown:
            item = QListWidgetItem(self._icon_for(entry), shown_name(entry.path) if not entry.is_dir else entry.name)
            item.setData(PATH_ROLE, str(entry.path))
            item.setFlags(item.flags() | Qt.ItemIsEditable)
            item.setToolTip(entry.name if entry.is_dir else f"{entry.name}\n{human_size(entry.size)}")
            item.setTextAlignment(Qt.AlignHCenter | Qt.AlignTop)
            self.items.addItem(item)
        files = [e for e in self._entries if not e.is_dir]
        folders = len(self._entries) - len(files)
        if self.search.text().strip():
            text = f"{len(shown)} de {len(self._entries)} elementos"
        elif not self._entries:
            text = "Carpeta vacía. Suelta archivos aquí."
        else:
            parts = []
            if folders:
                parts.append(f"{folders} carpeta{'s' if folders != 1 else ''}")
            if files:
                parts.append(f"{len(files)} archivo{'s' if len(files) != 1 else ''} · {human_size(sum(e.size for e in files))}")
            text = " · ".join(parts)
        self.footer.setText(text)

    def _icon_for(self, entry: Entry) -> QIcon:
        """The icon of an entry in the look of the style (original, plate, monochrome…). Cached by type."""
        suffix = entry.path.suffix.lower()
        key = "::carpeta" if entry.is_dir else (str(entry.path) if suffix in _OWN_ICON else suffix)
        if key in self._icon_cache:
            return self._icon_cache[key]
        size, ratio = self.items.iconSize().width(), self.devicePixelRatioF()
        if suffix in SHORTCUT_SUFFIXES and not entry.is_dir:
            icon = shortcut_icon(str(entry.path), self._theme, size, ratio)
        else:
            raw = self._icons.icon(QFileIconProvider.Folder) if entry.is_dir else self._icons.icon(QFileInfo(str(entry.path)))
            icon = QIcon(styled_icon(raw, self._theme, size, ratio)) if self._theme is not None else raw
        self._icon_cache[key] = icon
        return icon

    # --------------------------------------------------------------- actions
    def _activate(self, item: QListWidgetItem) -> None:
        path = Path(item.data(PATH_ROLE))
        if path.is_dir():
            self.load(path)
        else:
            QDesktopServices.openUrl(QUrl.fromLocalFile(str(path)))

    def _receive(self, paths: list[Path]) -> None:
        done, failed = drop_into(paths, self.current)
        self.reload()
        if failed:
            self.status.emit(f"No se ha podido mover {failed[0][0].name}: {failed[0][1]}")
        elif done:
            self.status.emit(f"{len(done)} elemento{'s' if len(done) != 1 else ''} añadido{'s' if len(done) != 1 else ''}")

    # ---------------------------------------------------------- file actions
    def selected_paths(self) -> list[Path]:
        return [Path(item.data(PATH_ROLE)) for item in self.items.selectedItems()]

    def delete_selected(self) -> None:
        self.delete(self.selected_paths())

    def delete(self, paths: list[Path]) -> None:
        """To the Recycle Bin (it can be restored from there)."""
        if not paths:
            return
        failed = trash.recycle(paths)
        self.reload()
        gone = len(paths) - len(failed)
        if failed:
            self.status.emit(f"No se ha podido borrar {failed[0][0].name}: {failed[0][1]}")
        else:
            self.status.emit(f"{gone} elemento{'s' if gone != 1 else ''} a la papelera" if gone != 1 else f"«{shown_name(paths[0])}» a la papelera")

    def create_folder(self) -> None:
        self._create(new_folder)

    def create_text_file(self) -> None:
        self._create(new_text_file)

    def _create(self, make) -> None:  # noqa: ANN001
        self.search.clear()
        try:
            path = make(self.current)
        except OSError as exc:
            self.status.emit(f"No se ha podido crear: {exc.strerror or exc}")
            return
        self.reload()
        item = self._item_for(path)
        if item is not None:
            self.items.setCurrentItem(item)
            self._start_rename(item)

    def _item_for(self, path: Path) -> QListWidgetItem | None:
        for index in range(self.items.count()):
            if Path(self.items.item(index).data(PATH_ROLE)) == path:
                return self.items.item(index)
        return None

    def rename_selected(self) -> None:
        items = self.items.selectedItems()
        if len(items) == 1:
            self._start_rename(items[0])

    def _start_rename(self, item: QListWidgetItem) -> None:
        self._renaming = item
        self.items.editItem(item)

    def _renamed(self, item: QListWidgetItem) -> None:
        if item is not self._renaming:
            return
        self._renaming = None
        path = Path(item.data(PATH_ROLE))
        new_name = item.text().strip()
        if path.suffix.lower() in SHORTCUT_SUFFIXES and not new_name.lower().endswith(path.suffix.lower()):
            new_name += path.suffix  # shortcuts are shown without it, so it is added back
        if new_name == path.name:
            return
        try:
            rename(path, new_name)
        except ValueError as exc:
            self.status.emit(f"No se ha podido cambiar el nombre: {exc}")
        except OSError as exc:
            self.status.emit(f"No se ha podido cambiar el nombre: {exc.strerror or exc}")
        QTimer.singleShot(0, self.reload)

    def copy_selected(self) -> None:
        paths = self.selected_paths()
        if paths:
            data = QMimeData()
            data.setUrls([QUrl.fromLocalFile(str(p)) for p in paths])
            QGuiApplication.clipboard().setMimeData(data)
            self.status.emit(f"{len(paths)} copiado{'s' if len(paths) != 1 else ''}")

    def can_paste(self) -> bool:
        data = QGuiApplication.clipboard().mimeData()
        return data is not None and data.hasUrls() and any(u.isLocalFile() for u in data.urls())

    def paste(self) -> None:
        if not self.can_paste():
            return
        sources = [Path(u.toLocalFile()) for u in QGuiApplication.clipboard().mimeData().urls() if u.isLocalFile()]
        done, failed = paste_into(sources, self.current)
        self.reload()
        if failed:
            self.status.emit(f"No se ha podido pegar {failed[0][0].name}: {failed[0][1]}")
        elif done:
            self.status.emit(f"{len(done)} elemento{'s' if len(done) != 1 else ''} pegado{'s' if len(done) != 1 else ''}")

    def _menu(self, pos) -> None:
        self.context_menu(self.items.itemAt(pos)).exec(self.items.viewport().mapToGlobal(pos))

    def context_menu(self, item: QListWidgetItem | None) -> QMenu:
        menu = QMenu(self)
        round_corners(menu)
        if item is not None:
            path = Path(item.data(PATH_ROLE))
            menu.addAction("Abrir", lambda: self._activate(item))
            if path.is_dir() and FolderView.peek_gesture is not None:
                where = self.items.viewport().mapToGlobal(self.items.visualItemRect(item).center())
                menu.addAction("Vista previa", lambda: peek_requests().requested.emit(str(path), where))
            if self.offer_portals and path.is_dir():
                menu.addAction("Crear un portal en el escritorio", lambda: self.portal_requested.emit(str(path)))
            menu.addAction("Mostrar en el Explorador", lambda: show_in_explorer(path))
            menu.addSeparator()
            if not item.isSelected():
                self.items.clearSelection()
                item.setSelected(True)
            menu.addAction("Copiar\tCtrl+C", self.copy_selected)
            menu.addAction("Copiar ruta", lambda: QGuiApplication.clipboard().setText(str(path)))
            menu.addAction("Cambiar nombre\tF2", lambda: self._start_rename(item))
            count = len(self.items.selectedItems())
            menu.addAction(f"Eliminar{f' ({count})' if count > 1 else ''}\tSupr", self.delete_selected)
        else:
            new = menu.addMenu("Nuevo")
            round_corners(new)
            new.addAction("Carpeta\tCtrl+Mayús+N", self.create_folder)
            new.addAction("Documento de texto", self.create_text_file)
            paste = menu.addAction("Pegar\tCtrl+V", self.paste)
            paste.setEnabled(self.can_paste())
            menu.addSeparator()
            menu.addAction("Abrir esta carpeta en el Explorador", lambda: open_folder(self.current))
            menu.addAction("Papelera de reciclaje", trash.open_bin)
            menu.addAction("Actualizar\tF5", self.reload)
        return menu


def shown_name(path: Path) -> str:
    """What a file is called on screen: shortcuts without ".lnk", ".url" or "- Acceso directo", like Windows."""
    return display_name(path) if path.suffix.lower() in SHORTCUT_SUFFIXES else path.name


def open_folder(folder: Path) -> None:
    QDesktopServices.openUrl(QUrl.fromLocalFile(str(folder)))


def show_in_explorer(path: Path) -> None:
    """Open Explorer with the item selected (Windows), or its folder elsewhere."""
    if sys.platform == "win32":
        subprocess.Popen(["explorer", "/select,", str(path)])
    else:
        open_folder(path.parent)
