import ctypes
import sys
from ctypes import wintypes

import pytest
from PySide6.QtCore import QByteArray, QRect
from PySide6.QtGui import QColor, QImage
from PySide6.QtTest import QTest
from fakes import FakeDesktop

from lienzo.app import Lienzo
from lienzo.core.config import Config, WidgetConfig, load_config, save_config
from lienzo.core.desktop import (
    SWP_NOMOVE,
    SWP_NOSENDCHANGING,
    SWP_NOZORDER,
    WINDOWPOS,
    WM_WINDOWPOSCHANGING,
    ZPOS_FLAGS,
    NoDesktop,
    freeze_z_order,
    make_desktop,
)
from lienzo.core.layouts import CLOCK, NOTES, SYSTEM, default_layout
from lienzo.ui.desktop_layer import DesktopLayer
from lienzo.ui.panel import WidgetWindow
from lienzo.ui.widgets import dock as dock_module
from lienzo.ui.widgets.clock import ClockWidget
from lienzo.ui.widgets.system import SystemWidget

AREA = (0, 0, 1920, 1032)


@pytest.fixture(autouse=True)
def thawed():
    WidgetWindow.z_frozen = False
    yield
    WidgetWindow.z_frozen = False


@pytest.fixture
def desktop():
    return FakeDesktop()


@pytest.fixture
def layer(app, desktop):
    layer = DesktopLayer(desktop)
    layer.start()
    layer._timer.stop()  # the tests decide when to look
    yield layer
    layer.stop()


@pytest.fixture
def two_widgets(app, theme, layer):
    widgets = [ClockWidget(WidgetConfig(CLOCK, CLOCK, 10, 10), theme, None, AREA), SystemWidget(WidgetConfig(SYSTEM, SYSTEM, 10, 300), theme, None, AREA)]
    for widget in widgets:
        widget.show()
        layer.attach(widget)
    yield widgets
    for widget in widgets:
        widget.close()


def hwnd(widget) -> int:
    return int(widget.winId())


# ----------------------------------------------------------- Windows message
def message(kind: int, flags: int | None):
    pos = WINDOWPOS(flags=flags or 0)
    msg = wintypes.MSG(message=kind, lParam=ctypes.addressof(pos) if flags is not None else 0)
    return msg, pos


def test_freeze_cancels_only_the_restacking():
    msg, pos = message(WM_WINDOWPOSCHANGING, SWP_NOMOVE)
    assert freeze_z_order(ctypes.addressof(msg)) is True
    assert pos.flags == SWP_NOMOVE | SWP_NOZORDER  # moving and resizing still allowed


def test_freeze_leaves_other_messages_alone():
    for kind, flags in ((0x0200, 0), (WM_WINDOWPOSCHANGING, SWP_NOZORDER), (WM_WINDOWPOSCHANGING, None)):
        msg, pos = message(kind, flags)
        assert freeze_z_order(ctypes.addressof(msg)) is False
        assert pos.flags == (flags or 0)


def test_our_own_restacking_skips_the_window_and_only_touches_z_order():
    assert ZPOS_FLAGS & SWP_NOSENDCHANGING  # so Qt cannot answer "bottom" to our own moves
    assert ZPOS_FLAGS & SWP_NOMOVE and not ZPOS_FLAGS & SWP_NOZORDER


def test_widget_refuses_to_be_restacked_only_while_the_desktop_is_up(app, theme):
    widget = ClockWidget(WidgetConfig(CLOCK, CLOCK), theme, None, AREA)
    msg, pos = message(WM_WINDOWPOSCHANGING, 0)
    address = ctypes.addressof(msg)
    assert widget.nativeEvent(QByteArray(b"windows_generic_MSG"), address) == (False, 0)
    assert pos.flags == 0  # normal state: Qt decides (it keeps the widget at the bottom)
    WidgetWindow.z_frozen = True
    assert widget.nativeEvent(QByteArray(b"xcb_generic_event_t"), address) == (False, 0)
    assert pos.flags == 0  # not a Windows message: not ours to read
    assert widget.nativeEvent(QByteArray(b"windows_generic_MSG"), address) == (False, 0)
    assert pos.flags == SWP_NOZORDER
    assert widget.nativeEvent(b"windows_generic_MSG", 0) == (False, 0)  # a null pointer is not read


def test_without_windows_nothing_happens(app, theme):
    assert isinstance(make_desktop(), NoDesktop) or sys.platform == "win32"
    layer = DesktopLayer(NoDesktop())
    layer.start()
    assert not layer._timer.isActive()
    widget = ClockWidget(WidgetConfig(CLOCK, CLOCK), theme, None, AREA)
    layer.attach(widget)
    layer.set_hide_icons(True)
    layer.check()
    assert not layer.raised and not layer.hide_icons and not layer.icons_hidden
    layer.stop()


# --------------------------------------------------------------- show desktop
def test_normal_state_is_not_mistaken_for_show_desktop(layer, desktop, two_widgets):
    layer.check()
    assert not layer.raised
    assert desktop.topmost == [] and not WidgetWindow.z_frozen
    desktop.open_window()  # the user opens programs: still nothing
    layer.check()
    assert not layer.raised


