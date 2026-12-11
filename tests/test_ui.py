from datetime import datetime

import pytest
from PySide6.QtCore import QMimeData, QPoint, QRect, QRectF, Qt, QUrl
from PySide6.QtGui import QColor, QDropEvent, QImage, QPainter
from PySide6.QtTest import QTest

from lienzo.core.config import WidgetConfig, notes_path
from lienzo.core.geometry import EDGE_MARGIN
from lienzo.core.layouts import CLOCK, DOCK, NOTES, SIZES, SYSTEM
from lienzo.core.palette import Palette
from lienzo.core.style import CRISTAL, resolve
from lienzo.core.sysinfo import Snapshot
from lienzo.ui.backdrop import Backdrop, blur, sample
from lienzo.ui.icons import initials_pixmap, pixmap_for, tile_color
from lienzo.ui.menu import check_image, stylesheet
from lienzo.ui.widgets import dock as dock_module
from lienzo.ui.widgets.clock import ClockWidget
from lienzo.ui.widgets.dock import MAX_ITEMS, DockWidget, Metrics
from lienzo.ui.widgets.notes import NotesWidget
from lienzo.ui.widgets.system import SystemWidget

AREA = (0, 0, 1920, 1032)


def solid(color, width=400, height=200):
    image = QImage(width, height, QImage.Format_ARGB32_Premultiplied)
    image.fill(QColor(*color))
    return image


def rendered(widget) -> QImage:
    image = QImage(widget.size(), QImage.Format_ARGB32_Premultiplied)
    image.fill(Qt.transparent)
    painter = QPainter(image)
    widget.render(painter, QPoint(0, 0))
    painter.end()
    return image


# ----------------------------------------------------------------- backdrop
def test_blur_keeps_proportions_and_solid_edges(app):
    image = solid((200, 40, 40), 800, 400)
    small = blur(image)
    assert (small.width(), small.height()) == (200, 100)
    for point in ((0, 0), (199, 99), (100, 50), (0, 99)):
        color = small.pixelColor(*point)
        assert color.alpha() == 255
        assert abs(color.red() - 200) <= 6 and color.green() <= 45  # the blur loses a little precision


def test_blur_really_mixes_neighbours(app):
    image = solid((0, 0, 0), 800, 400)
    painter = QPainter(image)
    painter.fillRect(QRect(400, 0, 400, 400), QColor(255, 255, 255))
    painter.end()
    small = blur(image)
    assert 60 < small.pixelColor(100, 50).red() < 200  # the hard edge is now a gradient
    assert small.pixelColor(20, 50).red() < 30 and small.pixelColor(180, 50).red() > 225


def test_sample_skips_covered_zones(app):
    image = solid((10, 200, 30), 960, 540)
    painter = QPainter(image)
    painter.fillRect(QRect(0, 0, 480, 540), QColor(255, 0, 0))  # a red "window" on the left half
    painter.end()
    everything, hidden = sample(image)
    assert hidden == 0 and (255, 0, 0) in everything
    visible, hidden = sample(image, [(0, 0, 480, 540)])
    assert hidden == pytest.approx(0.5)
    assert set(visible) == {(10, 200, 30)}
    assert sample(image, [(0, 0, 960, 540)]) == ([], 1.0)
    assert sample(QImage()) == ([], 1.0)


def test_backdrop_paints_the_piece_under_the_widget(app):
    # left half red, right half blue, on a "screen" of 800x400 logical pixels (picture at half size)
    picture = solid((255, 0, 0), 400, 200)
    painter = QPainter(picture)
    painter.fillRect(QRect(200, 0, 200, 200), QColor(0, 0, 255))
    painter.end()
    backdrop = Backdrop(picture, QRect(0, 0, 800, 400))
    out = solid((0, 0, 0), 100, 100)
    painter = QPainter(out)
    backdrop.paint(painter, QRectF(0, 0, 100, 100), QRect(600, 100, 100, 100))
    painter.end()
    assert out.pixelColor(50, 50) == QColor(0, 0, 255)
    assert backdrop.covers(QRect(600, 100, 100, 100))
    assert not backdrop.covers(QRect(900, 100, 100, 100))  # on another monitor


