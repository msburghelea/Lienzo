"""Shortcuts, the control panel at any size, files on the desktop and notes with tasks."""


import pytest
from PySide6.QtCore import QMimeData, QPoint, QRect, Qt
from PySide6.QtGui import QColor, QGuiApplication, QImage
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QLineEdit

from lienzo import app as app_module
from lienzo.app import Lienzo
from lienzo.core import trash
from lienzo.core.config import (
    HOTKEY_KEYS,
    Config,
    WidgetConfig,
    load_config,
    save_config,
)
from lienzo.core.layouts import NOTES
from lienzo.core.listing import (
    name_problem,
    new_folder,
    new_text_file,
    paste_into,
    rename,
)
from lienzo.ui import hotkeys
from lienzo.ui.folder_view import FolderView
from lienzo.ui.widgets import dock as dock_module
from lienzo.ui.widgets.notes import BOX, DONE, NotesWidget, toggled_line

AREA = (0, 0, 1920, 1032)


# ------------------------------------------------------------------ shortcuts
def test_hotkeys_fall_back_when_one_is_taken(app):
    taken = {hotkeys.HOTKEYS["ctrl+alt+espacio"][1:]}  # another program has Ctrl + Alt + Space
    registered, removed = [], []

    def register(ident, mods, vk):
        if (mods, vk) in taken:
            return False
        registered.append(ident)
        return True

    manager = hotkeys.HotkeyManager(register=register, unregister=removed.append)
    fired = []
    assert manager.set("rueda", "ctrl+alt+espacio", lambda: fired.append("rueda"), fallback=True)
    assert manager.active("rueda") == "win+alt+espacio" and "rueda" not in manager.failed
    assert not manager.set("buscar", "ctrl+alt+espacio", lambda: None)  # no fallback asked: it fails
    assert "buscar" in manager.failed and manager.active("buscar") is None
    assert manager.set("buscar", "win+alt+espacio", lambda: fired.append("buscar"), fallback=True)
    assert manager.active("buscar") == "alt+espacio"  # Lienzo never takes a shortcut twice
    manager._bridge.pressed.emit("rueda")  # as the shortcut thread does
    QApplication.processEvents()
    assert fired == ["rueda"]
    manager.remove("rueda")
    assert removed and manager.active("rueda") is None
    assert manager.set("rueda", "ninguno", lambda: None) and manager.active("rueda") is None


def test_hotkey_choices_and_config():
    assert set(HOTKEY_KEYS) == set(hotkeys.HOTKEYS)
    assert hotkeys.hotkey_name("ctrl+espacio") == "Ctrl + Espacio" and hotkeys.valid_hotkey("x", "alt+q") == "alt+q"


def test_shortcut_settings_are_saved(tmp_path):
    path = tmp_path / "c.json"
    save_config(Config(search_hotkey="ctrl+espacio", wheel_hotkey="ninguno", dim_with_apps=True), path)
    loaded = load_config(path)
    assert (loaded.search_hotkey, loaded.wheel_hotkey, loaded.dim_with_apps) == ("ctrl+espacio", "ninguno", True)
    path.write_text('{"search_hotkey": "f13"}', encoding="utf-8")
    assert load_config(path).search_hotkey == "alt+espacio"


class FakeHotkeys:
    def __init__(self, refuse=()):
        self.keys, self.failed, self.refuse = {}, set(), set(refuse)

    def set(self, name, key, callback, fallback=False):
        self.failed.discard(name)
        if key in self.refuse:
            self.failed.add(name)
            return False
        self.keys[name] = (key, callback)
        return True

    def active(self, name):
        return self.keys[name][0] if name in self.keys else None

    def remove(self, name):
        self.keys.pop(name, None)

    def clear(self):
        self.keys.clear()


@pytest.fixture
def make(app, monkeypatch, tmp_path):
    monkeypatch.setattr(dock_module, "special_folder", lambda name: tmp_path / "vacio")
    created = []

    def _make(config=None):
        image = QImage(1920, 1080, QImage.Format_ARGB32_Premultiplied)
        image.fill(QColor(30, 30, 60))
        lienzo = Lienzo(app, config if config is not None else Config(), save=lambda c: None, area=AREA,
                        screen_rect=QRect(0, 0, 1920, 1080), grab=lambda: image, window_rects=lambda: [], tray=False)  # fmt: skip
        created.append(lienzo)
        return lienzo

    yield _make
    for lienzo in created:
        lienzo._retry_timer.stop()
        lienzo._save_timer.stop()
        for window in [lienzo.panel, lienzo.quick_search, *lienzo.peek_popups]:
            if window is not None:
                window.close()
        try:
            app.aboutToQuit.disconnect(lienzo.shutdown)
        except (RuntimeError, TypeError):
            pass
        for widget in list(lienzo.widgets.values()):
            for timer_name in ("_poll", "_timer", "_ticker"):
                if hasattr(widget, timer_name):
                    getattr(widget, timer_name).stop()
            widget.close()


