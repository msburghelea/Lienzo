import random

import pytest
from PySide6.QtCore import QRect
from PySide6.QtGui import QColor, QImage, QPainter

from lienzo.app import Lienzo
from lienzo.core.color import contrast, luminance, over
from lienzo.core.config import Config, load_config, save_config
from lienzo.core.layouts import CLOCK, DOCK, KINDS, NOTES, SYSTEM, default_layout
from lienzo.core.palette import Palette, extract_palette
from lienzo.core.style import (
    ACCENT_CONTRAST,
    BARE,
    BENTO,
    CLARO,
    CRISTAL,
    GLASS,
    SOLID,
    STYLES,
    TIPOGRAFICO,
    get_style,
    resolve,
    visible_on,
)
from lienzo.ui.backdrop import Backdrop
from lienzo.ui.widgets import dock as dock_module

AREA = (0, 0, 1920, 1032)


def random_palettes(count=60):
    random.seed(11)
    for _ in range(count):
        pixels = [(random.randrange(256), random.randrange(256), random.randrange(256)) for _ in range(40)]
        yield extract_palette(pixels)


def test_the_styles_exist_and_are_distinct():
    assert {"cristal", "claro", "tipografico", "bento", "macos", "macos-claro", "mica", "aero", "aurora", "neon", "terminal",
            "papel", "cuaderno", "brutalista", "retro", "puntos", "grafito"} == set(STYLES)  # fmt: skip
    assert (CRISTAL.surface, CLARO.surface, TIPOGRAFICO.surface, BENTO.surface) == (GLASS, GLASS, BARE, SOLID)
    assert CLARO.light and not CRISTAL.light and BENTO.tiles
    assert get_style("bento") is BENTO and get_style("???") is CRISTAL
    assert len({style.name for style in STYLES.values()}) == len(STYLES)
    looks = {(st.surface, st.light, st.shadow, st.texture, st.glow > 0, st.bevel, st.gloss > 0, st.gradient > 0, st.panel_color, st.radius) for st in STYLES.values()}
    assert len(looks) == len(STYLES)  # each one really looks different, not only its corners


def test_every_style_is_readable_on_any_wallpaper():
    for palette in random_palettes():
        for style in STYLES.values():
            base = resolve(style, palette)
            for kind in KINDS:
                theme = base.for_kind(kind)
                worst = palette.panel if style.light else palette.bright
                behind = over(theme.panel, theme.panel_alpha, worst)
                assert contrast(theme.text, behind) >= 4.5, (style.id, kind, palette)
                if theme.panel_alpha > 0.5:  # marks and bars are drawn on the panel
                    assert contrast(theme.accent, theme.panel) >= ACCENT_CONTRAST - 0.05, (style.id, kind, palette)


def test_light_glass_has_dark_text_on_a_light_panel():
    theme = resolve(CLARO, Palette())
    assert luminance(theme.panel) > 0.8 and luminance(theme.text) < 0.05
    assert contrast(theme.accent, theme.panel) >= 4.5  # the amber of the wallpaper would vanish on white
    assert theme.blurred and resolve(CLARO, Palette(), blurred=False).panel_alpha > theme.panel_alpha


def test_bento_gives_each_widget_its_tile():
    palette = Palette()
    theme = resolve(BENTO, palette)
    assert theme.panel_alpha == 1.0 and not theme.blurred
    clock, notes, system, dock = (theme.for_kind(kind) for kind in (CLOCK, NOTES, SYSTEM, DOCK))
    assert clock.panel == palette.accent and clock.text == (0, 0, 0)
    assert luminance(notes.panel) > 0.7 and luminance(notes.text) < 0.05
    assert system is theme and dock is theme and luminance(system.panel) < 0.03
    assert len({clock.panel, notes.panel, system.panel}) == 3
    assert resolve(CRISTAL, palette).for_kind(CLOCK).panel == palette.panel  # other styles: one look for all


def test_no_panel_style_only_veils_what_needs_it():
    theme = resolve(TIPOGRAFICO, Palette(bright=(250, 240, 200)))
    assert not theme.blurred
    over_dark = theme.over((12, 10, 24))
    over_bright = theme.over((250, 240, 200))
    assert over_dark.panel_alpha == 0.0  # text alone on the wallpaper
    assert over_bright.panel_alpha > 0.4
    assert contrast(theme.text, over(theme.panel, over_bright.panel_alpha, (250, 240, 200))) >= 4.5
    assert resolve(CRISTAL, Palette()).over((255, 255, 255)) == resolve(CRISTAL, Palette())  # glass does not change


