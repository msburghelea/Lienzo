import pytest
from PySide6.QtCore import QRect, Qt
from PySide6.QtGui import QColor, QImage, QPainter
from PySide6.QtTest import QTest
from fakes import FakeDesktop

from lienzo.app import Lienzo
from lienzo.core.config import BACKDROP_BLUR, BACKDROP_TINT, COLORS_FROM_WALLPAPER, COLORS_MANUAL, Config, load_config, save_config
from lienzo.core.layouts import CLOCK, DOCK, KINDS, NOTES, SYSTEM
from lienzo.core.style import BENTO, CRISTAL, MAX_OPACITY, MIN_OPACITY, Palette, resolve
from lienzo.ui.control_panel import PAGES, PRESET_ACCENTS, ControlPanel
from lienzo.ui.controls import ColorDot, StyleCard, ToggleSwitch
from lienzo.ui.widgets import dock as dock_module

AREA = (0, 0, 1920, 1032)


def wallpaper(sun=(240, 150, 40)) -> QImage:
    image = QImage(1920, 1080, QImage.Format_ARGB32_Premultiplied)
    image.fill(QColor(20, 24, 60))
    painter = QPainter(image)
    painter.fillRect(QRect(1200, 300, 500, 500), QColor(*sun))
    painter.end()
    return image


@pytest.fixture
def make(app, monkeypatch, tmp_path):
    monkeypatch.setattr(dock_module, "special_folder", lambda name: tmp_path / "vacio")
    created = []

    def _make(config=None, desktop=None):
        image = {"now": wallpaper()}
        saved = []
        lienzo = Lienzo(
            app,
            config if config is not None else Config(),
            save=lambda cfg: saved.append(cfg.to_dict()),
            area=AREA,
            screen_rect=QRect(0, 0, 1920, 1080),
            grab=lambda: image["now"],
            window_rects=lambda: [],
            desktop=desktop,
            tray=False,
        )
        lienzo.layer._timer.stop()
        lienzo.saved, lienzo.image = saved, image
        created.append(lienzo)
        return lienzo

    yield _make
    for lienzo in created:
        lienzo._retry_timer.stop()
        lienzo._save_timer.stop()
        lienzo.layer.stop()
        if lienzo.panel is not None:
            lienzo.panel.close()
        try:
            app.aboutToQuit.disconnect(lienzo.shutdown)
        except (RuntimeError, TypeError):
            pass
        for widget in list(lienzo.widgets.values()):
            if hasattr(widget, "_poll"):
                widget._poll.stop()
            widget.close()


@pytest.fixture
def panel(make):
    lienzo = make()
    lienzo.open_panel()
    return lienzo.panel


# -------------------------------------------------------------------- controls
def test_switch_slides_and_reports(app):
    switch = ToggleSwitch()
    changes = []
    switch.toggled.connect(changes.append)
    switch.show()
    QTest.mouseClick(switch, Qt.LeftButton)
    assert switch.isChecked() and changes == [True]
    QTest.qWait(200)
    assert switch._position == pytest.approx(1.0)
    switch.setChecked(False)  # from code: jumps, no animation
    assert switch._position == 0.0
    switch.close()


