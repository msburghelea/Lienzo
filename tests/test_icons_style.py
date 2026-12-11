"""Icons that match the style: plate, monochrome, accent, neon, pixelated."""

from dataclasses import replace

import pytest
from PySide6.QtCore import QRect, Qt
from PySide6.QtGui import QColor, QImage, QPainter, QPixmap

from lienzo.app import Lienzo
from lienzo.core.config import Config, load_config, save_config
from lienzo.core.palette import Palette
from lienzo.core.style import ICON_MODES, STYLES, resolve, style_from_dict, style_to_dict
from lienzo.ui import icons
from lienzo.ui.folder_view import FolderView
from lienzo.ui.widgets import dock as dock_module


def sample() -> QPixmap:
    pixmap = QPixmap(40, 40)
    pixmap.fill(Qt.transparent)
    painter = QPainter(pixmap)
    painter.fillRect(8, 8, 24, 24, QColor(40, 120, 230))
    painter.fillRect(14, 14, 12, 12, QColor(250, 250, 250))
    painter.end()
    return pixmap


def colours(pixmap: QPixmap) -> set[tuple[int, int, int]]:
    image = pixmap.toImage().convertToFormat(QImage.Format_ARGB32)
    found = set()
    for y in range(image.height()):
        for x in range(image.width()):
            c = image.pixelColor(x, y)
            if c.alpha() > 0:
                found.add((c.red(), c.green(), c.blue()))
    return found


def test_each_style_says_how_its_icons_look():
    assert STYLES["macos"].icon_mode == "placa" and STYLES["terminal"].icon_mode == "acento"
    assert STYLES["retro"].icon_mode == "pixel" and STYLES["neon"].icon_mode == "neon" and STYLES["cristal"].icon_mode == "original"
    theme = resolve(STYLES["macos"], Palette())
    assert theme.icons == "placa"
    assert resolve(STYLES["macos"], Palette(), icons="monocromo").icons == "monocromo"  # the user's choice wins
    again = style_from_dict(style_to_dict(STYLES["papel"]), style_id="propio-1")
    assert again.icon_mode == "monocromo"
    assert style_from_dict({"name": "x", "icon_mode": "holograma"}).icon_mode == "original"


@pytest.mark.parametrize("mode", ICON_MODES)
def test_stylize(app, mode):
    theme = replace(resolve(STYLES["cristal"], Palette(accent=(230, 120, 60))), icon_choice=mode)
    original = sample()
    styled = icons.stylize(original, theme)
    assert styled.size() == original.size()
    assert icons.stylize(original, theme) is styled  # cached
    if mode == "original":
        assert styled is original
    elif mode == "monocromo":
        assert colours(styled) == {theme.text}  # one ink, the shades are in the transparency
    elif mode == "acento":
        r, g, b = theme.accent
        assert all(abs(c[0] / max(1, c[2]) - r / b) < 0.6 for c in colours(styled))  # the accent hue throughout
    elif mode == "placa":
        corner = styled.toImage().pixelColor(20, 3)
        assert corner.alpha() > 0  # the plate fills around the icon


def test_initials_follow_the_icon_look(app):
    theme = resolve(STYLES["terminal"], Palette())
    tile = icons.initials_pixmap("Steam", theme, 40)
    assert not tile.isNull() and tile.width() == 40


def test_app_icon_choice(app, monkeypatch, tmp_path):
    monkeypatch.setattr(dock_module, "special_folder", lambda name: tmp_path / "vacio")
    image = QImage(1920, 1080, QImage.Format_ARGB32_Premultiplied)
    image.fill(QColor(30, 30, 60))
    lienzo = Lienzo(app, Config(), save=lambda c: None, area=(0, 0, 1920, 1032), screen_rect=QRect(0, 0, 1920, 1080),
                    grab=lambda: image, window_rects=lambda: [], tray=False)  # fmt: skip
    assert lienzo.theme.icons == "original"
    lienzo.set_style("macos")
    assert lienzo.theme.icons == "placa"
    lienzo.set_icon_mode("monocromo")
    assert lienzo.theme.icons == "monocromo" and lienzo.config.icon_mode == "monocromo"
    lienzo.open_panel("apariencia")
    box = lienzo.panel.icon_box
    box.setCurrentIndex(box.findData("estilo"))
    assert lienzo.config.icon_mode == "estilo" and lienzo.theme.icons == "placa"
    path = tmp_path / "c.json"
    save_config(Config(icon_mode="pixel"), path)
    assert load_config(path).icon_mode == "pixel"
    path.write_text('{"icon_mode": "raro"}', encoding="utf-8")
    assert load_config(path).icon_mode == "estilo"
    lienzo.panel.close()
    lienzo._retry_timer.stop()
    lienzo._save_timer.stop()
    app.aboutToQuit.disconnect(lienzo.shutdown)
    for widget in lienzo.widgets.values():
        for name in ("_poll", "_timer", "_ticker"):
            if hasattr(widget, name):
                getattr(widget, name).stop()
        widget.close()


def test_folder_view_redraws_icons_when_the_look_changes(app, tmp_path):
    (tmp_path / "carpeta").mkdir()
    (tmp_path / "nota.txt").write_text("x")
    view = FolderView(tmp_path)
    view.set_theme(resolve(STYLES["cristal"], Palette()))
    first = view.items.item(0).icon().cacheKey()
    view.set_theme(resolve(STYLES["cristal"], Palette(), icons="monocromo"))
    assert view.items.item(0).icon().cacheKey() != first
    view.close()
