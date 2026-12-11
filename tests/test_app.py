import logging
import sys

import pytest
from PySide6.QtCore import QRect
from PySide6.QtGui import QColor, QImage, QPainter

from lienzo import selftest
from lienzo.app import FACTORIES, Lienzo, setup_logging
from lienzo.core.color import to_hls
from lienzo.core.config import BACKDROP_BLUR, BACKDROP_TINT, COLORS_FROM_WALLPAPER, COLORS_MANUAL, Config, WidgetConfig
from lienzo.core.layouts import CLOCK, DOCK, KINDS, NOTES, SYSTEM, default_layout
from lienzo.core.palette import DEFAULT_ACCENT, Palette
from lienzo.ui.widgets import dock as dock_module

AREA = (0, 0, 1920, 1032)
SCREEN = QRect(0, 0, 1920, 1080)


def wallpaper(sky=(20, 24, 60), sun=(240, 150, 40)) -> QImage:
    image = QImage(1920, 1080, QImage.Format_ARGB32_Premultiplied)
    image.fill(QColor(*sky))
    painter = QPainter(image)
    painter.fillRect(QRect(1200, 300, 500, 500), QColor(*sun))
    painter.end()
    return image


class Desk:
    """A fake desktop: what a screenshot returns and which windows are open."""

    def __init__(self):
        self.image = wallpaper()
        self.windows = []
        self.grabs = 0
        self.saved = []

    def grab(self):
        self.grabs += 1
        return self.image


@pytest.fixture
def desk():
    return Desk()


@pytest.fixture
def make(app, desk, monkeypatch, tmp_path):
    monkeypatch.setattr(dock_module, "special_folder", lambda name: tmp_path / "escritorio-vacio")
    created = []

    def _make(config=None, **kwargs):
        options = dict(
            save=lambda cfg: desk.saved.append(cfg.to_dict()),
            area=AREA,
            screen_rect=SCREEN,
            grab=desk.grab,
            window_rects=lambda: list(desk.windows),
            tray=False,
        )
        options.update(kwargs)
        lienzo = Lienzo(app, config if config is not None else Config(), **options)
        created.append(lienzo)
        return lienzo

    yield _make
    for lienzo in created:
        lienzo._retry_timer.stop()
        lienzo._save_timer.stop()
        try:
            app.aboutToQuit.disconnect(lienzo.shutdown)
        except (RuntimeError, TypeError):
            pass
        for widget in list(lienzo.widgets.values()):
            widget.close()


def hue(color):
    return to_hls(color)[0] * 360


def test_first_run_puts_every_widget_on_the_desktop(make, desk):
    lienzo = make()
    assert lienzo.first_run
    assert set(lienzo.widgets) == set(KINDS) and set(KINDS) <= set(FACTORIES)
    assert all(w.isVisible() for w in lienzo.widgets.values())
    expected = {w.id: (w.x, w.y) for w in default_layout(AREA)}
    for kind in (CLOCK, NOTES, SYSTEM):
        assert (lienzo.widgets[kind].x(), lienzo.widgets[kind].y()) == expected[kind]
    lienzo.save_now()
    assert [w["kind"] for w in desk.saved[-1]["widgets"]] == [w.kind for w in default_layout(AREA)]


def test_colours_and_blur_come_from_the_clean_desktop(make, desk):
    lienzo = make()
    assert desk.grabs == 1
    assert 20 <= hue(lienzo.config.palette.accent) <= 45  # the orange sun
    assert lienzo.config.palette.accent != DEFAULT_ACCENT
    assert lienzo.backdrop is not None and lienzo.theme.blurred
    assert not lienzo._wants_clean_capture
    assert all(w.theme is lienzo.theme and w.backdrop is lienzo.backdrop for w in lienzo.widgets.values())


def test_open_windows_are_left_out_of_the_colours_and_blur_waits(make, desk):
    # a huge green window covers the right half, including the sun
    painter = QPainter(desk.image)
    painter.fillRect(QRect(960, 0, 960, 1080), QColor(0, 255, 0))
    painter.end()
    desk.windows = [(960, 0, 960, 1080)]
    lienzo = make()
    accent = lienzo.config.palette.accent
    assert not 90 <= hue(accent) <= 150  # the green window did not decide the accent
    assert lienzo.backdrop is None and not lienzo.theme.blurred
    assert lienzo._wants_clean_capture

    # still covered: the periodic check does nothing
    lienzo._retry_capture()
    assert desk.grabs == 1
    # the user minimises the window: the next check takes the capture
    desk.image = wallpaper()
    desk.windows = []
    lienzo._retry_capture()
    assert lienzo._recapturing  # widgets hidden, waiting a moment before the screenshot
    assert not any(w.isVisible() for w in lienzo.widgets.values())
    hidden = list(lienzo.widgets.values())
    lienzo._finish_recapture(hidden, False)
    assert desk.grabs == 2
    assert lienzo.backdrop is not None and lienzo.theme.blurred
    assert all(w.isVisible() for w in lienzo.widgets.values())
    assert 20 <= hue(lienzo.config.palette.accent) <= 45
    assert not lienzo._wants_clean_capture


