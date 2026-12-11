import sys
from datetime import datetime

import pytest
from PySide6.QtCore import QEvent, QPoint, QRect, Qt
from PySide6.QtGui import QColor, QImage
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication
from fakes import FakeDesktop
from test_core import build_lnk

from lienzo import __main__ as entry_point
from lienzo.app import Lienzo
from lienzo.core import guardian
from lienzo.core.config import Config, WidgetConfig, load_config, save_config
from lienzo.core.desktop import VK_LWIN, NoDesktop, WindowInfo
from lienzo.core.layouts import CLOCK, DOCK, SIZES, default_layout
from lienzo.core.shortcuts import desktop_items
from lienzo.core.weather import Weather
from lienzo.core.taskbar import (
    ACTIVATE,
    LAUNCH,
    MINIMIZE,
    Entry,
    build_entries,
    click_action,
    describe_pinned,
    exe_key,
    program_name,
)
from lienzo.ui import desktop_popup as popup_module
from lienzo.ui.desktop_layer import PEEK_LINGER_MS, DesktopLayer
from lienzo.ui.desktop_popup import DesktopPopup
from lienzo.ui.widgets import dock as dock_module
from lienzo.ui.widgets.dock import MIN_STRIP, DockWidget, Metrics

AREA = (0, 0, 1920, 1032)
STRIP = QRect(0, 1032, 1920, 48)
BRAVE = r"C:\Program Files\BraveSoftware\brave.exe"
DISCORD = r"C:\Users\x\AppData\Local\Discord\app-1.0.9\Discord.exe"
CODE = r"C:\Apps\VS Code\Code.exe"


def win(hwnd, exe, title="ventana", minimized=False):
    return WindowInfo(hwnd, title, exe, minimized)


@pytest.fixture
def shortcuts(tmp_path):
    """A desktop with a direct shortcut, a launcher-style one, a Steam game and a folder."""
    brave = tmp_path / "Brave.lnk"
    brave.write_bytes(build_lnk(BRAVE))
    discord = tmp_path / "Discord.lnk"
    discord.write_bytes(build_lnk(r"C:\Users\x\AppData\Local\Discord\Update.exe", "--processStart Discord.exe"))
    game = tmp_path / "Hades.url"
    game.write_text("[InternetShortcut]\nURL=steam://rungameid/1145360\n")
    folder = tmp_path / "Alpine"
    folder.mkdir()
    return {"brave": str(brave), "discord": str(discord), "game": str(game), "folder": str(folder)}


# ------------------------------------------------------------- pure logic
def test_same_program_two_spellings():
    assert exe_key("C:/Apps/VS Code/code.EXE") == exe_key(CODE)
    assert exe_key("") == ""


def test_pinned_shortcut_knows_its_program(shortcuts):
    brave = describe_pinned(shortcuts["brave"])
    assert brave.name == "Brave" and brave.target == exe_key(BRAVE)
    assert brave.matches(win(1, BRAVE.upper()))
    assert not brave.matches(win(2, CODE)) and not brave.matches(win(3, ""))


def test_launcher_shortcuts_match_the_real_program(shortcuts):
    discord = describe_pinned(shortcuts["discord"])
    assert discord.matches(win(1, DISCORD))  # named in the arguments (and like the shortcut)
    game = describe_pinned(shortcuts["game"])
    assert game.target == ""
    assert game.matches(win(2, r"D:\SteamLibrary\steamapps\common\Hades\Hades.exe"))  # called like the shortcut
    assert not game.matches(win(3, r"C:\Steam\steam.exe"))
    folder = describe_pinned(shortcuts["folder"])
    assert not folder.matches(win(4, r"C:\Windows\explorer.exe"))


def test_entries_pinned_first_then_open_programs(shortcuts):
    pinned = [describe_pinned(shortcuts["brave"]), describe_pinned(shortcuts["discord"])]
    windows = [win(30, CODE, "main.py"), win(10, BRAVE, "GitHub"), win(11, BRAVE, "YouTube"), win(40, "", "Sin dueño")]
    order: list[str] = []
    entries = build_entries(pinned, windows, order)
    assert [(e.name, e.pinned, [w.hwnd for w in e.windows]) for e in entries] == [
        ("Brave", True, [10, 11]),
        ("Discord", True, []),
        ("Visual Studio Code", False, [30]),
        ("Sin dueño", False, [40]),
    ]
    assert entries[0].path == shortcuts["brave"] and entries[2].path == CODE
    assert entries[0].tooltip() == "Brave · 2 ventanas" and entries[2].tooltip() == "main.py" and entries[1].tooltip() == "Discord"
    assert entries[0].running and not entries[1].running


