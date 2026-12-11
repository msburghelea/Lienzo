import sys
from pathlib import Path

import pytest
from PySide6.QtCore import QPoint, QRect, Qt
from PySide6.QtGui import QColor, QImage
from PySide6.QtTest import QTest

from lienzo import app as app_module
from lienzo.app import Lienzo
from lienzo.core import peek_win32
from lienzo.core.config import Config, load_config, save_config
from lienzo.core.peek import ALT, CTRL, LEFT, MIDDLE, MIDDLE_BUTTON, matches, popup_rect, target_folder, valid_gesture
from lienzo.ui import peek as peek_module
from lienzo.ui.folder_view import PATH_ROLE, FolderView, peek_requests
from lienzo.ui.peek import PeekPopup, PeekService, to_logical
from lienzo.ui.widgets import dock as dock_module

AREA = (0, 0, 1920, 1032)


def wait_for(condition, timeout_ms=2000):
    """Let queued signals and timers run until ``condition`` holds (other tests can leave the loop busy)."""
    for _ in range(timeout_ms // 10):
        if condition():
            return True
        QTest.qWait(10)
    return condition()


@pytest.fixture
def tree(tmp_path):
    root = tmp_path / "raiz"
    (root / "Fotos" / "2026").mkdir(parents=True)
    (root / "Fotos" / "playa.jpg").write_text("x")
    (root / "notas.txt").write_text("x")
    return root


@pytest.fixture
def requests():
    got = []
    signal = peek_requests().requested
    slot = lambda path, where: got.append((path, where))  # noqa: E731
    signal.connect(slot)
    yield got
    signal.disconnect(slot)


# ---------------------------------------------------------------------- pure
@pytest.mark.parametrize(
    "gesture, button, ctrl, alt, shift, expected",
    [
        (CTRL, LEFT, True, False, False, True),
        (CTRL, LEFT, False, False, False, False),
        (CTRL, LEFT, True, True, False, False),  # Ctrl + Alt is something else
        (CTRL, LEFT, True, False, True, False),  # Ctrl + Shift selects a range in Explorer
        (CTRL, MIDDLE_BUTTON, True, False, False, False),
        (ALT, LEFT, False, True, False, True),
        (ALT, LEFT, True, False, False, False),
        (MIDDLE, MIDDLE_BUTTON, False, False, False, True),
        (MIDDLE, MIDDLE_BUTTON, True, False, False, False),
        (MIDDLE, LEFT, False, False, False, False),
        (None, LEFT, True, False, False, False),
    ],
)
def test_gesture(gesture, button, ctrl, alt, shift, expected):
    assert matches(gesture, button, ctrl=ctrl, alt=alt, shift=shift) is expected


def test_valid_gesture():
    assert valid_gesture("alt") == ALT and valid_gesture("doble") == CTRL and valid_gesture(None) == CTRL


def test_target_folder(tree, tmp_path):
    other = tmp_path / "otra"
    (other / "Fotos").mkdir(parents=True)
    assert target_folder("Fotos", [tree, other]) == tree / "Fotos"  # the first that has it
    assert target_folder("Fotos", [tmp_path / "no-existe", other]) == other / "Fotos"
    assert target_folder("notas.txt", [tree]) is None  # a file, not a folder
    for bad in ("", "  ", "..", ".", "Fotos/2026", "..\\raiz", "C:"):
        assert target_folder(bad, [tree]) is None


def test_popup_rect_stays_on_screen():
    screen = (0, 0, 1920, 1032)
    assert popup_rect((100, 100), (460, 400), screen) == (114, 114, 460, 400)
    assert popup_rect((1800, 1000), (460, 400), screen) == (1326, 586, 460, 400)  # flipped up and left
    assert popup_rect((1900, 10), (460, 400), (1920, 0, 1280, 1024)) == (1920, 24, 460, 400)  # second screen
    assert popup_rect((10, 10), (5000, 5000), screen) == (0, 0, 1920, 1032)


# ---------------------------------------------------------------- folder view
def _click(view, name, button=Qt.LeftButton, modifiers=Qt.NoModifier):
    item = next(view.items.item(i) for i in range(view.items.count()) if Path(view.items.item(i).data(PATH_ROLE)).name == name)
    point = view.items.visualItemRect(item).center()
    QTest.mouseClick(view.items.viewport(), button, modifiers, point)
    return item


def test_gesture_in_a_folder_view_asks_for_a_preview(app, theme, tree, requests, monkeypatch):
    view = FolderView(tree)
    view.set_theme(theme)
    view.resize(500, 400)
    view.show()
    _click(view, "Fotos", modifiers=Qt.ControlModifier)
    assert requests == []  # the gesture is off
    monkeypatch.setattr(FolderView, "peek_gesture", CTRL)
    view.items.clearSelection()
    item = _click(view, "Fotos", modifiers=Qt.ControlModifier)
    assert [Path(p) for p, _ in requests] == [tree / "Fotos"] and not item.isSelected()
    _click(view, "notas.txt", modifiers=Qt.ControlModifier)  # files: the usual Ctrl + click
    _click(view, "Fotos")  # a plain click selects as always
    assert len(requests) == 1 and view.items.currentItem() is not None
    monkeypatch.setattr(FolderView, "peek_gesture", MIDDLE)
    _click(view, "Fotos", Qt.MiddleButton)
    assert len(requests) == 2
    menu = view.context_menu(item)
    assert "Vista previa" in [a.text() for a in menu.actions()]
    view.close()


def test_preview_window(app, theme, tree):
    popup = PeekPopup(theme)
    closed = []
    popup.closed.connect(closed.append)
    popup.show_folder(tree / "Fotos", QPoint(1800, 1000))
    assert popup.isVisible() and popup.title.text() == "FOTOS" and popup.view.root == tree / "Fotos"
    area = app.primaryScreen().availableGeometry()
    assert popup.geometry() == QRect(*popup_rect((1800, 1000), (460, 400), (area.x(), area.y(), area.width(), area.height())))
    names = sorted(popup.view.items.item(i).text() for i in range(popup.view.items.count()))
    assert names == ["2026", "playa.jpg"]
    popup.view.load(tree / "Fotos" / "2026")
    assert popup.title.text() == "2026"
    assert popup.theme.panel_alpha >= 0.97 and popup.backdrop is None  # nearly solid: it sits over other things
    # dragged from its header, freely
    start = popup.pos()
    grab = popup.title.mapTo(popup, popup.title.rect().center())
    QTest.mousePress(popup, Qt.LeftButton, Qt.NoModifier, grab)
    QTest.mouseMove(popup, grab + QPoint(40, 25))
    QTest.mouseRelease(popup, Qt.LeftButton, Qt.NoModifier, grab + QPoint(40, 25))
    assert popup.pos() == start + QPoint(40, 25)
    popup.pin.clicked.emit()
    assert popup.pinned
    popup.close_button.click()
    assert closed == [popup]


def test_shortcuts_show_their_name_and_never_the_blank_page(app, theme, tmp_path):
    folder = tmp_path / "escritorio"
    folder.mkdir()
    (folder / "Discord.lnk").write_bytes(b"")
    (folder / "FINAL FANTASY VII REMAKE INTERGRADE.url").write_text("[InternetShortcut]\nURL=steam://rungameid/1462040\n", encoding="utf-8")
    (folder / "Steam - Acceso directo.lnk").write_bytes(b"")
    (folder / "notas.txt").write_text("x")
    view = FolderView(folder)
    view.set_theme(theme)
    names = sorted(view.items.item(i).text() for i in range(view.items.count()))
    assert names == ["Discord", "FINAL FANTASY VII REMAKE INTERGRADE", "Steam", "notas.txt"]
    url = next(view.items.item(i) for i in range(view.items.count()) if view.items.item(i).text().startswith("FINAL"))
    assert url.toolTip().startswith("FINAL FANTASY VII REMAKE INTERGRADE.url")  # the real name stays in the tooltip
    assert not url.icon().isNull()


# ------------------------------------------------------- outside of Lienzo
class FakeWatcher:
    def __init__(self, gesture, on_gesture, on_press=None):
        self.gesture, self.on_gesture, self.on_press = gesture, on_gesture, on_press
        self.started = self.stopped = False

    def start(self):
        self.started = True
        return True

    def stop(self):
        self.stopped = True


class FakeFinder:
    def __init__(self, answer):
        self.answer, self.asked = answer, []

    def folder_at(self, x, y, hwnd, cls):
        self.asked.append((x, y, hwnd, cls))
        return self.answer


def test_service_hands_the_hook_over_to_qt(app, tree):
    made = []
    finder = FakeFinder(tree / "Fotos")
    service = PeekService(lambda: CTRL, lambda: [], watcher_factory=lambda *a: made.append(FakeWatcher(*a)) or made[-1], finder=finder, delay=0)
    got, presses = [], []
    service.requested.connect(lambda path, where: got.append((path, where)))
    service.pressed.connect(presses.append)
    assert service.start() and made[0].started
    made[0].on_gesture(300, 200, 42, "CabinetWClass")  # as the hook thread would
    made[0].on_press(10, 20)
    assert wait_for(lambda: got and presses)
    assert finder.asked == [(300, 200, 42, "CabinetWClass")]
    assert got == [(str(tree / "Fotos"), QPoint(300, 200))] and presses == [QPoint(10, 20)]
    finder.answer = None
    made[0].on_gesture(1, 1, 42, "CabinetWClass")
    QTest.qWait(20)
    assert len(got) == 1  # nothing under the cursor: nothing shown
    service.stop()
    assert made[0].stopped
    assert to_logical(50, 60) == QPoint(50, 60)


class FakeUser32:
    def __init__(self, keys, cls="CabinetWClass", pid=1234):
        self.keys, self.cls, self.pid = keys, cls, pid

    def GetAsyncKeyState(self, key):  # noqa: N802
        return -32768 if key in self.keys else 0

    def WindowFromPoint(self, point):  # noqa: N802
        return 7

    def GetAncestor(self, hwnd, flag):  # noqa: N802
        return 70

    def GetClassNameW(self, hwnd, buffer, size):  # noqa: N802
        buffer.value = self.cls

    def GetWindowThreadProcessId(self, hwnd, pid):  # noqa: N802
        pid._obj.value = self.pid


def test_hook_only_reports_the_gesture_over_explorer_or_the_desktop():
    seen = []
    watcher = peek_win32.MouseWatcher(lambda: CTRL, lambda *a: seen.append(a))
    info = peek_win32.MSLLHOOKSTRUCT()
    info.pt.x, info.pt.y = 400, 300
    down = peek_win32.WM_LBUTTONDOWN
    assert watcher._check(FakeUser32({peek_win32.VK_CONTROL}), down, info)
    assert seen == [(400, 300, 70, "CabinetWClass")]
    assert not watcher._check(FakeUser32(set()), down, info)  # no Ctrl
    assert not watcher._check(FakeUser32({peek_win32.VK_CONTROL}, cls="Chrome_WidgetWin_1"), down, info)  # a browser
    assert not watcher._check(FakeUser32({peek_win32.VK_CONTROL}, pid=watcher._own_pid), down, info)  # Lienzo itself
    assert watcher._check(FakeUser32({peek_win32.VK_CONTROL}, cls="Progman"), down, info)  # the desktop
    assert len(seen) == 2


def test_finder_combines_the_item_and_the_window(tree, monkeypatch):
    finder = peek_win32.FolderFinder(lambda: [tree])
    monkeypatch.setattr(finder, "item_name", lambda x, y: "Fotos")
    assert finder.folder_at(1, 1, 0, "Progman") == tree / "Fotos"
    monkeypatch.setattr(finder, "explorer_folders", lambda hwnd: [(tree / "otra", "", None), (tree, "Fotos", None)])
    assert finder.folder_at(1, 1, 5, "CabinetWClass") == tree / "Fotos"  # found in the second tab
    # a name Windows translates ("Fotos" shown for a folder called "Pictures"): the focused item says where
    pictures = tree / "Pictures"
    pictures.mkdir()
    monkeypatch.setattr(finder, "explorer_folders", lambda hwnd: [(tree / "x", "Fotos", str(pictures))])
    assert finder.folder_at(1, 1, 5, "CabinetWClass") == pictures
    monkeypatch.setattr(finder, "item_name", lambda x, y: None)  # clicked between icons
    assert finder.folder_at(1, 1, 5, "CabinetWClass") is None

    def broken(x, y):
        raise OSError("UIA")

    monkeypatch.setattr(finder, "item_name", broken)
    assert finder.folder_at(1, 1, 5, "CabinetWClass") is None


@pytest.mark.skipif(sys.platform == "win32", reason="en Windows sí hay vigilante")
def test_no_watcher_away_from_windows():
    assert peek_win32.make_mouse_watcher(lambda: CTRL, print) is None


# ------------------------------------------------------------------------ app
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
        peek_requests().requested.disconnect(lienzo.show_peek)
        lienzo._retry_timer.stop()
        lienzo._save_timer.stop()
        for window in [lienzo.panel, *lienzo.peek_popups]:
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


def test_app_turns_the_preview_on_and_off(make, tree):
    lienzo = make()
    assert FolderView.peek_gesture == CTRL and lienzo.peek_service is None  # no hook away from Windows
    peek_requests().requested.emit(str(tree / "Fotos"), QPoint(200, 200))
    assert len(lienzo.peek_popups) == 1 and lienzo.peek_popups[0].isVisible() and lienzo.peek_popups[0].folder == tree / "Fotos"
    lienzo.set_peek_gesture("alt")
    assert FolderView.peek_gesture == ALT and lienzo.config.peek_gesture == ALT
    lienzo.set_peek(False)
    assert FolderView.peek_gesture is None and lienzo.peek_popups == []
    lienzo.show_peek(str(tree), QPoint(1, 1))
    assert lienzo.peek_popups == []  # off: nothing opens


def test_a_folder_inside_a_preview_opens_another_one(make, tree):
    lienzo = make()
    lienzo.show_peek(str(tree), QPoint(100, 100))
    first = lienzo.peek_popups[0]
    inside = first.geometry().center()
    lienzo.show_peek(str(tree / "Fotos"), inside)  # the gesture on "Fotos" inside the first preview
    assert [p.folder for p in lienzo.peek_popups] == [tree, tree / "Fotos"] and first.isVisible()
    second = lienzo.peek_popups[1]
    lienzo.show_peek(str(tree / "Fotos" / "2026"), second.geometry().center())
    assert len(lienzo.peek_popups) == 3
    lienzo.show_peek(str(tree / "Fotos"), first.geometry().topLeft() + QPoint(5, 5))  # from the first again
    assert [p.folder for p in lienzo.peek_popups] == [tree, tree / "Fotos"]  # its old children went
    lienzo.peek_popups[0].toggle_pinned()
    lienzo._peek_pressed(QPoint(5000, 5000))  # a click elsewhere: the loose ones close
    assert lienzo.peek_popups == [first] and first.isVisible()
    lienzo.show_peek(str(tree / "Fotos"), QPoint(5000, 5000))  # a new one from outside: the pinned one stays
    assert len(lienzo.peek_popups) == 2 and lienzo.peek_popups[0] is first
    lienzo._peek_focus_check()
    assert lienzo.peek_popups[0] is first


def test_app_uses_the_watcher_on_windows(make, tree, monkeypatch):
    made = []
    monkeypatch.setattr(app_module, "make_mouse_watcher", lambda *a: made.append(FakeWatcher(*a)) or made[-1])
    monkeypatch.setattr(peek_module.FolderFinder, "folder_at", lambda self, *a: tree / "Fotos")
    lienzo = make()
    assert made and made[0].started and lienzo.peek_service is not None
    made[0].on_gesture(500, 500, 9, "CabinetWClass")
    assert wait_for(lambda: len(lienzo.peek_popups) == 1)
    assert lienzo.peek_popups[0].isVisible()
    made[0].on_press(1, 1)  # a click somewhere else closes it
    assert wait_for(lambda: lienzo.peek_popups == [])
    lienzo.shutdown()
    assert made[0].stopped and lienzo.peek_service is None


def test_preview_settings_are_saved_and_in_the_panel(make, tmp_path):
    path = tmp_path / "c.json"
    save_config(Config(peek=False, peek_gesture="medio"), path)
    loaded = load_config(path)
    assert loaded.peek is False and loaded.peek_gesture == MIDDLE
    path.write_text('{"peek_gesture": "triple"}', encoding="utf-8")
    assert load_config(path).peek_gesture == CTRL and load_config(path).peek is True
    lienzo = make()
    lienzo.open_panel("sistema")
    panel = lienzo.panel
    assert panel.peek_switch.isChecked() and panel.gesture_box.currentData() == CTRL
    panel.gesture_box.setCurrentIndex(panel.gesture_box.findData(MIDDLE))
    assert lienzo.config.peek_gesture == MIDDLE
    panel.peek_switch.click()
    assert lienzo.config.peek is False and not panel.gesture_box.isEnabled()