# -------------------------------------------------------------------- panel
def test_widget_paints_rounded_glass(app, theme):
    widget = ClockWidget(WidgetConfig(CLOCK, CLOCK, 100, 100), theme, None, AREA)
    image = rendered(widget)
    assert image.pixelColor(0, 0).alpha() == 0  # corner: fully transparent
    centre = image.pixelColor(widget.width() - 30, widget.height() - 12)
    assert 100 < centre.alpha() < 255  # glass: translucent, not opaque
    assert (widget.width(), widget.height()) == SIZES[CLOCK]
    assert (widget.x(), widget.y()) == (100, 100)


def test_glass_shows_the_blurred_desktop_only_when_blur_is_on(app):
    backdrop = Backdrop(solid((0, 255, 0)), QRect(0, 0, 1920, 1080))
    cfg = WidgetConfig(SYSTEM, SYSTEM, 300, 300)
    with_blur = SystemWidget(cfg, resolve(CRISTAL, Palette(), blurred=True), backdrop, AREA)
    inside = rendered(with_blur).pixelColor(160, 190)
    assert inside.alpha() == 255 and inside.green() > inside.red() + 40
    without = SystemWidget(cfg, resolve(CRISTAL, Palette(), blurred=False), backdrop, AREA)
    plain = rendered(without).pixelColor(160, 190)
    assert plain.alpha() < 255 and abs(plain.green() - plain.red()) < 30


def test_edit_mode_drag_snaps_and_saves(app, theme):
    cfg = WidgetConfig(SYSTEM, SYSTEM, 600, 400)
    widget = SystemWidget(cfg, theme, None, AREA)
    widget.show()
    moves = []
    widget.moved.connect(lambda: moves.append((cfg.x, cfg.y)))
    assert not widget.edit_mode
    widget.set_edit_mode(True)
    assert widget.edit_mode
    overlay = widget._overlay
    assert overlay.geometry() == widget.rect()

    start = QPoint(100, 100)
    QTest.mousePress(overlay, Qt.LeftButton, Qt.NoModifier, start)
    QTest.mouseMove(overlay, start + QPoint(40, 0))
    # the window follows the cursor, so the local position stays put while the window moves
    QTest.mouseRelease(overlay, Qt.LeftButton, Qt.NoModifier, start)
    assert len(moves) == 1
    assert cfg.x % 8 == 0 and cfg.y % 8 == 0
    assert (widget.x(), widget.y()) == (cfg.x, cfg.y)
    assert cfg.x != 600  # it did move
    widget.set_edit_mode(False)
    assert not widget.edit_mode
    widget.close()


def test_drop_near_the_edge_sticks_to_the_margin(app, theme):
    cfg = WidgetConfig(SYSTEM, SYSTEM, 0, 0)
    widget = SystemWidget(cfg, theme, None, AREA)
    widget.drop_at(1920 - 320 - EDGE_MARGIN + 6, 3000)
    assert cfg.x == 1920 - 320 - EDGE_MARGIN
    assert cfg.y == 1032 - SIZES[SYSTEM][1]


def test_close_button_asks_to_hide_and_a_click_elsewhere_does_nothing(app, theme):
    widget = NotesWidget(WidgetConfig(NOTES, NOTES, 50, 50), theme, None, AREA)
    widget.show()
    widget.set_edit_mode(True)
    asked, moved = [], []
    widget.hide_requested.connect(asked.append)
    widget.moved.connect(lambda: moved.append(1))
    QTest.mouseClick(widget._overlay, Qt.LeftButton, Qt.NoModifier, QPoint(150, 120))
    assert asked == [] and moved == []
    QTest.mouseClick(widget._overlay, Qt.LeftButton, Qt.NoModifier, widget._overlay._close_rect().center())
    assert asked == [widget]
    widget.close()


# -------------------------------------------------------------------- clock
def test_clock_shows_time_and_spanish_date(app, theme):
    widget = ClockWidget(WidgetConfig(CLOCK, CLOCK), theme, None, AREA)
    widget._now = lambda: datetime(2026, 12, 10, 21, 10, 59)
    widget.refresh()
    assert widget.time_label.text() == "21:10"
    assert widget.date_label.text() == "jueves, 10 de diciembre"
    widget._now = lambda: datetime(2026, 12, 11, 0, 0, 0)
    widget.refresh()
    assert widget.time_label.text() == "00:00"
    assert widget.date_label.text() == "viernes, 11 de diciembre"
    assert "Space Grotesk" in widget.time_label.font().families()
    # the widest time must fit inside the widget
    widget.time_label.setText("00:00")
    assert widget.time_label.sizeHint().width() <= widget.width() - 48