def test_open_programs_keep_their_place_when_focus_changes():
    order: list[str] = []
    first = build_entries([], [win(1, CODE), win(2, BRAVE)], order)
    again = build_entries([], [win(2, BRAVE), win(1, CODE), win(3, DISCORD)], order)  # Brave came to the front
    assert [e.name for e in first] == ["Visual Studio Code", "Brave"]
    assert [e.name for e in again] == ["Visual Studio Code", "Brave", "Discord"]
    closed = build_entries([], [win(3, DISCORD)], order)
    assert [e.key for e in closed] == ["exe:" + exe_key(DISCORD)] and order == [exe_key(DISCORD)]


def test_a_window_is_never_counted_twice(shortcuts):
    same = [describe_pinned(shortcuts["brave"]), describe_pinned(shortcuts["brave"])]
    entries = build_entries(same, [win(1, BRAVE)], [])
    assert [len(e.windows) for e in entries] == [1, 0]


def test_what_a_click_does():
    closed = Entry("k", "app.lnk", "App", True)
    one = Entry("k", "app.lnk", "App", True, (win(5, CODE),))
    two = Entry("k", "app.lnk", "App", True, (win(9, CODE), win(5, CODE)))  # 9 was used last
    assert click_action(closed, 0) == (LAUNCH, 0)
    assert click_action(one, 77) == (ACTIVATE, 5)  # another program is in front
    assert click_action(one, 5) == (MINIMIZE, 5)  # it is the one in front
    assert click_action(two, 77) == (ACTIVATE, 9)
    assert click_action(two, 5) == (ACTIVATE, 9) and click_action(two, 9) == (ACTIVATE, 5)  # cycles


def test_program_names():
    assert program_name(r"C:\Windows\explorer.exe") == "Explorador de archivos"
    assert program_name(r"C:\x\brave.exe") == "Brave"
    assert program_name("") == "Programa"


def test_desktop_items_folders_first_without_hidden_or_duplicates(tmp_path):
    mine, public = tmp_path / "mio", tmp_path / "publico"
    mine.mkdir()
    public.mkdir()
    (mine / "Alpine").mkdir()
    (mine / "zeta").mkdir()
    for name in ("Brave.lnk", "apuntes.txt", "desktop.ini", ".oculto"):
        (mine / name).write_text("x")
    (public / "Brave.lnk").write_text("x")
    (public / "Steam.lnk").write_text("x")
    items = desktop_items([mine, public, tmp_path / "no-existe"])
    assert [p.replace(str(tmp_path), "").replace("\\", "/") for p in items] == [
        "/mio/Alpine", "/mio/zeta", "/mio/apuntes.txt", "/mio/Brave.lnk", "/publico/Steam.lnk",
    ]  # fmt: skip


# ------------------------------------------------------------------ guardian
def test_guardian_restores_taskbar_and_icons():
    desktop = FakeDesktop()
    desktop.visible[desktop.TASKBAR] = desktop.visible[desktop.VIEW] = False
    guardian.restore(desktop)
    assert desktop.visible[desktop.TASKBAR] and desktop.visible[desktop.VIEW]


def test_guardian_also_undoes_the_invisible_taskbar():
    desktop = FakeDesktop()
    desktop.visible[desktop.TASKBAR] = False
    desktop.set_ghost(desktop.TASKBAR, True)
    guardian.restore(desktop)
    assert desktop.on_screen(desktop.TASKBAR)


def test_guardian_respects_icons_hidden_in_windows():
    desktop = FakeDesktop()
    desktop.visible[desktop.VIEW] = False
    desktop.windows_setting_shows_icons = False
    guardian.restore(desktop)
    assert not desktop.visible[desktop.VIEW]


def test_guardian_command_and_arguments():
    command = guardian.command(4321)
    assert command[-2:] == ["--guardian", "4321"] and "lienzo" in command
    assert guardian.main([]) == 2 and guardian.main(["no-es-un-pid"]) == 2
    if sys.platform != "win32":
        assert guardian.main(["4321"]) == 0  # nothing to wait for, nothing to restore