def test_desktop_fully_covered_keeps_the_saved_colours(make, desk):
    desk.windows = [(0, 0, 1920, 1080)]
    saved = Palette().with_accent((10, 200, 120))
    lienzo = make(Config(palette=saved, widgets=default_layout(AREA)))
    assert lienzo.config.palette == saved
    assert lienzo.backdrop is None


def test_manual_accent_survives_new_captures(make, desk):
    lienzo = make()
    lienzo.set_accent((90, 200, 255))
    assert lienzo.config.colors_mode == COLORS_MANUAL
    assert lienzo.theme.accent == (90, 200, 255)
    assert not lienzo._wallpaper_action.isChecked()
    desk.image = wallpaper(sun=(255, 0, 80))
    lienzo.recapture(force=True, wait_ms=0)
    assert lienzo.config.palette.accent == (90, 200, 255)
    lienzo.save_now()
    assert desk.saved[-1]["colors"]["mode"] == COLORS_MANUAL
    assert desk.saved[-1]["colors"]["accent"] == "#5AC8FF"
    # back to following the wallpaper: it looks at the desktop again
    lienzo._wallpaper_action.trigger()
    assert lienzo.config.colors_mode == COLORS_FROM_WALLPAPER
    assert lienzo._recapturing
    lienzo._finish_recapture(list(lienzo.widgets.values()), True)
    new_hue = hue(lienzo.config.palette.accent)
    assert new_hue > 320 or new_hue < 15  # the new pink-red sun


def test_forced_capture_tolerates_small_windows_but_not_a_covered_desktop(make, desk):
    lienzo = make()
    first = lienzo.backdrop
    desk.windows = [(0, 0, 600, 500)]  # ~13 % of the screen
    lienzo.recapture(force=True, wait_ms=0)
    assert lienzo.backdrop is not first and not lienzo._wants_clean_capture
    second = lienzo.backdrop
    desk.windows = [(0, 0, 1920, 1000)]
    lienzo.recapture(force=True, wait_ms=0)
    assert lienzo.backdrop is second  # kept the last good one
    assert lienzo._wants_clean_capture


def test_no_screenshot_available_still_works(make, desk):
    lienzo = make(grab=lambda: None)
    assert set(lienzo.widgets) == set(KINDS)
    assert lienzo.backdrop is None and not lienzo.theme.blurred
    assert lienzo.config.palette == Palette()
    assert not lienzo._wants_clean_capture  # nothing to retry
    lienzo._retry_capture()
    lienzo.recapture(force=True, wait_ms=0)
    assert all(w.isVisible() for w in lienzo.widgets.values())


def test_glass_mode_switch(make):
    lienzo = make()
    blurred_alpha = lienzo.theme.panel_alpha
    lienzo.set_backdrop(BACKDROP_TINT)
    assert not lienzo.theme.blurred and lienzo.theme.panel_alpha > blurred_alpha
    assert lienzo._backdrop_actions[BACKDROP_TINT].isChecked()
    assert not lienzo._backdrop_actions[BACKDROP_BLUR].isChecked()
    lienzo.set_backdrop("inventado")
    assert lienzo.config.backdrop == BACKDROP_BLUR and lienzo.theme.blurred


def test_hide_and_show_a_widget(make, isolated_config):
    lienzo = make()
    notes = lienzo.widgets[NOTES]
    notes.editor.setPlainText("no me pierdas")
    lienzo.set_edit_mode(True)
    notes.hide_requested.emit(notes)  # the × of the edit overlay
    assert NOTES not in lienzo.widgets
    assert not lienzo.config.widget(NOTES).visible
    assert not lienzo._widget_actions[NOTES].isChecked()
    assert (isolated_config / "notas.txt").read_text(encoding="utf-8") == "no me pierdas"
    lienzo._widget_actions[NOTES].trigger()  # tick it again in the tray menu
    assert lienzo.widgets[NOTES].isVisible()
    assert lienzo.widgets[NOTES].edit_mode  # new widgets join the current mode
    assert lienzo.widgets[NOTES].editor.toPlainText() == "no me pierdas"
    lienzo.set_widget_visible("no-existe", True)  # ignored


def test_hidden_widgets_stay_hidden_on_the_next_start(make):
    widgets = default_layout(AREA)
    next(w for w in widgets if w.kind == SYSTEM).visible = False
    lienzo = make(Config(widgets=widgets))
    assert not lienzo.first_run
    assert SYSTEM not in lienzo.widgets and len(lienzo.widgets) == len(KINDS) - 1
    assert not lienzo._widget_actions[SYSTEM].isChecked()