def test_clock_12_hours(app, theme):
    widget = ClockWidget(WidgetConfig(CLOCK, CLOCK, options={"12h": True}), theme, None, AREA)
    widget._now = lambda: datetime(2026, 12, 10, 21, 10)
    widget.refresh()
    assert widget.time_label.text() == "9:10"


# ------------------------------------------------------------------- system
def test_system_widget_shows_a_snapshot(app, theme):
    widget = SystemWidget(WidgetConfig(SYSTEM, SYSTEM), theme, None, AREA)
    gb = 1024**3
    widget.show_snapshot(Snapshot(37.4, 8 * gb, 16 * gb, 700 * gb, 931 * gb, "C:"))
    assert widget.values["cpu"].text() == "37 %"
    assert widget.values["ram"].text() == "8 GB de 16 GB"
    assert widget.values["disk"].text() == "231 GB libres"
    assert widget.names["disk"].text() == "Disco C:"
    assert widget.meters["ram"].value() == 50
    assert widget.meters["cpu"].value() == pytest.approx(37.4)
    widget.meters["cpu"].set_value(250)
    assert widget.meters["cpu"].value() == 100
    widget.meters["cpu"].set_value(40)  # a whole number must animate too (it used to break the bar)
    assert isinstance(widget.meters["cpu"].value(), float)
    QTest.qWait(60)
    assert widget.meters["cpu"]._shown != 37.4
    widget.show_snapshot(None)
    assert widget.values["cpu"].text() == "no disponible"
    # every row fits its text in the width available
    for key in widget.values:
        widget.values[key].setText("15,9 GB de 127,9 GB")
        assert widget.names[key].sizeHint().width() + widget.values[key].sizeHint().width() + 8 <= widget.width() - 48


# -------------------------------------------------------------------- notes
def test_notes_are_saved_and_loaded(app, theme, isolated_config):
    widget = NotesWidget(WidgetConfig(NOTES, NOTES), theme, None, AREA)
    assert widget.editor.toPlainText() == ""
    widget.editor.setPlainText("Comprar pan\nñ y acentos: áéíóú")
    assert widget._save_timer.isActive()  # debounced: not written on every key
    assert not notes_path().exists()
    widget.flush()
    assert notes_path().read_text(encoding="utf-8") == "Comprar pan\nñ y acentos: áéíóú"
    again = NotesWidget(WidgetConfig(NOTES, NOTES), theme, None, AREA)
    assert again.editor.toPlainText() == "Comprar pan\nñ y acentos: áéíóú"
    assert not again._save_timer.isActive()  # loading is not an edit


def test_notes_report_a_failed_save(app, theme, tmp_path):
    blocker = tmp_path / "archivo"
    blocker.write_text("soy un archivo, no una carpeta")
    widget = NotesWidget(WidgetConfig(NOTES, NOTES, options={"file": str(blocker / "notas.txt")}), theme, None, AREA)
    messages = []
    widget.message.connect(messages.append)
    widget.editor.setPlainText("algo")
    widget.flush()
    assert len(messages) == 1 and "guardar" in messages[0]


# --------------------------------------------------------------------- dock
def make_dock(theme, items, x=800, y=940):
    return DockWidget(WidgetConfig(DOCK, DOCK, x, y, options={"items": list(items)}), theme, None, AREA)


def test_dock_first_run_takes_the_desktop_shortcuts(app, theme, tmp_path, monkeypatch):
    desktop = tmp_path / "Desktop"
    desktop.mkdir()
    for name in ("Steam.lnk", "Brave.lnk", "leeme.txt"):
        (desktop / name).write_text("x")
    monkeypatch.setattr(dock_module, "special_folder", lambda name: desktop if name == "desktop" else tmp_path / "nada")
    cfg = WidgetConfig(DOCK, DOCK, 800, 940)
    dock = DockWidget(cfg, theme, None, AREA)
    assert [b.name for b in dock.buttons] == ["Brave", "Steam"]
    assert cfg.options["items"] == [str(desktop / "Brave.lnk"), str(desktop / "Steam.lnk")]
    assert dock.hint.isHidden()