def test_show_desktop_lifts_the_widgets_and_puts_them_back(layer, desktop, two_widgets):
    changes = []
    layer.raised_changed.connect(changes.append)
    desktop.open_window()
    desktop.raise_desktop()  # Win + D
    layer.check()
    assert layer.raised and changes == [True]
    assert all(desktop.is_topmost(hwnd(w)) for w in two_widgets)  # above the raised desktop
    assert WidgetWindow.z_frozen
    layer.check()
    assert changes == [True]  # no repeated notifications

    desktop.lower_desktop()  # Win + D again
    layer.check()
    assert not layer.raised and changes == [True, False]
    assert desktop.topmost == [] and not WidgetWindow.z_frozen
    for widget in two_widgets:  # back under every program, but still above the desktop
        assert desktop.is_behind(hwnd(widget), desktop.normal[0])
        assert desktop.is_behind(desktop.HOST, hwnd(widget))


def test_a_widget_pushed_down_while_the_desktop_is_up_comes_back(layer, desktop, two_widgets):
    desktop.raise_desktop()
    layer.check()
    victim = hwnd(two_widgets[0])
    desktop.send_to_bottom(victim)  # e.g. Qt reacting to a click
    assert not desktop.is_topmost(victim)
    layer.check()
    assert desktop.is_topmost(victim)


def test_widgets_added_or_removed_while_the_desktop_is_up(layer, desktop, two_widgets, theme):
    desktop.raise_desktop()
    layer.check()
    late = SystemWidget(WidgetConfig("otro", SYSTEM, 400, 400), theme, None, AREA)
    late.show()
    layer.attach(late)
    assert desktop.is_topmost(hwnd(late))
    layer.detach(two_widgets[0])
    desktop.lower_desktop()
    layer.check()
    assert desktop.is_topmost(hwnd(two_widgets[0]))  # no longer ours to manage
    assert not desktop.is_topmost(hwnd(late)) and not desktop.is_topmost(hwnd(two_widgets[1]))
    late.close()


def test_a_widget_destroyed_behind_our_back_is_forgotten(layer, desktop, two_widgets, theme):
    import shiboken6

    doomed = SystemWidget(WidgetConfig("otro", SYSTEM, 400, 400), theme, None, AREA)
    layer.attach(doomed)
    layer.attach(doomed)  # twice is the same as once
    assert layer.count == 3
    shiboken6.delete(doomed)
    desktop.raise_desktop()
    layer.check()  # must not raise
    assert layer.raised and layer.count == 2


def test_explorer_restarting_does_not_leave_widgets_on_top(layer, desktop, two_widgets):
    desktop.raise_desktop()
    layer.check()
    assert layer.raised
    desktop.host = 0  # explorer.exe died: there is no desktop window for a moment
    layer.check()
    assert not layer.raised and desktop.topmost == []
    desktop.host = desktop.HOST
    layer.check()
    assert layer.raised  # it came back still raised


def test_a_hidden_desktop_window_does_not_count(layer, desktop, two_widgets):
    desktop.raise_desktop()
    desktop.visible[desktop.HOST] = False
    layer.check()
    assert not layer.raised


def test_the_foreground_notice_triggers_a_quick_look(layer, desktop, two_widgets):
    assert desktop.callback is not None
    desktop.raise_desktop()
    desktop.callback()  # Windows: "another window came to the front"
    assert not layer.raised  # nothing synchronous inside the Windows callback
    QTest.qWait(140)
    assert layer.raised and all(desktop.is_topmost(hwnd(w)) for w in two_widgets)


def test_stop_leaves_everything_as_it_was(app, desktop, theme):
    layer = DesktopLayer(desktop)
    layer.start()
    sentinel = layer._sentinel
    assert sentinel and layer._timer.isActive()
    widget = ClockWidget(WidgetConfig(CLOCK, CLOCK), theme, None, AREA)
    widget.show()
    layer.attach(widget)
    layer.set_hide_icons(True)
    desktop.raise_desktop()
    layer.check()
    assert layer.raised and not desktop.visible[desktop.VIEW]
    layer.stop()
    assert desktop.topmost == [] and not WidgetWindow.z_frozen
    assert desktop.visible[desktop.VIEW]
    assert desktop.destroyed == [sentinel] and desktop.callback is None
    assert not layer._timer.isActive()
    layer.stop()  # twice is harmless
    assert desktop.destroyed == [sentinel]
    widget.close()


# -------------------------------------------------------------------- icons
def test_icons_are_hidden_and_given_back(layer, desktop):
    layer.set_hide_icons(True)
    assert not desktop.visible[desktop.VIEW] and layer.icons_hidden
    desktop.visible[desktop.VIEW] = True  # Explorer shows them again (it refreshes the desktop)
    layer.check()
    assert not desktop.visible[desktop.VIEW]
    layer.set_hide_icons(False)
    assert desktop.visible[desktop.VIEW] and not layer.icons_hidden
    layer.check()
    assert desktop.visible[desktop.VIEW]


