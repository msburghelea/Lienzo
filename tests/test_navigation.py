"""Lienzo's menu in its five shapes, the hot corner, and the desktop window above the widgets."""

import pytest
from PySide6.QtCore import QPoint, QPointF, QRect, QRectF, Qt
from PySide6.QtGui import QColor, QImage, QPainter
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication

from lienzo.app import Lienzo
from lienzo.core.config import Config, load_config, save_config
from lienzo.core.desktop import NoDesktop
from lienzo.core.navigation import NAV_STYLES, NavEntry, NavSection, corner_hit, search
from lienzo.core.palette import Palette
from lienzo.core.style import STYLES, resolve
from lienzo.ui import navigators as nav
from lienzo.ui.surface import paint_panel
from lienzo.ui.widgets import dock as dock_module

AREA = (0, 0, 1920, 1032)


def sample(log):
    return [
        NavSection("apps", "Apps", [NavEntry("Steam", lambda: log.append("Steam")), NavEntry("Blender", lambda: log.append("Blender"))]),
        NavSection("widgets", "Widgets", [NavEntry("Reloj", lambda: log.append("Reloj"), checked=True)]),
        NavSection("sistema", "Sistema", [NavEntry("Apagar", lambda: log.append("Apagar"), confirm=True)]),
        NavSection("vacia", "Vacía", []),
    ]


def paints(widget):
    image = QImage(widget.size(), QImage.Format_ARGB32_Premultiplied)
    image.fill(Qt.transparent)
    widget.render(image)


# --------------------------------------------------------------------- model
def test_search_and_corners():
    log = []
    found = search(sample(log), "ste")
    assert [e.name for _, e in found] == ["Steam"]
    assert [e.name for _, e in search(sample(log), "apps")] == ["Steam", "Blender"]  # the section name counts
    assert len(search(sample(log), "")) == 4
    screen = (0, 0, 1920, 1080)
    assert corner_hit((0, 0), screen, "arriba-izquierda") and corner_hit((1919, 1), screen, "arriba-derecha")
    assert corner_hit((1, 1079), screen, "abajo-izquierda") and not corner_hit((50, 0), screen, "arriba-izquierda")
    assert not corner_hit((0, 0), screen, "ninguna")
    assert set(NAV_STYLES) == set(nav.NAVIGATORS)


# ---------------------------------------------------------------- the shapes
def test_wheel_goes_into_a_section_and_back(app, theme):
    log = []
    wheel = nav.RadialNav(theme)
    wheel.open_menu(sample(log), QPoint(400, 400))
    assert len(wheel.items()) == 3 and wheel.section is None  # the empty section is left out
    QTest.keyClick(wheel, Qt.Key_Return)  # into «Apps»
    assert wheel.section.name == "Apps" and [e.name for e in wheel.items()] == ["Steam", "Blender"]
    paints(wheel)
    QTest.keyClick(wheel, Qt.Key_Backspace)
    assert wheel.section is None and wheel.hovered == 0
    QTest.keyClick(wheel, Qt.Key_1)
    QTest.keyClick(wheel, Qt.Key_2)
    assert log == ["Blender"] and not wheel.isVisible()
    wheel.open_menu(sample(log), QPoint(400, 400))
    center = wheel.center()
    first = wheel.point_of(0)
    QTest.mouseClick(wheel, Qt.LeftButton, Qt.NoModifier, first.toPoint())
    assert wheel.section is not None
    QTest.mouseClick(wheel, Qt.LeftButton, Qt.NoModifier, center.toPoint())  # the middle goes back
    assert wheel.section is None
    assert wheel.sector_at(QPointF(center.x(), center.y() - 150)) == 0 and wheel.sector_at(center) is None
    wheel.close()