def test_dot_and_card_are_checkable(app):
    dot = ColorDot((10, 20, 30))
    dot.click()
    assert dot.isChecked()
    card = StyleCard(BENTO)
    card.set_palette(Palette(), (242, 197, 110), (240, 240, 240))
    image = QImage(card.size(), QImage.Format_ARGB32_Premultiplied)
    image.fill(Qt.transparent)
    card.render(image)
    assert image.pixelColor(card.width() // 2, 40).alpha() == 255  # the miniature is painted


# ----------------------------------------------------------------------- panel
def test_panel_opens_once_and_shows_the_real_state(make):
    lienzo = make()
    assert lienzo.panel is None  # not built until someone asks for it
    lienzo.open_panel()
    panel = lienzo.panel
    assert isinstance(panel, ControlPanel) and panel.isVisible()
    lienzo.open_panel("apariencia")
    assert lienzo.panel is panel and panel.stack.currentIndex() == [k for k, _ in PAGES].index("apariencia")
    assert all(panel.module_switches[k].isChecked() for k in KINDS)
    assert panel.style_cards["cristal"].isChecked()
    assert panel.wallpaper_switch.isChecked() and panel.wallpaper_dot.isChecked()
    assert panel.wallpaper_dot.color == lienzo.config.palette.accent
    assert "(auto)" in panel.opacity_value.text() and "(estilo)" in panel.radius_value.text()
    assert not panel.taskbar_switch.isEnabled()  # no Windows desktop in this test


def test_module_switches_add_and_remove_widgets(panel):
    lienzo = panel.lienzo
    panel.module_switches[NOTES].click()
    assert NOTES not in lienzo.widgets and not lienzo.config.widget(NOTES).visible
    assert not lienzo._widget_actions[NOTES].isChecked()  # the tray menu agrees
    panel.module_switches[NOTES].click()
    assert lienzo.widgets[NOTES].isVisible()
    lienzo.set_widget_visible(SYSTEM, False)  # from elsewhere (the × of edit mode)...
    assert not panel.module_switches[SYSTEM].isChecked()  # ...the panel follows


def test_style_cards_change_the_style(panel):
    lienzo = panel.lienzo
    panel.style_cards["bento"].click()
    assert lienzo.config.style == "bento" and lienzo.theme.style is BENTO
    assert panel.style_cards["bento"].isChecked() and not panel.style_cards["cristal"].isChecked()
    assert not panel.opacity_slider.isEnabled()  # bento has no glass
    assert "no usa cristal" in panel.opacity_note.text()
    assert lienzo._style_actions["bento"].isChecked()


def test_accent_presets_and_back_to_the_wallpaper(panel):
    lienzo = panel.lienzo
    wallpaper_accent = lienzo.config.palette.accent
    name, color = PRESET_ACCENTS[4]
    panel.preset_dots[4].click()
    assert lienzo.config.palette.accent == color and lienzo.config.colors_mode == COLORS_MANUAL
    assert panel.preset_dots[4].isChecked() and not panel.wallpaper_dot.isChecked()
    assert not panel.wallpaper_switch.isChecked()
    assert panel.wallpaper_dot.color == wallpaper_accent  # still offered while a preset is in use

    panel.wallpaper_dot.click()
    assert lienzo.config.colors_mode == COLORS_FROM_WALLPAPER
    assert lienzo.config.palette.accent == wallpaper_accent  # immediately, before the new screenshot
    assert panel.wallpaper_dot.isChecked() and not any(d.isChecked() for d in panel.preset_dots)
    if lienzo._recapturing:
        lienzo._finish_recapture(list(lienzo.widgets.values()), True)


def test_wallpaper_accent_is_remembered_even_with_a_manual_accent(panel):
    lienzo = panel.lienzo
    panel.preset_dots[0].click()
    lienzo.image["now"] = wallpaper(sun=(60, 220, 120))  # new wallpaper: green sun
    lienzo.recapture(force=True, wait_ms=0)
    assert lienzo.config.palette.accent == PRESET_ACCENTS[0][1]  # the manual choice stays
    green = lienzo.wallpaper_palette.accent
    assert green[1] > green[0] and panel.wallpaper_dot.color == green  # but the panel offers the new one


def test_opacity_slider_respects_legibility(panel):
    lienzo = panel.lienzo
    panel.opacity_slider.setValue(30)
    assert lienzo.config.opacity == 0.30
    assert lienzo.theme.panel_alpha >= 0.30
    assert "30 %" in panel.opacity_value.text()
    panel.opacity_slider.setValue(80)
    assert lienzo.config.opacity == 0.80 and lienzo.theme.panel_alpha == pytest.approx(0.80)
    assert all(w.theme.panel_alpha == pytest.approx(0.80) for w in lienzo.widgets.values())
    panel.opacity_reset.click()
    assert lienzo.config.opacity is None and "(auto)" in panel.opacity_value.text()


def test_legibility_note_when_the_wallpaper_needs_denser_glass(make):
    lienzo = make()
    lienzo.config.palette = Palette(bright=(255, 255, 250))  # a very bright wallpaper zone
    lienzo.open_panel()
    lienzo.set_opacity(MIN_OPACITY)
    assert lienzo.theme.panel_alpha > MIN_OPACITY
    assert "Lienzo lo sube solo" in lienzo.panel.opacity_note.text()


def test_radius_slider_rounds_every_widget(panel):
    lienzo = panel.lienzo
    panel.radius_slider.setValue(6)
    assert lienzo.config.radius == 6
    assert lienzo.widgets[CLOCK].corner_radius() == 6
    assert lienzo.widgets[DOCK].corner_radius() == 6  # the bar follows too
    panel.radius_slider.setValue(40)
    assert lienzo.widgets[DOCK].corner_radius() == lienzo.widgets[DOCK].metrics.radius  # never more than a pill
    panel.radius_reset.click()
    assert lienzo.config.radius is None and lienzo.widgets[CLOCK].corner_radius() == CRISTAL.radius


def test_blur_switch(panel):
    lienzo = panel.lienzo
    panel.blur_switch.click()
    assert lienzo.config.backdrop == BACKDROP_TINT and not lienzo.theme.blurred
    panel.blur_switch.click()
    assert lienzo.config.backdrop == BACKDROP_BLUR and lienzo.theme.blurred


def test_edit_button_toggles_and_relabels(panel):
    lienzo = panel.lienzo
    panel.edit_button.click()
    assert lienzo.edit_mode and panel.edit_button.text() == "Terminar de mover"
    panel.edit_button.click()
    assert not lienzo.edit_mode and panel.edit_button.text() == "Mover widgets"


def test_windows_switches_work_with_a_desktop(make):
    desktop = FakeDesktop()
    lienzo = make(desktop=desktop)
    lienzo.open_panel()
    panel = lienzo.panel
    assert panel.taskbar_switch.isEnabled() and panel.taskbar_switch.isChecked()
    panel.taskbar_switch.click()
    assert desktop.visible[desktop.TASKBAR] and not lienzo.config.replace_taskbar
    panel.icons_switch.click()
    assert desktop.visible[desktop.VIEW] and not lienzo.config.hide_icons


def test_sync_does_not_echo_back_into_the_app(panel, monkeypatch):
    lienzo = panel.lienzo
    calls = []
    monkeypatch.setattr(lienzo, "set_opacity", lambda value: calls.append(value))
    panel.sync()
    panel.sync()
    assert calls == []  # painting the controls never counts as the user moving them


def test_settings_are_saved(panel, tmp_path):
    lienzo = panel.lienzo
    panel.opacity_slider.setValue(70)
    panel.radius_slider.setValue(10)
    lienzo.save_now()
    assert lienzo.saved[-1]["opacity"] == 0.7 and lienzo.saved[-1]["radius"] == 10
    path = tmp_path / "c.json"
    save_config(Config(opacity=0.7, radius=10), path)
    loaded = load_config(path)
    assert (loaded.opacity, loaded.radius) == (0.7, 10)


@pytest.mark.parametrize("bad", ["70", True, -1, 50.0, None, [0.5]])
def test_bad_opacity_values_fall_back(tmp_path, bad):
    path = tmp_path / "c.json"
    import json

    path.write_text(json.dumps({"opacity": bad, "radius": bad}), encoding="utf-8")
    loaded = load_config(path)
    assert loaded.opacity is None and loaded.radius is None


def test_resolve_with_user_choices():
    palette = Palette()
    theme = resolve(CRISTAL, palette, opacity=0.9, radius=4)
    assert theme.panel_alpha == pytest.approx(MAX_OPACITY) or theme.panel_alpha >= 0.9 - 0.001
    assert theme.radius == 4 and theme.custom_radius == 4
    assert resolve(BENTO, palette, opacity=0.2).panel_alpha == 1.0  # solid styles ignore opacity
    assert resolve(CRISTAL, palette, radius=99).radius == 40
    assert resolve(CRISTAL, palette).custom_radius is None