def test_emergency_restore_from_the_command_line(monkeypatch):
    desktop = FakeDesktop()
    desktop.visible[desktop.TASKBAR] = False
    monkeypatch.setattr("lienzo.core.desktop.make_desktop", lambda: desktop)
    monkeypatch.setattr(sys, "argv", ["lienzo", "--restaurar"])
    assert entry_point.run() == 0
    assert desktop.visible[desktop.TASKBAR]


# ------------------------------------------------------------ taskbar (layer)
@pytest.fixture
def desktop():
    return FakeDesktop()


@pytest.fixture
def layer(app, desktop):
    layer = DesktopLayer(desktop)
    layer.start()
    layer._timer.stop()
    yield layer
    layer.stop()


def test_taskbar_is_hidden_kept_hidden_and_given_back(layer, desktop):
    assert not layer.taskbar_hidden
    layer.set_replace_taskbar(True)
    assert not desktop.visible[desktop.TASKBAR] and layer.taskbar_hidden
    desktop.visible[desktop.TASKBAR] = True  # Explorer brings it back (it does, e.g. when Start opens)
    layer.check()
    assert not desktop.visible[desktop.TASKBAR]
    layer.set_replace_taskbar(False)
    assert desktop.visible[desktop.TASKBAR] and not layer.taskbar_hidden
    layer.check()
    assert desktop.visible[desktop.TASKBAR]


def test_taskbar_never_flashes_when_explorer_shows_it_again(layer, desktop):
    layer.set_replace_taskbar(True)
    assert desktop.is_ghost(desktop.TASKBAR) and not desktop.on_screen(desktop.TASKBAR)
    desktop.visible[desktop.TASKBAR] = True  # a program starts and Explorer shows its taskbar
    assert not desktop.on_screen(desktop.TASKBAR)  # ...but it is invisible, even before we notice
    layer.check()
    assert not desktop.visible[desktop.TASKBAR]
    desktop.ghosts.clear()  # Explorer rebuilt the taskbar and our change was lost
    layer.check()
    assert desktop.is_ghost(desktop.TASKBAR)
    layer.set_replace_taskbar(False)
    assert desktop.on_screen(desktop.TASKBAR)  # back for real: shown and solid


def test_peek_shows_a_solid_taskbar(layer, desktop):
    layer.set_replace_taskbar(True)
    layer.peek_taskbar()
    assert desktop.on_screen(desktop.TASKBAR)
    layer.end_peek()
    assert not desktop.on_screen(desktop.TASKBAR) and desktop.is_ghost(desktop.TASKBAR)


def test_peek_brings_the_windows_taskbar_back_while_the_cursor_is_on_it(layer, desktop):
    events = []
    layer.peek_changed.connect(events.append)
    layer.peek_taskbar()
    assert events == [] and desktop.visible[desktop.TASKBAR]  # not replacing: nothing to peek at
    layer.set_replace_taskbar(True)
    layer.peek_taskbar()
    layer.peek_taskbar()
    assert events == [True] and desktop.visible[desktop.TASKBAR] and not layer.taskbar_hidden
    ticks = PEEK_LINGER_MS // layer._timer.interval()
    desktop.cursor = (900, 1050)  # on the taskbar
    for _ in range(ticks * 2):
        layer.check()
    assert layer.peeking and desktop.visible[desktop.TASKBAR]
    desktop.cursor = (900, 500)  # away
    for _ in range(ticks - 1):
        layer.check()
    assert layer.peeking  # it lingers a little...
    desktop.cursor = (10, 1040)  # ...and coming back resets the wait
    layer.check()
    desktop.cursor = (900, 500)
    for _ in range(ticks):
        layer.check()
    assert not layer.peeking and events == [True, False]
    assert not desktop.visible[desktop.TASKBAR] and layer.taskbar_hidden


def test_turning_replacement_off_during_a_peek_ends_it(layer, desktop):
    events = []
    layer.set_replace_taskbar(True)
    layer.peek_taskbar()
    layer.peek_changed.connect(events.append)
    layer.set_replace_taskbar(False)
    assert events == [False] and not layer.peeking and desktop.visible[desktop.TASKBAR]