def test_sao_column(app, theme):
    log = []
    sao = nav.SaoNav(theme)
    sao.open_menu(sample(log), QPoint(300, 200))
    sao._drop.stop()
    sao.progress = 1.0
    assert [s.name for s in sao.sections] == ["Apps", "Widgets", "Sistema"]
    paints(sao)
    QTest.keyClick(sao, Qt.Key_Down)
    QTest.keyClick(sao, Qt.Key_Down)
    assert sao.selected == 2  # Sistema
    QTest.keyClick(sao, Qt.Key_Right)
    QTest.keyClick(sao, Qt.Key_Return)
    assert log == [] and sao.armed is not None  # «Apagar» asks first
    paints(sao)
    QTest.keyClick(sao, Qt.Key_Return)
    assert log == ["Apagar"] and not sao.isVisible()
    sao.open_menu(sample(log), QPoint(300, 200))
    sao._drop.stop()
    sao.progress = 1.0
    QTest.mouseClick(sao, Qt.LeftButton, Qt.NoModifier, sao.button_rect(0).center().toPoint())
    QTest.mouseClick(sao, Qt.LeftButton, Qt.NoModifier, sao.row_rect(0).center().toPoint())
    assert log[-1] == "Steam"


def test_grid_with_tabs_and_search(app, theme):
    log = []
    grid = nav.GridNav(theme)
    grid.open_menu(sample(log), QPoint(10, 10))
    assert len(grid.shown()) == 4
    grid.mouseReleaseEvent(type("E", (), {"position": lambda self: grid.tab_rects()[2].center()})())  # tab «Widgets»
    assert [e.name for e in grid.shown()] == ["Reloj"]
    paints(grid)
    QTest.keyClicks(grid.field, "blen")
    assert [e.name for e in grid.shown()] == ["Blender"]
    QTest.keyClick(grid.field, Qt.Key_Return)
    assert log == ["Blender"] and not grid.isVisible()


def test_palette(app, theme):
    log = []
    palette = nav.PaletteNav(theme)
    palette.open_menu(sample(log), QPoint(10, 10))
    full = palette.height()
    QTest.keyClicks(palette.field, "re")
    assert [e.name for _, e in palette.results()] == ["Reloj"] and palette.height() < full
    paints(palette)
    QTest.keyClick(palette.field, Qt.Key_Return)
    assert log == ["Reloj"]


def test_side_panel(app, theme):
    log = []
    side = nav.SideNav(theme)
    side.open_menu(sample(log), QPoint(10, 10))
    side._slide.stop()
    rows = side.layout_rows()
    assert [(s, e) for _, s, e in rows] == [(0, -1), (0, 0), (0, 1), (1, -1), (1, 0), (2, -1), (2, 0)]
    paints(side)
    header = rows[0][0]
    side.mouseReleaseEvent(type("E", (), {"position": lambda self: header.center()})())  # collapse «Apps»
    assert len(side.layout_rows()) == 5
    blender_free = side.layout_rows()[2][0]  # «Reloj» now
    side.mouseReleaseEvent(type("E", (), {"position": lambda self: blender_free.center()})())
    assert log == ["Reloj"]


@pytest.mark.parametrize("style_id", ["cristal", "retro", "neon", "papel"])
def test_every_shape_paints_in_any_style(app, style_id):
    theme = resolve(STYLES[style_id], Palette())
    for cls in nav.NAVIGATORS.values():
        shape = cls(theme)
        shape.open_menu(sample([]), QPoint(200, 200))
        paints(shape)
        shape.close()


# ------------------------------------------------------------------ the app
class StackDesktop(NoDesktop):
    available = True

    def __init__(self):
        self.bottom, self.top = [], []

    def send_to_bottom(self, hwnd):
        self.bottom.append(hwnd)

    def set_topmost(self, hwnd, enabled):
        if enabled:
            self.top.append(hwnd)


@pytest.fixture
def lienzo(app, monkeypatch, tmp_path):
    monkeypatch.setattr(dock_module, "special_folder", lambda name: tmp_path / "vacio")
    image = QImage(1920, 1080, QImage.Format_ARGB32_Premultiplied)
    image.fill(QColor(30, 30, 60))
    made = Lienzo(app, Config(), save=lambda c: None, area=AREA, screen_rect=QRect(0, 0, 1920, 1080), grab=lambda: image,
                  window_rects=lambda: [], tray=False, desktop=StackDesktop())  # fmt: skip
    yield made
    made._retry_timer.stop()
    made._save_timer.stop()
    made._corner_timer.stop()
    for shape in made.navigators.values():
        shape.close()
    if made.panel is not None:
        made.panel.close()
    try:
        app.aboutToQuit.disconnect(made.shutdown)
    except (RuntimeError, TypeError):
        pass
    for widget in made.widgets.values():
        for timer_name in ("_poll", "_timer", "_ticker"):
            if hasattr(widget, timer_name):
                getattr(widget, timer_name).stop()
        widget.close()