def test_app_registers_and_changes_the_search_shortcut(make, monkeypatch):
    fake = FakeHotkeys(refuse={"alt+espacio"})
    monkeypatch.setattr(app_module, "make_hotkeys", lambda: fake)
    lienzo = make()
    assert lienzo.hotkey_failed("buscar")  # someone else has Alt + Space
    lienzo.open_panel("sistema")
    assert "Otro programa" in lienzo.panel.search_key_note.text()
    box = lienzo.panel.search_key_box
    box.setCurrentIndex(box.findData("ctrl+espacio"))
    assert lienzo.config.search_hotkey == "ctrl+espacio" and fake.keys["buscar"][0] == "ctrl+espacio"
    assert not lienzo.hotkey_failed("buscar") and lienzo.panel.search_key_note.text() == ""
    fake.keys["buscar"][1]()  # the shortcut opens the search
    assert lienzo.quick_search.isVisible()
    lienzo.set_quick_search(False)
    assert "buscar" not in fake.keys


# ------------------------------------------------------------- control panel
def test_the_control_panel_fits_a_narrow_window(make):
    lienzo = make()
    lienzo.open_panel()
    panel = lienzo.panel
    lienzo.new_style()  # so the style editor has all its controls
    panel.sync()
    for width in (560, 760, 1100):
        panel.resize(width, 600)
        QApplication.processEvents()
        for index in range(panel.stack.count()):
            panel.stack.setCurrentIndex(index)
            QApplication.processEvents()
            area = panel.stack.widget(index)
            assert area.horizontalScrollBarPolicy() == Qt.ScrollBarAlwaysOff
            assert area.widget().minimumSizeHint().width() <= area.viewport().width() + 2, (width, index)
    panel.resize(560, 600)
    QApplication.processEvents()
    assert panel.side.width() == 165 and panel._card_columns <= 2
    panel.resize(1100, 600)
    QApplication.processEvents()
    assert panel.side.width() == 200 and panel._card_columns >= 4


# ---------------------------------------------------------------- the files
def test_create_rename_and_paste(tmp_path):
    folder = new_folder(tmp_path)
    again = new_folder(tmp_path)
    assert folder.name == "Nueva carpeta" and again.name == "Nueva carpeta (1)"
    text = new_text_file(tmp_path)
    assert text.name == "Nuevo documento de texto.txt" and text.read_text() == ""
    renamed = rename(text, "  lista.txt ")
    assert renamed == tmp_path / "lista.txt" and not text.exists()
    for bad, reason in (("a:b", "no puede llevar"), ("con.txt", "reserva"), ("nota.", "punto"), ("", "vacío")):
        assert reason in name_problem(bad)
        with pytest.raises(ValueError):
            rename(renamed, bad)
    with pytest.raises(ValueError, match="ya hay"):
        rename(renamed, "Nueva carpeta")
    done, failed = paste_into([renamed, folder], tmp_path)
    assert {p.name for p in done} == {"lista (1).txt", "Nueva carpeta (2)"} and failed == []
    assert renamed.exists()  # a paste copies


def test_the_recycle_bin_stand_in(tmp_path):
    victim = tmp_path / "borrar.txt"
    victim.write_text("adiós")
    assert trash.info() == trash.BinInfo(0, 0)
    assert trash.recycle([victim, tmp_path / "no-existe"]) == []
    assert not victim.exists() and trash.info() == trash.BinInfo(1, 6)
    assert trash.empty() and trash.info() == trash.BinInfo(0, 0)