def test_icons_the_user_already_hid_in_windows_stay_hidden(layer, desktop):
    desktop.visible[desktop.VIEW] = False  # "Show desktop icons" was already off
    desktop.windows_setting_shows_icons = False
    layer.set_hide_icons(True)
    assert not layer.icons_hidden  # we did nothing...
    layer.set_hide_icons(False)
    assert not desktop.visible[desktop.VIEW]  # ...so there is nothing to undo


def test_icons_are_not_forced_back_against_the_windows_setting(layer, desktop):
    layer.set_hide_icons(True)
    desktop.windows_setting_shows_icons = False  # the user turned them off in Windows meanwhile
    layer.set_hide_icons(False)
    assert not desktop.visible[desktop.VIEW]


def test_no_desktop_window_no_crash(layer, desktop):
    desktop.host = 0
    layer.set_hide_icons(True)
    layer.check()
    assert not layer.icons_hidden
    desktop.host = desktop.HOST  # explorer is back: the next look hides them
    layer.check()
    assert layer.icons_hidden and not desktop.visible[desktop.VIEW]


# ---------------------------------------------------------------- in the app
class Desk:
    def __init__(self, desktop):
        self.desktop = desktop
        self.windows = []
        self.grabs = []  # were the Windows icons visible at the moment of each screenshot?
        self.saved = []

    def grab(self):
        self.grabs.append(self.desktop.visible[self.desktop.VIEW])
        image = QImage(1920, 1080, QImage.Format_ARGB32_Premultiplied)
        image.fill(QColor(30, 30, 60))
        return image


@pytest.fixture
def make(app, desktop, monkeypatch, tmp_path):
    monkeypatch.setattr(dock_module, "special_folder", lambda name: tmp_path / "vacio")
    desk = Desk(desktop)
    created = []

    def _make(config=None):
        lienzo = Lienzo(
            app,
            config if config is not None else Config(),
            save=lambda cfg: desk.saved.append(cfg.to_dict()),
            area=AREA,
            screen_rect=QRect(0, 0, 1920, 1080),
            grab=desk.grab,
            window_rects=lambda: list(desk.windows),
            desktop=desktop,
            tray=False,
        )
        lienzo.layer._timer.stop()
        created.append(lienzo)
        return lienzo, desk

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
            widget.close()


def test_app_replaces_the_windows_desktop_while_it_runs(make, desktop):
    lienzo, desk = make()
    assert desk.grabs == [False]  # icons were hidden *before* the screenshot for the blur
    assert not desktop.visible[desktop.VIEW]
    assert lienzo._icons_action.isChecked()
    assert lienzo.layer.count == len(lienzo.widgets)
    lienzo.shutdown()
    assert desktop.visible[desktop.VIEW]  # closing Lienzo gives the old desktop back


def test_app_follows_show_desktop(make, desktop):
    lienzo, _desk = make()
    desktop.raise_desktop()
    lienzo.layer.check()
    assert all(desktop.is_topmost(int(w.winId())) for w in lienzo.widgets.values())
    lienzo.set_widget_visible(NOTES, False)
    lienzo.set_widget_visible(NOTES, True)  # re-created while the desktop is up
    assert desktop.is_topmost(int(lienzo.widgets[NOTES].winId()))
    desktop.lower_desktop()
    lienzo.layer.check()
    assert not any(desktop.is_topmost(int(w.winId())) for w in lienzo.widgets.values())


def test_icons_can_be_kept_from_the_tray(make, desktop):
    lienzo, desk = make()
    lienzo._icons_action.trigger()  # untick "Ocultar los iconos de Windows"
    assert desktop.visible[desktop.VIEW]
    assert not lienzo.config.hide_icons and not lienzo._icons_action.isChecked()
    lienzo.save_now()
    assert desk.saved[-1]["hide_icons"] is False
    assert lienzo._recapturing  # the blur is taken again, now with the icons


def test_config_can_start_with_the_icons_visible(make, desktop):
    lienzo, desk = make(Config(hide_icons=False, widgets=default_layout(AREA)))
    assert desktop.visible[desktop.VIEW] and desk.grabs == [True]
    assert not lienzo._icons_action.isChecked()
    lienzo.shutdown()
    assert desktop.visible[desktop.VIEW]


def test_show_desktop_is_a_clean_view_for_the_pending_capture(make, desktop):
    lienzo, desk = make()
    desk.windows = [(0, 0, 1920, 1080)]  # a maximised program
    lienzo.recapture(wait_ms=0)
    assert lienzo._wants_clean_capture
    lienzo._retry_capture()
    assert not lienzo._recapturing  # still covered
    desktop.raise_desktop()  # Win + D: the program is still "open", but the desktop is over it
    lienzo.layer.check()
    lienzo._retry_capture()
    assert lienzo._recapturing


def test_hide_icons_setting_is_saved_and_defaults_to_on(tmp_path):
    path = tmp_path / "config.json"
    save_config(Config(hide_icons=False), path)
    assert load_config(path).hide_icons is False
    path.write_text('{"widgets": []}', encoding="utf-8")  # a config written by version 0.1.0
    assert load_config(path).hide_icons is True