def test_leftovers_of_a_lienzo_that_died_are_adopted_and_given_back(app, desktop):
    desktop.visible[desktop.TASKBAR] = desktop.visible[desktop.VIEW] = False  # hidden, and nobody running
    layer = DesktopLayer(desktop)
    layer.start()
    layer.set_replace_taskbar(True)
    layer.set_hide_icons(True)
    assert layer.taskbar_hidden and layer.icons_hidden
    layer.stop()
    assert desktop.visible[desktop.TASKBAR] and desktop.visible[desktop.VIEW]


def test_stopping_gives_the_taskbar_back(app, desktop):
    layer = DesktopLayer(desktop)
    layer.start()
    layer.set_replace_taskbar(True)
    layer.stop()
    assert desktop.visible[desktop.TASKBAR]


# ------------------------------------------------------------------- the bar
@pytest.fixture
def make_dock(app, theme, shortcuts):
    made = []

    def _make(items=("brave", "discord"), x=800, y=940):
        paths = [shortcuts[name] for name in items]
        dock = DockWidget(WidgetConfig(DOCK, DOCK, x, y, options={"items": paths}), theme, None, AREA)
        made.append(dock)
        return dock

    yield _make
    for dock in made:
        dock._poll.stop()
        dock.close()


def names(dock):
    return [button.name for button in dock.buttons]


def test_floating_dock_has_no_taskbar_parts(make_dock):
    dock = make_dock()
    assert not dock.replacing_taskbar and dock.height() == SIZES[DOCK][1]
    assert not dock.desktop_button.isHidden()
    for part in (dock.start_button, dock.search_button, dock.task_view_button, dock.tray_button, dock.status_button,
                 dock.clock_button, dock.show_desktop_button, dock.right_separator, dock.weather_button):
        assert part.isHidden()
    assert names(dock) == ["Brave", "Discord"]
    assert dock._row.sizeHint().width() <= dock.width()
    assert dock.windowFlags() & Qt.WindowDoesNotAcceptFocus  # a click must not steal the focus


def test_bar_shows_open_programs_and_marks_the_one_in_use(make_dock, desktop):
    dock = make_dock()
    desktop.windows = [win(30, CODE, "main.py"), win(10, BRAVE, "GitHub")]
    desktop.foreground = 30
    dock.set_desktop(desktop)
    assert dock._poll.isActive()
    assert names(dock) == ["Brave", "Discord", "Visual Studio Code"]
    brave, discord, code = dock.buttons
    assert brave.entry.running and not discord.entry.running
    assert code.active and not brave.active
    assert code.toolTip() == "main.py"

    desktop.foreground = 10  # the user switches to Brave
    dock.refresh_windows()
    assert dock.buttons == [brave, discord, code]  # same buttons: nothing flickers
    assert brave.active and not code.active

    desktop.windows = [win(10, BRAVE, "GitHub")]  # VS Code is closed
    dock.refresh_windows()
    assert names(dock) == ["Brave", "Discord"]
    assert dock._row.sizeHint().width() <= dock.width()


def test_bar_width_follows_the_open_programs(make_dock, desktop):
    dock = make_dock()
    dock.set_desktop(desktop)
    before, centre = dock.width(), dock.x() + dock.width() / 2
    desktop.windows = [win(30, CODE)]
    dock.refresh_windows()
    assert dock.width() == before + dock.metrics.cell_w
    assert abs(dock.x() + dock.width() / 2 - centre) <= 1


def test_clicks_launch_switch_and_minimise(make_dock, desktop, monkeypatch):
    opened = []
    monkeypatch.setattr(dock_module, "launch", opened.append)
    dock = make_dock()
    dock.show()
    desktop.windows = [win(10, BRAVE, "GitHub")]
    desktop.foreground = 99
    dock.set_desktop(desktop)
    brave, discord = dock.buttons

    QTest.mouseClick(discord, Qt.LeftButton)  # not open: launch it
    assert opened == [discord.entry.path] and desktop.done == []
    QTest.mouseClick(brave, Qt.LeftButton)  # open but behind: bring it
    assert desktop.done == [("activate", 10)]
    dock.refresh_windows()
    QTest.mouseClick(brave, Qt.LeftButton)  # already in front: minimise
    assert desktop.done == [("activate", 10), ("minimize", 10)]
    QTest.mouseClick(brave, Qt.MiddleButton)  # middle click: another window
    assert opened == [discord.entry.path, brave.entry.path]