def test_empty_dock_stays_empty_and_shows_the_hint(app, theme, monkeypatch):
    monkeypatch.setattr(dock_module, "special_folder", lambda name: pytest.fail("must not rescan the desktop"))
    dock = make_dock(theme, [])
    assert dock.buttons == [] and not dock.hint.isHidden()
    assert dock.width() >= SIZES[DOCK][0] and dock.height() == SIZES[DOCK][1]
    assert dock.hint.x() + dock.hint.width() <= dock.width()


def test_dock_grows_around_its_centre(app, theme):
    dock = make_dock(theme, ["a.lnk", "b.lnk"])
    centre = dock.x() + dock.width() // 2
    saved = []
    dock.moved.connect(lambda: saved.append(1))
    width_with_two = dock.width()
    assert dock.add_item("c.lnk")
    assert dock.width() == width_with_two + Metrics.floating().cell_w
    assert abs(dock.x() + dock.width() // 2 - centre) <= 1
    assert dock.cfg.x == dock.x()
    assert saved == [1]
    assert not dock.add_item("c.lnk")  # no duplicates
    dock.remove_item("a.lnk")
    assert dock.items == ["b.lnk", "c.lnk"] and len(dock.buttons) == 2
    assert abs(dock.x() + dock.width() // 2 - centre) <= 1


def test_dock_has_a_maximum(app, theme):
    dock = make_dock(theme, [f"app{i}.lnk" for i in range(MAX_ITEMS)])
    assert not dock.add_item("una-mas.lnk")
    assert len(dock.buttons) == MAX_ITEMS


def test_dock_accepts_dropped_files(app, theme, tmp_path):
    dock = make_dock(theme, [])
    target = tmp_path / "Juego.lnk"
    target.write_text("x")
    mime = QMimeData()
    mime.setUrls([QUrl.fromLocalFile(str(target)), QUrl("https://example.com")])
    event = QDropEvent(QPoint(10, 10), Qt.CopyAction, mime, Qt.LeftButton, Qt.NoModifier)
    dock.dropEvent(event)
    assert dock.items == [str(target)]
    assert dock.hint.isHidden()


def test_dock_click_launches_and_reports_failures(app, theme, monkeypatch):
    dock = make_dock(theme, ["C:/Apps/Brave.lnk", "C:/Apps/Rota.lnk"])
    dock.show()
    opened, messages = [], []

    def fake_launch(path):
        if "Rota" in path:
            raise FileNotFoundError(2, "No existe el archivo")
        opened.append(path)

    monkeypatch.setattr(dock_module, "launch", fake_launch)
    dock.message.connect(messages.append)
    QTest.mouseClick(dock.buttons[0], Qt.LeftButton)
    assert opened == ["C:/Apps/Brave.lnk"]
    QTest.mouseClick(dock.buttons[1], Qt.LeftButton)
    assert messages == ["No se ha podido abrir Rota: No existe el archivo"]
    # pressing and releasing outside cancels
    QTest.mousePress(dock.buttons[0], Qt.LeftButton)
    QTest.mouseRelease(dock.buttons[0], Qt.LeftButton, Qt.NoModifier, QPoint(-40, -40))
    assert opened == ["C:/Apps/Brave.lnk"]
    dock.close()


def test_dock_follows_theme_changes(app, theme):
    dock = make_dock(theme, ["Brave.lnk"])
    before = dock.buttons[0]._pixmap.toImage()
    other = resolve(CRISTAL, Palette().with_accent((80, 200, 255)))
    dock.set_theme(other, None)
    assert dock.buttons[0].theme is other
    assert dock.buttons[0]._pixmap.toImage().size() == before.size()


# ---------------------------------------------------------------- icons/menu
def test_initials_tile(app, theme):
    pixmap = initials_pixmap("League of Legends", theme, 64, 2.0)
    assert pixmap.width() == 128 and pixmap.devicePixelRatio() == 2.0
    image = pixmap.toImage()
    assert image.pixelColor(0, 0).alpha() == 0  # rounded corner
    assert image.pixelColor(64, 10).alpha() == 255
    assert tile_color("Brave", theme) == tile_color("brave", theme)
    assert tile_color("Brave", theme) != tile_color("Steam", theme)
    assert not pixmap_for("C:/no/existe/App.lnk", theme, 64).isNull()


def test_menu_stylesheet_uses_theme_colours(app, theme):
    sheet = stylesheet(theme)
    r, g, b = theme.accent
    assert f"rgba({r}, {g}, {b}, 1.000)" in sheet
    path = check_image(theme.text)
    assert path in sheet and "\\" not in path
    assert not QImage(path).isNull()