def test_menu_sections_do_things(lienzo):
    sections = {s.key: s for s in lienzo.menu_sections()}
    assert list(sections) == ["apps", "carpetas", "widgets", "estilo", "lienzo", "sistema"]
    clock = next(e for e in sections["widgets"].entries if e.name == "Reloj y fecha")
    assert clock.checked is True
    clock.run()
    assert not lienzo.config.widget("reloj").visible
    neon = next(e for e in sections["estilo"].entries if e.name == "Neón")
    neon.run()
    assert lienzo.config.style == "neon"
    assert all(e.confirm for e in sections["sistema"].entries if e.name in ("Apagar", "Reiniciar", "Suspender"))
    assert "Dock" not in [e.name for e in sections["widgets"].entries]


def test_menu_shape_setting(lienzo, tmp_path):
    for key in NAV_STYLES:
        lienzo.set_nav_style(key)
        lienzo.toggle_menu(QPoint(500, 500))
        assert isinstance(lienzo.navigator(), nav.NAVIGATORS[key]) and lienzo.navigator().isVisible()
        lienzo.toggle_menu()
        assert not lienzo.navigator().isVisible()
    lienzo.open_panel("sistema")
    box = lienzo.panel.nav_box
    box.setCurrentIndex(box.findData("sao"))
    assert lienzo.config.nav_style == "sao" and "Sword Art Online" in lienzo.panel.nav_note.text()
    path = tmp_path / "c.json"
    save_config(Config(nav_style="paleta", hot_corner="arriba-derecha"), path)
    loaded = load_config(path)
    assert (loaded.nav_style, loaded.hot_corner) == ("paleta", "arriba-derecha")
    path.write_text('{"nav_style": "holograma", "hot_corner": "centro"}', encoding="utf-8")
    assert (load_config(path).nav_style, load_config(path).hot_corner) == ("rueda", "ninguna")


def test_hot_corner_opens_the_menu(lienzo):
    lienzo.set_hot_corner("arriba-izquierda")
    assert lienzo._corner_timer.isActive()
    screen = QApplication.primaryScreen().geometry()
    corner = screen.topLeft()
    lienzo._check_corner(corner)
    assert not lienzo.navigator().isVisible()  # a moment there first
    lienzo._check_corner(corner)
    assert lienzo.navigator().isVisible()
    lienzo.navigator().close()
    lienzo._check_corner(corner + QPoint(300, 300))
    assert lienzo._corner_ticks == 0
    lienzo.set_hot_corner("ninguna")
    assert not lienzo._corner_timer.isActive()


def test_the_desktop_window_stays_above_the_widgets(lienzo):
    api = lienzo.layer.api
    desk = lienzo.widgets["escritorio"]
    api.bottom.clear()
    desk.sank.emit()
    QTest.qWait(10)
    others = {int(w.winId()) for k, w in lienzo.widgets.items() if k not in ("escritorio", "dock")}
    assert set(api.bottom) == others and int(desk.winId()) not in api.bottom
    lienzo.layer.raised = True  # «show desktop»: all on top, the desktop window first
    lienzo.keep_desktop_on_top()
    assert api.top[-1] == int(desk.winId())
    lienzo.layer.raised = False


def test_thin_widgets_fill_their_window(app):
    theme = resolve(STYLES["brutalista"], Palette())
    image = QImage(300, 60, QImage.Format_ARGB32_Premultiplied)
    painter = QPainter(image)
    inset = paint_panel(painter, QRectF(0, 0, 300, 60), theme, 20)
    full = paint_panel(painter, QRectF(0, 0, 300, 60), theme, 20, outside=False)
    painter.end()
    assert inset.height() < 54 and full.height() >= 58  # the bar does not give room to the hard shadow
    assert dock_module.DockWidget.room_for_effects is False