def test_folder_view_creates_renames_deletes_and_pastes(app, theme, tmp_path):
    root = tmp_path / "escritorio"
    root.mkdir()
    (root / "foto.jpg").write_text("x")
    (root / "Steam.lnk").write_bytes(b"")
    view = FolderView(root)
    view.set_theme(theme)
    view.show()
    messages = []
    view.status.connect(messages.append)
    menu = view.context_menu(None)
    assert [a.text() for a in menu.actions()][:2] == ["Nuevo", "Pegar\tCtrl+V"]
    view.create_folder()
    assert (root / "Nueva carpeta").is_dir()
    editor = view.items.viewport().findChild(QLineEdit)
    assert editor is not None  # straight into renaming, like Explorer
    editor.setText("Proyectos")
    QTest.keyClick(editor, Qt.Key_Return)
    QApplication.processEvents()
    assert (root / "Proyectos").is_dir() and not (root / "Nueva carpeta").exists()
    # a shortcut keeps its extension when renamed
    item = next(view.items.item(i) for i in range(view.items.count()) if view.items.item(i).text() == "Steam")
    view._start_rename(item)
    item.setText("Juegos")
    QApplication.processEvents()
    assert (root / "Juegos.lnk").exists()
    # copy and paste
    item = next(view.items.item(i) for i in range(view.items.count()) if view.items.item(i).text() == "foto.jpg")
    view.items.clearSelection()
    item.setSelected(True)
    view.copy_selected()
    view.paste()
    assert (root / "foto (1).jpg").exists()
    # delete goes to the Recycle Bin
    item = next(view.items.item(i) for i in range(view.items.count()) if view.items.item(i).text() == "foto (1).jpg")
    view.items.clearSelection()
    item.setSelected(True)
    QTest.keyClick(view.items, Qt.Key_Delete)
    assert not (root / "foto (1).jpg").exists() and trash.info().items == 1
    assert "papelera" in messages[-1]
    texts = [a.text() for a in view.context_menu(view.items.item(0)).actions()]
    assert "Cambiar nombre\tF2" in texts and any(t.startswith("Eliminar") for t in texts)
    QGuiApplication.clipboard().setMimeData(QMimeData())
    assert not view.can_paste()
    view.close()


# --------------------------------------------------------------------- notes
def test_toggled_line():
    assert toggled_line("☐ pan", add_box=True) == "☑ pan"
    assert toggled_line("☑ pan", add_box=True) == "☐ pan"
    assert toggled_line("pan", add_box=True) == "☐ pan" and toggled_line("pan", add_box=False) == "☑ pan"
    assert toggled_line("   ", add_box=True) is None


def test_notes_are_a_task_list(app, theme):
    notes = NotesWidget(WidgetConfig(NOTES, NOTES), theme, None, AREA)
    notes.show()
    notes.editor.setPlainText("Compras")
    notes.editor.moveCursor(notes.editor.textCursor().MoveOperation.End)
    notes.list_button.click()
    assert notes.editor.toPlainText() == f"{BOX} Compras"
    notes.editor.moveCursor(notes.editor.textCursor().MoveOperation.End)
    QTest.keyClick(notes.editor, Qt.Key_Return)
    QTest.keyClicks(notes.editor, "pan")
    assert notes.editor.toPlainText() == f"{BOX} Compras\n{BOX} pan"  # the next line is a task too
    QTest.keyClick(notes.editor, Qt.Key_Return, Qt.ControlModifier)
    assert notes.editor.toPlainText() == f"{BOX} Compras\n{DONE} pan"
    # a click on the first box
    block = notes.editor.document().firstBlock()
    rect = notes.editor.blockBoundingGeometry(block).translated(notes.editor.contentOffset())
    QTest.mouseClick(notes.editor.viewport(), Qt.LeftButton, Qt.NoModifier, QPoint(int(rect.x()) + 3, int(rect.center().y())))
    assert notes.editor.toPlainText().startswith(f"{DONE} Compras")
    notes.editor.undo()
    assert notes.editor.toPlainText().startswith(f"{BOX} Compras")  # one undo step
    QTest.keyClick(notes.editor, Qt.Key_End)
    notes.editor.moveCursor(notes.editor.textCursor().MoveOperation.End)
    QTest.keyClick(notes.editor, Qt.Key_Return)
    QTest.keyClick(notes.editor, Qt.Key_Return)  # an empty task ends the list
    assert notes.editor.toPlainText().endswith(f"{DONE} pan\n")
    notes._save_timer.stop()
    notes.close()


def test_the_menu_shortcut(make, monkeypatch):
    fake = FakeHotkeys()
    monkeypatch.setattr(app_module, "make_hotkeys", lambda: fake)
    lienzo = make()
    assert fake.keys["rueda"][0] == "ctrl+alt+espacio" and fake.keys["buscar"][0] == "alt+espacio"
    fake.keys["rueda"][1]()  # the shortcut opens the menu, in the shape chosen
    assert lienzo.navigator().isVisible()
    lienzo.set_wheel_hotkey("alt+q")
    assert fake.keys["rueda"][0] == "alt+q" and "Alt + Q" in lienzo._wheel_action.text()
    lienzo.set_wheel(False)
    assert "rueda" not in fake.keys
    lienzo.navigator().close()