def test_visible_on_moves_only_as_far_as_needed():
    assert visible_on((240, 200, 110), (20, 16, 12)) == (240, 200, 110)  # already fine on dark
    darker = visible_on((240, 200, 110), (250, 248, 240), target=4.5)
    assert contrast(darker, (250, 248, 240)) >= 4.5 and darker != (240, 200, 110)
    lighter = visible_on((40, 30, 90), (20, 16, 12))
    assert contrast(lighter, (20, 16, 12)) >= 3.0


def test_backdrop_reports_the_worst_spot_under_a_widget(app):
    image = QImage(480, 270, QImage.Format_ARGB32_Premultiplied)  # a 1920x1080 screen at quarter size
    image.fill(QColor(10, 10, 20))
    painter = QPainter(image)
    painter.fillRect(QRect(240, 0, 240, 270), QColor(250, 240, 200))  # right half bright
    painter.end()
    backdrop = Backdrop(image, QRect(0, 0, 1920, 1080))
    assert backdrop.extreme(QRect(100, 100, 300, 200)) == (10, 10, 20)
    assert backdrop.extreme(QRect(1500, 100, 300, 200)) == (250, 240, 200)
    straddling = QRect(800, 100, 320, 200)
    assert backdrop.extreme(straddling) == (250, 240, 200) and backdrop.extreme(straddling, brightest=False) == (10, 10, 20)
    assert backdrop.extreme(QRect(5000, 100, 300, 200)) is None  # another monitor
    assert backdrop.extreme(QRect(1700, 900, 400, 300)) == (250, 240, 200)  # partly off screen: uses what is on it


# ---------------------------------------------------------------- in the app
@pytest.fixture
def make(app, monkeypatch, tmp_path):
    monkeypatch.setattr(dock_module, "special_folder", lambda name: tmp_path / "vacio")
    created = []

    def _make(config=None):
        image = QImage(1920, 1080, QImage.Format_ARGB32_Premultiplied)
        image.fill(QColor(12, 10, 24))  # dark wallpaper...
        painter = QPainter(image)
        painter.fillRect(QRect(0, 0, 960, 1080), QColor(250, 240, 200))  # ...with a bright left half
        painter.end()
        saved = []
        lienzo = Lienzo(
            app,
            config if config is not None else Config(),
            save=lambda cfg: saved.append(cfg.to_dict()),
            area=AREA,
            screen_rect=QRect(0, 0, 1920, 1080),
            grab=lambda: image,
            window_rects=lambda: [],
            tray=False,
        )
        lienzo.saved = saved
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


def test_style_can_be_changed_from_the_tray(make):
    lienzo = make()
    assert lienzo._style_actions["cristal"].isChecked()
    lienzo._style_actions["bento"].trigger()
    assert lienzo.config.style == "bento" and lienzo.theme.style is BENTO
    assert lienzo._style_actions["bento"].isChecked() and not lienzo._style_actions["cristal"].isChecked()
    assert lienzo.widgets[CLOCK].theme.panel == lienzo.theme.accent  # its accent tile
    assert lienzo.widgets[SYSTEM].theme.panel == lienzo.theme.panel
    assert not lienzo.theme.blurred
    lienzo.save_now()
    assert lienzo.saved[-1]["style"] == "bento"

    lienzo.set_widget_visible(CLOCK, False)
    lienzo.set_widget_visible(CLOCK, True)  # a widget created later gets its tile too
    assert lienzo.widgets[CLOCK].theme.panel == lienzo.theme.accent
    lienzo.set_style("inventado")
    assert lienzo.config.style == "bento"
    lienzo.set_style("cristal")
    assert lienzo.theme.blurred and lienzo.widgets[CLOCK].theme is lienzo.theme


def test_no_panel_style_follows_what_is_behind_each_widget(make):
    lienzo = make(Config(style="tipografico"))
    clock = lienzo.widgets[CLOCK]  # top right: over the dark half
    assert clock.theme.panel_alpha == 0.0
    clock.drop_at(100, 100)  # dragged over the bright half
    assert clock.theme.panel_alpha > 0.4
    clock.drop_at(1500, 100)
    assert clock.theme.panel_alpha == 0.0


def test_style_is_saved_and_survives_a_restart(tmp_path):
    path = tmp_path / "config.json"
    save_config(Config(style="claro", widgets=default_layout(AREA)), path)
    assert load_config(path).style == "claro"


def test_no_built_in_style_paints_a_gradient():
    """Natural colours: no accent washes from a corner in the styles that come with Lienzo."""
    assert all(style.gradient == 0 for style in STYLES.values())