def test_taskbar_buttons_send_the_windows_shortcuts(make_dock, desktop):
    dock = make_dock()
    dock.show()
    dock.set_desktop(desktop)
    dock.set_strip(STRIP)
    dock.set_weather(Weather(8.4, 0, False, "Madrid"))
    for button in (dock.start_button, dock.search_button, dock.task_view_button, dock.status_button,
                   dock.clock_button, dock.show_desktop_button, dock.weather_button):
        QTest.mouseClick(button, Qt.LeftButton)
    assert desktop.keys == [
        (VK_LWIN,),  # Start
        (VK_LWIN, 0x53),  # Win+S: search
        (VK_LWIN, 0x09),  # Win+Tab: task view
        (VK_LWIN, 0x41),  # Win+A: quick settings (network, sound, battery)
        (VK_LWIN, 0x4E),  # Win+N: notifications and calendar
        (VK_LWIN, 0x44),  # Win+D: minimise everything, show the desktop
        (VK_LWIN, 0x57),  # Win+W: the widgets board, as the weather of Windows does
    ]
    QTest.mousePress(dock.start_button, Qt.LeftButton)  # press, slide away, release: nothing
    QTest.mouseRelease(dock.start_button, Qt.LeftButton, Qt.NoModifier, QPoint(-30, -30))
    assert len(desktop.keys) == 7