def test_old_config_gets_the_new_widgets_and_keeps_positions(make):
    lienzo = make(Config(widgets=[WidgetConfig(CLOCK, CLOCK, 104, 96)]))
    assert set(lienzo.widgets) == set(KINDS)
    assert (lienzo.widgets[CLOCK].x(), lienzo.widgets[CLOCK].y()) == (104, 96)


def test_widgets_saved_off_screen_come_back(make):
    widgets = default_layout(AREA)
    clock = next(w for w in widgets if w.kind == CLOCK)
    clock.x, clock.y = 5000, -900  # it was on a second monitor that is gone
    system = next(w for w in widgets if w.kind == SYSTEM)
    kept = (system.x, system.y)
    lienzo = make(Config(widgets=widgets))
    shown = lienzo.widgets[CLOCK]
    assert 0 <= shown.x() and shown.x() + shown.width() <= 1920
    assert 0 <= shown.y() and shown.y() + shown.height() <= 1032
    assert (clock.x, clock.y) == (shown.x(), shown.y())
    assert (lienzo.widgets[SYSTEM].x(), lienzo.widgets[SYSTEM].y()) == kept


def test_edit_mode_reaches_every_widget_and_the_menu(make):
    lienzo = make()
    lienzo._edit_action.trigger()
    assert lienzo.edit_mode and all(w.edit_mode for w in lienzo.widgets.values())
    lienzo._retry_capture()  # never hides the widgets while the user is arranging them
    assert not lienzo._recapturing
    lienzo._edit_action.trigger()
    assert not lienzo.edit_mode and not any(w.edit_mode for w in lienzo.widgets.values())


def test_reset_layout(make):
    lienzo = make()
    dock = lienzo.widgets[DOCK]
    dock.add_item("a.lnk")
    dock.add_item("b.lnk")
    for widget in lienzo.widgets.values():
        widget.drop_at(200, 200)
    lienzo.reset_layout()
    expected = {w.id: (w.x, w.y) for w in default_layout(AREA)}
    assert (lienzo.widgets[CLOCK].x(), lienzo.widgets[CLOCK].y()) == expected[CLOCK]
    assert lienzo.config.widget(SYSTEM).y == expected[SYSTEM][1]
    assert abs(dock.x() + dock.width() / 2 - 960) <= 1  # centred with its real width
    assert lienzo.config.widget(DOCK).x == dock.x()


def test_moving_a_widget_saves_the_config(make, desk, app):
    lienzo = make()
    lienzo.save_now()
    count = len(desk.saved)
    lienzo.widgets[CLOCK].drop_at(403, 301)
    assert lienzo._save_timer.isActive()
    lienzo.save_now()
    assert len(desk.saved) == count + 1
    saved_clock = next(w for w in desk.saved[-1]["widgets"] if w["kind"] == CLOCK)
    assert (saved_clock["x"], saved_clock["y"]) == (400, 304)


def test_shutdown_saves_notes_and_config(make, desk, isolated_config):
    lienzo = make()
    lienzo.widgets[NOTES].editor.setPlainText("última línea")
    lienzo.shutdown()
    assert (isolated_config / "notas.txt").read_text(encoding="utf-8") == "última línea"
    assert desk.saved and not lienzo._save_timer.isActive()


def test_delayed_start_shows_nothing_until_it_is_time(make, desk):
    lienzo = make(start_delay_ms=60_000)
    assert not lienzo.started and lienzo.widgets == {} and desk.grabs == 0
    lienzo.recapture(force=True)  # ignored before the start
    assert desk.grabs == 0
    lienzo.start()
    lienzo.start()  # idempotent
    assert desk.grabs == 1 and set(lienzo.widgets) == set(KINDS)


def test_a_failed_save_does_not_crash(make):
    def broken(_config):
        raise PermissionError("disco protegido")

    lienzo = make(save=broken)
    lienzo.save_now()


def test_self_test_passes():
    assert selftest.main() == 0
    assert selftest.LOG.read_text(encoding="utf-8") == "OK\n"


def test_errors_end_up_in_the_log_file(make, isolated_config, monkeypatch):
    monkeypatch.setattr(sys, "excepthook", sys.excepthook)  # restored after the test
    monkeypatch.setattr(sys, "__excepthook__", lambda *args: None)  # keep the test output clean
    setup_logging()
    try:
        make()
        try:
            raise RuntimeError("algo ha fallado en un widget")
        except RuntimeError:
            sys.excepthook(*sys.exc_info())
        for handler in logging.getLogger().handlers:
            handler.flush()
        text = (isolated_config / "lienzo.log").read_text(encoding="utf-8")
        assert "Captura 1920x1080: 0 % tapado por ventanas, usable" in text
        assert "Error no controlado" in text and "algo ha fallado en un widget" in text
    finally:
        logging.basicConfig(handlers=[logging.NullHandler()], force=True)