def test_as_taskbar_the_bar_sits_in_the_strip(make_dock):
    dock = make_dock()
    dock.show()
    floating = (dock.cfg.x, dock.cfg.y)
    floating_centre = dock.x() + dock.width() // 2
    dock.set_strip(STRIP)
    assert dock.replacing_taskbar
    assert STRIP.contains(dock.geometry())
    assert abs(dock.geometry().center().x() - STRIP.center().x()) <= 1
    assert dock.height() == 42 and dock.metrics.icon == 28
    for part in (dock.start_button, dock.search_button, dock.task_view_button, dock.status_button,
                 dock.clock_button, dock.show_desktop_button):
        assert not part.isHidden() and part.height() <= dock.height()
    assert dock.tray_button.isHidden() and dock.weather_button.isHidden()  # no tray host, no weather yet
    dock._row.activate()
    assert dock.show_desktop_button.x() > dock.clock_button.x() > dock.status_button.x()  # the right corner, in order
    assert dock._row.sizeHint().width() <= dock.width()
    assert (dock.cfg.x, dock.cfg.y) == floating  # the floating position is remembered, not overwritten

    dock.set_edit_mode(True)
    assert not dock.edit_mode  # a taskbar is not dragged around
    dock.add_item("C:/otra.lnk")
    assert STRIP.contains(dock.geometry()) and abs(dock.geometry().center().x() - STRIP.center().x()) <= 1

    dock.set_strip(None)
    assert not dock.replacing_taskbar and dock.height() == SIZES[DOCK][1]
    assert dock.y() == floating[1] and dock.start_button.isHidden()
    assert abs(dock.x() + dock.width() // 2 - floating_centre) <= 1  # wider now, same centre as before
    assert dock.cfg.x == dock.x()
    dock.set_edit_mode(True)
    assert dock.edit_mode


def test_bar_becomes_a_band_under_a_maximised_program(make_dock, desktop):
    dock = make_dock()
    dock.show()
    dock.set_desktop(desktop)
    dock.set_strip(STRIP)
    assert not dock.band and dock.geometry() != STRIP  # desktop in view: a floating pill
    pill_width = dock.width()

    desktop.windows = [WindowInfo(10, "GitHub", BRAVE, maximized=True)]
    dock.refresh_windows()
    assert dock.band and dock.geometry() == STRIP and dock.corner_radius() == 0
    QApplication.processEvents()
    first, last_app = dock.start_button, dock.buttons[-1]
    apps_centre = (first.x() + last_app.x() + last_app.width()) / 2
    assert abs(apps_centre - STRIP.width() / 2) <= 8  # Start and the apps stay in the middle
    corner = dock.show_desktop_button
    assert corner.x() + corner.width() == STRIP.width() - dock.metrics.padding  # the corner goes to the right edge
    assert dock.clock_button.x() > last_app.x() + last_app.width() + 200

    desktop.windows = [WindowInfo(10, "GitHub", BRAVE, minimized=True, maximized=True)]  # minimised: desktop in view again
    dock.refresh_windows()
    assert not dock.band and dock.width() == pill_width and dock.corner_radius() > 0
    assert abs(dock.geometry().center().x() - STRIP.center().x()) <= 1

    desktop.windows = [WindowInfo(10, "GitHub", BRAVE, maximized=True)]
    dock.refresh_windows()
    dock.add_item("C:/otra.lnk")  # changes while it is a band keep it a band
    assert dock.band and dock.geometry() == STRIP
    dock.set_strip(None)  # back to a floating dock: never a band
    assert not dock.band and dock.height() == SIZES[DOCK][1]
    dock.refresh_windows()
    assert not dock.band


def test_the_bar_reacts_at_once_when_a_window_is_minimised(make_dock, desktop):
    dock = make_dock()
    dock.set_desktop(desktop)
    dock.set_strip(STRIP)
    desktop.windows = [WindowInfo(10, "GitHub", BRAVE, maximized=True)]
    dock.refresh_windows()
    assert dock.band
    desktop.windows = [WindowInfo(10, "GitHub", BRAVE, minimized=True, maximized=True)]
    for _ in range(20):  # Windows reports many small changes while a window shrinks
        desktop.window_callback()
    assert dock._soon.isActive() and dock.band  # one look, very soon; not twenty
    QTest.qWait(80)
    assert not dock.band


def test_a_crowded_band_keeps_everything_together(make_dock, desktop):
    dock = make_dock()
    dock.set_desktop(desktop)
    dock.show()
    dock.set_strip(QRect(0, 1032, 700, 48))  # a narrow screen
    desktop.windows = [WindowInfo(i, "w", rf"C:\Apps\app{i}.exe", maximized=True) for i in range(1, 12)]
    dock.refresh_windows()
    QApplication.processEvents()
    assert dock.band and dock.width() == 700
    assert dock.show_desktop_button.x() - (dock.buttons[-1].x() + dock.buttons[-1].width()) < 200


def test_band_paints_from_edge_to_edge(make_dock, desktop):
    dock = make_dock()
    dock.set_desktop(desktop)
    dock.set_strip(STRIP)
    desktop.windows = [WindowInfo(10, "GitHub", BRAVE, maximized=True)]
    dock.refresh_windows()
    image = QImage(dock.size(), QImage.Format_ARGB32_Premultiplied)
    image.fill(Qt.transparent)
    dock.render(image, QPoint(0, 0))
    for x in (0, 5, dock.width() - 1):  # no rounded corners, no gaps at the sides
        assert image.pixelColor(x, 0).alpha() > 150 and image.pixelColor(x, dock.height() - 1).alpha() > 150


def test_a_strip_too_thin_is_not_used(make_dock):
    dock = make_dock()
    dock.set_strip(QRect(0, 1070, 1920, MIN_STRIP - 1))
    assert not dock.replacing_taskbar


def test_metrics_scale_with_the_strip():
    for height in (36, 40, 48, 60, 72, 96):
        metrics = Metrics.for_strip(height)
        assert metrics.height <= height and 32 <= metrics.height <= 56
        assert metrics.hover <= metrics.height and metrics.cell_h <= metrics.height
        assert metrics.icon < metrics.hover <= metrics.cell_w


def test_clock_button_shows_time_and_date(make_dock):
    dock = make_dock()
    clock = dock.clock_button
    clock._now = lambda: datetime(2026, 12, 11, 0, 53)
    clock.refresh()
    assert (clock._time, clock._date) == ("00:53", "11/12/2026")


def test_entry_menu_offers_what_makes_sense(make_dock, desktop):
    dock = make_dock()
    desktop.windows = [win(10, BRAVE, "GitHub"), win(11, BRAVE, "Un título larguísimo " * 5), win(30, CODE, "main.py")]
    dock.set_desktop(desktop)
    brave, discord, code = dock.buttons

    def labels(button):
        return [a.text() for a in dock.entry_menu(button.entry.key).actions() if not a.isSeparator()]

    assert labels(discord) == ["Abrir Discord", "Quitar del dock"]
    brave_labels = labels(brave)
    assert brave_labels[0] == "GitHub" and brave_labels[1].endswith("…") and len(brave_labels[1]) == 48
    assert brave_labels[2:] == ["Abrir otra ventana", "Quitar del dock", "Cerrar las 2 ventanas"]
    assert labels(code) == ["main.py", "Abrir otra ventana", "Anclar al dock", "Cerrar ventana"]
    assert dock.entry_menu("no-existe") is None

    menu = dock.entry_menu(code.entry.key)
    next(a for a in menu.actions() if a.text() == "Anclar al dock").trigger()
    assert CODE in dock.items and names(dock) == ["Brave", "Discord", "Code"]
    assert dock.buttons[2].entry.pinned and dock.buttons[2].entry.running
    menu = dock.entry_menu(brave.entry.key)
    next(a for a in menu.actions() if a.text().startswith("Cerrar")).trigger()
    assert [d for d in desktop.done if d[0] == "close"] == [("close", 10), ("close", 11)]


# -------------------------------------------------------------- desktop mini
@pytest.fixture
def desktop_folder(tmp_path, monkeypatch):
    folder = tmp_path / "Escritorio"
    folder.mkdir()
    (folder / "Alpine").mkdir()
    (folder / "Brave.lnk").write_text("x")
    (folder / "notas.txt").write_text("x")
    monkeypatch.setattr(popup_module, "special_folder", lambda name: folder if name == "desktop" else tmp_path / "nada")
    return folder


def test_desktop_popup_lists_and_opens(app, theme, desktop_folder, monkeypatch):
    opened, messages = [], []
    monkeypatch.setattr(popup_module, "launch", opened.append)
    popup = DesktopPopup(theme)
    popup.message.connect(messages.append)
    popup.open_over(QRect(900, 1035, 42, 42), AREA)
    assert [popup.items.item(i).text() for i in range(popup.items.count())] == ["Alpine", "Brave", "notas.txt"]
    assert popup.isVisible() and popup.empty.isHidden()
    assert popup.y() + popup.height() <= 1035  # above the bar
    assert abs(popup.geometry().center().x() - 921) <= 2
    popup.items.itemClicked.emit(popup.items.item(0))
    assert opened == [str(desktop_folder / "Alpine")] and not popup.isVisible()
    popup.open_folder()
    assert opened[-1] == str(desktop_folder)

    def broken(path):
        raise FileNotFoundError(2, "No existe")

    monkeypatch.setattr(popup_module, "launch", broken)
    popup.reload()
    popup.items.itemClicked.emit(popup.items.item(1))
    assert messages == ["No se ha podido abrir Brave: No existe"]


def test_desktop_popup_stays_on_screen_and_handles_an_empty_desktop(app, theme, tmp_path, monkeypatch):
    monkeypatch.setattr(popup_module, "special_folder", lambda name: tmp_path / "no-existe")
    popup = DesktopPopup(theme)
    popup.reload()
    assert popup.items.count() == 0 and not popup.empty.isHidden() and popup.items.isHidden()
    left = popup.place_over(QRect(5, 1035, 42, 42), AREA)
    right = popup.place_over(QRect(1900, 1035, 42, 42), AREA)
    assert left.x() == 0 and right.x() + popup.width() == 1920


def test_desktop_popup_closes_when_you_click_elsewhere_or_press_escape(app, theme, desktop_folder):
    popup = DesktopPopup(theme)
    popup.open_over(QRect(900, 1035, 42, 42), AREA)
    QApplication.sendEvent(popup, QEvent(QEvent.WindowDeactivate))  # another window became the active one
    assert not popup.isVisible()
    popup.open_over(QRect(900, 1035, 42, 42), AREA)
    QTest.keyClick(popup, Qt.Key_Escape)
    assert not popup.isVisible()


def test_bar_button_opens_and_closes_the_desktop_popup(make_dock, desktop_folder):
    dock = make_dock()
    dock.show()
    QTest.mouseClick(dock.desktop_button, Qt.LeftButton)
    popup = dock._popup
    assert popup is not None and popup.isVisible() and popup.items.count() == 3
    assert popup.y() + popup.height() <= dock.y()
    dock.toggle_desktop_popup()
    assert not popup.isVisible()


# ---------------------------------------------------------------- in the app
@pytest.fixture
def make(app, desktop, monkeypatch, tmp_path):
    monkeypatch.setattr(dock_module, "special_folder", lambda name: tmp_path / "vacio")
    created = []

    def _make(config=None, area=AREA):
        image = QImage(1920, 1080, QImage.Format_ARGB32_Premultiplied)
        image.fill(QColor(30, 30, 60))
        lienzo = Lienzo(
            app,
            config if config is not None else Config(),
            save=lambda cfg: None,
            area=area,
            screen_rect=QRect(0, 0, 1920, 1080),
            grab=lambda: image,
            window_rects=lambda: [],
            desktop=desktop,
            tray=False,
        )
        lienzo.layer._timer.stop()
        created.append(lienzo)
        return lienzo

    yield _make
    for lienzo in created:
        lienzo._retry_timer.stop()
        lienzo._save_timer.stop()
        lienzo.layer.stop()
        try:
            app.aboutToQuit.disconnect(lienzo.shutdown)
        except (RuntimeError, TypeError):
            pass
        for widget in list(lienzo.widgets.values()):
            if isinstance(widget, DockWidget):
                widget._poll.stop()
            widget.close()


def test_app_takes_the_place_of_the_windows_taskbar(make, desktop, hands_off_windows):
    lienzo = make()
    dock = lienzo.widgets[DOCK]
    assert not desktop.visible[desktop.TASKBAR]
    assert len(hands_off_windows) == 1  # the guardian was asked to watch this process
    assert dock.replacing_taskbar and STRIP.contains(dock.geometry()) and dock.isVisible()
    assert dock.desktop is desktop and dock._poll.isActive()
    assert lienzo._taskbar_action.isChecked()
    lienzo.shutdown()
    assert desktop.visible[desktop.TASKBAR]


def test_the_bar_no_longer_offers_the_windows_taskbar(make, desktop):
    lienzo = make()
    dock = lienzo.widgets[DOCK]
    assert not hasattr(dock, "peek_button") and not hasattr(dock, "peek_requested")
    assert not desktop.visible[desktop.TASKBAR]


def test_replacement_can_be_turned_off_from_the_tray(make, desktop):
    lienzo = make()
    dock = lienzo.widgets[DOCK]
    floating = next(w for w in default_layout(AREA) if w.kind == DOCK)
    lienzo._taskbar_action.trigger()
    assert desktop.visible[desktop.TASKBAR] and not lienzo.config.replace_taskbar
    assert not dock.replacing_taskbar and dock.y() == floating.y and dock.height() == SIZES[DOCK][1]
    lienzo._taskbar_action.trigger()
    assert not desktop.visible[desktop.TASKBAR] and dock.replacing_taskbar


def test_config_can_keep_the_windows_taskbar(make, desktop, hands_off_windows):
    lienzo = make(Config(replace_taskbar=False, hide_icons=False, widgets=default_layout(AREA)))
    assert desktop.visible[desktop.TASKBAR] and not lienzo.widgets[DOCK].replacing_taskbar
    assert hands_off_windows == []  # nothing hidden, nothing to guard
    assert not lienzo._taskbar_action.isChecked()


def test_no_strip_when_the_taskbar_is_not_at_the_bottom(make, desktop):
    lienzo = make(area=(48, 0, 1872, 1080))  # taskbar on the left (Windows 10)
    assert not desktop.visible[desktop.TASKBAR]
    assert lienzo.taskbar_strip() is None and not lienzo.widgets[DOCK].replacing_taskbar


def test_reset_layout_leaves_the_taskbar_bar_in_place(make):
    lienzo = make()
    lienzo.widgets[CLOCK].drop_at(200, 200)
    lienzo.reset_layout()
    assert STRIP.contains(lienzo.widgets[DOCK].geometry())


def test_hiding_and_showing_the_dock_widget_respects_the_mode(make, desktop):
    lienzo = make()
    lienzo.set_widget_visible(DOCK, False)
    lienzo.set_widget_visible(DOCK, True)
    dock = lienzo.widgets[DOCK]
    assert dock.replacing_taskbar and dock.isVisible() and dock.desktop is desktop


def test_new_settings_are_saved_and_default_to_on(tmp_path):
    path = tmp_path / "config.json"
    save_config(Config(replace_taskbar=False), path)
    assert load_config(path).replace_taskbar is False
    path.write_text('{"widgets": []}', encoding="utf-8")
    assert load_config(path).replace_taskbar is True


def test_no_desktop_means_no_taskbar_features(app, theme, shortcuts):
    dock = DockWidget(WidgetConfig(DOCK, DOCK, options={"items": []}), theme, None, AREA)
    dock.set_desktop(NoDesktop())
    assert not dock._poll.isActive() and dock.buttons == []
    dock.close()
