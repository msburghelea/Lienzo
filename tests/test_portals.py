from pathlib import Path

import pytest
from PySide6.QtCore import QMimeData, QPoint, QRect, Qt, QUrl
from PySide6.QtGui import QColor, QDropEvent, QImage
from PySide6.QtTest import QTest

from lienzo.app import Lienzo
from lienzo.core.config import Config, WidgetConfig, load_config, save_config
from lienzo.core.geometry import PORTAL_MIN, open_rect
from lienzo.core.layouts import KINDS, PORTAL, SIZES, ensure_all_kinds, portal_spot
from lienzo.core.listing import drop_into, filter_entries, human_size, list_folder
from lienzo.ui import desktop_popup as popup_module
from lienzo.ui.desktop_popup import DesktopPopup
from lienzo.ui.widgets import dock as dock_module
from lienzo.ui.widgets.portal import DEFAULT_OPEN, PortalWidget

AREA = (0, 0, 1920, 1032)


@pytest.fixture
def make_files(tmp_path):
    def _make(*names: str, root: Path | None = None) -> Path:
        base = root or tmp_path / "carpeta"
        base.mkdir(parents=True, exist_ok=True)
        for name in names:
            path = base / name
            path.parent.mkdir(parents=True, exist_ok=True)
            if not name.endswith("/"):
                path.write_text(f"contenido de {name}", encoding="utf-8")
        return base

    return _make


def names(entries):
    return [e.name for e in entries]


# ----------------------------------------------------------------- listing
def test_folders_first_then_files_alphabetically(make_files):
    root = make_files("b.txt", "A.pdf", "zeta/x.txt", "alfa/y.txt")
    assert names(list_folder(root)) == ["alfa", "zeta", "A.pdf", "b.txt"]


def test_hidden_and_system_files_are_skipped(make_files):
    root = make_files(".oculto", "desktop.ini", "visible.txt")
    assert names(list_folder(root)) == ["visible.txt"]
    assert len(list_folder(root, show_hidden=True)) == 3


def test_search_ignores_case_accents_and_word_order(make_files):
    entries = list_folder(make_files("Canción ensayo.mp3", "Tema 1 - Redes.pdf", "foto.jpg"))
    assert names(filter_entries(entries, "cancion")) == ["Canción ensayo.mp3"]
    assert names(filter_entries(entries, "redes tema")) == ["Tema 1 - Redes.pdf"]
    assert len(filter_entries(entries, "   ")) == 3


def test_drop_moves_files_without_overwriting(make_files, tmp_path):
    source = make_files("foto.jpg", "doc.pdf", root=tmp_path / "origen")
    target = make_files("foto.jpg", root=tmp_path / "destino")
    done, failed = drop_into([source / "foto.jpg", source / "doc.pdf"], target)
    assert not failed and sorted(p.name for p in done) == ["doc.pdf", "foto (1).jpg"]
    assert not (source / "foto.jpg").exists()
    assert (target / "foto.jpg").read_text(encoding="utf-8") == "contenido de foto.jpg"


def test_drop_rejects_a_folder_into_itself_and_ignores_same_folder(make_files):
    root = make_files("caja/dentro/a.txt", "a.txt")
    done, failed = drop_into([root / "caja"], root / "caja" / "dentro")
    assert done == [] and "sí misma" in failed[0][1]
    assert drop_into([root / "a.txt"], root) == ([], [])
    assert human_size(512) == "512 B" and human_size(1536) == "1,5 KB"


# ---------------------------------------------------------------- geometry
def test_portal_opens_right_and_down_or_left_and_up_near_edges():
    assert open_rect((100, 100, 250, 64), (440, 360), AREA) == (100, 100, 440, 360)
    x, y, w, h = open_rect((1700, 960, 250, 64), (440, 360), AREA)
    assert (x + w, y + h) <= (1920, 1032) and x < 1700 and y < 960
    assert open_rect((0, 0, 250, 64), (50, 50), AREA)[2:] == PORTAL_MIN
    assert open_rect((0, 0, 250, 64), (5000, 5000), AREA)[2:] == (1904, 1016)


def test_new_portals_go_down_the_left_side():
    spots = [portal_spot(i, AREA) for i in range(3)]
    assert spots[0] == (32, 32) and spots[1][0] == 32 and spots[1][1] > spots[0][1] + SIZES[PORTAL][1]
    far = portal_spot(40, (0, 0, 1366, 728))  # more than fit in one column: the next column
    assert far[0] > 32 and far[1] + SIZES[PORTAL][1] <= 728


def test_portals_survive_an_old_config_check():
    portal = WidgetConfig("portal-1", PORTAL, 32, 32, options={"folder": "C:/x"})
    merged = ensure_all_kinds([portal], AREA)
    assert merged[0] is portal and {w.kind for w in merged} == {PORTAL, *KINDS}


# ------------------------------------------------------------------ widget
@pytest.fixture
def portal(app, theme, make_files):
    root = make_files("a.txt", "b.jpg", "sub/c.txt")
    made = []

    def _make(folder=root, x=100, y=100, options=None):
        cfg = WidgetConfig("portal-1", PORTAL, x, y, options=options or {"folder": str(folder)})
        widget = PortalWidget(cfg, theme, None, AREA)
        widget.show()
        made.append(widget)
        return widget

    yield _make
    for widget in made:
        widget.close()


def test_portal_tile_shows_the_folder(portal, make_files):
    widget = portal()
    assert widget.name.text() == "carpeta" and widget.detail.text() == "3 elementos"
    assert (widget.width(), widget.height()) == SIZES[PORTAL]
    assert not widget.is_open and widget.view.isHidden()


def test_portal_opens_and_closes_with_an_animation(portal):
    widget = portal()
    closed = widget.geometry()
    widget.open()
    assert widget.is_open and widget.animating  # it grows, it does not jump
    widget.finish_animation()
    assert not widget.animating and widget.geometry() == QRect(100, 100, *DEFAULT_OPEN)
    assert widget.view.items.count() == 3 and widget.view.items.item(0).text() == "sub"
    assert widget.chevron.text() == "▴" and not widget.grip.isHidden()
    widget.close_portal()
    widget.finish_animation()
    assert not widget.is_open and widget.geometry() == closed and widget.view.isHidden()


def test_portal_near_the_corner_opens_inwards(portal):
    widget = portal(x=1640, y=960)
    widget.open()
    widget.finish_animation()
    geometry = widget.geometry()
    assert geometry.right() < 1920 and geometry.bottom() < 1032 and geometry.width() == DEFAULT_OPEN[0]


def test_clicking_the_tile_toggles(portal):
    widget = portal()
    QTest.mouseClick(widget, Qt.LeftButton, Qt.NoModifier, QPoint(60, 30))
    assert widget.is_open
    widget.finish_animation()
    QTest.mouseClick(widget, Qt.LeftButton, Qt.NoModifier, QPoint(60, 30))
    assert not widget.is_open


def test_navigate_and_search_inside(portal, make_files):
    widget = portal()
    root = widget.folder
    widget.open()
    widget.finish_animation()
    widget.view._activate(widget.view.items.item(0))  # double click on "sub"
    assert widget.view.current == root / "sub" and not widget.view.back.isHidden()
    widget.view.go_back()
    widget.view.search.setText("JPG")
    assert [widget.view.items.item(i).text() for i in range(widget.view.items.count())] == ["b.jpg"]


def test_missing_folder_does_not_open(portal, tmp_path):
    widget = portal(folder=tmp_path / "no-existe")
    widget.open()
    assert not widget.is_open and widget.detail.text() == "Carpeta no encontrada"


def test_edit_mode_closes_it_and_moves_it_closed(portal):
    widget = portal()
    widget.open()
    widget.finish_animation()
    widget.set_edit_mode(True)
    assert not widget.is_open and widget.geometry() == widget.tile_rect() and widget.edit_mode
    widget.open()
    assert not widget.is_open  # not while arranging
    widget.drop_at(600, 300)
    assert (widget.cfg.x, widget.cfg.y) == (600, 304)  # snapped to the grid


def test_resizing_an_open_portal_is_remembered(portal):
    widget = portal()
    saved = []
    widget.moved.connect(lambda: saved.append(1))
    widget.open()
    widget.finish_animation()
    widget.resize(520, 400)
    assert widget.cfg.options["width"] == 520 and widget.cfg.options["height"] == 400 and saved
    widget.close_portal(animate=False)
    widget.open()
    widget.finish_animation()
    assert (widget.width(), widget.height()) == (520, 400)


def test_files_dropped_on_the_closed_tile_go_in(portal, make_files, tmp_path):
    widget = portal()
    outside = make_files("nuevo.pdf", root=tmp_path / "fuera")
    messages = []
    widget.message.connect(messages.append)
    mime = QMimeData()
    mime.setUrls([QUrl.fromLocalFile(str(outside / "nuevo.pdf"))])
    widget.dropEvent(QDropEvent(QPoint(10, 10), Qt.CopyAction, mime, Qt.LeftButton, Qt.NoModifier))
    assert (widget.folder / "nuevo.pdf").exists() and widget.detail.text() == "4 elementos"
    assert messages == ["1 elemento en carpeta"]


def test_changing_and_removing_from_the_tile_menu(portal, make_files, tmp_path):
    widget = portal()
    other = make_files("x.txt", root=tmp_path / "otra")
    widget.set_folder(str(other))
    assert widget.name.text() == "otra" and widget.detail.text() == "1 elemento"
    asked = []
    widget.remove_requested.connect(asked.append)
    menu = widget.tile_menu()
    next(a for a in menu.actions() if a.text() == "Quitar este portal").trigger()
    assert asked == [widget]


# ------------------------------------------------------------------- app
@pytest.fixture
def make(app, monkeypatch, tmp_path):
    monkeypatch.setattr(dock_module, "special_folder", lambda name: tmp_path / "vacio")
    created = []

    def _make(config=None):
        image = QImage(1920, 1080, QImage.Format_ARGB32_Premultiplied)
        image.fill(QColor(30, 30, 60))
        saved = []
        lienzo = Lienzo(app, config if config is not None else Config(), save=lambda c: saved.append(c.to_dict()),
                        area=AREA, screen_rect=QRect(0, 0, 1920, 1080), grab=lambda: image,
                        window_rects=lambda: [], tray=False)  # fmt: skip
        lienzo.saved = saved
        created.append(lienzo)
        return lienzo

    yield _make
    for lienzo in created:
        lienzo._retry_timer.stop()
        lienzo._save_timer.stop()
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


def test_app_adds_moves_and_removes_portals(make, make_files):
    lienzo = make()
    root = make_files("a.txt")
    first = lienzo.add_portal(str(root))
    second = lienzo.add_portal(str(root))
    assert isinstance(first, PortalWidget) and first.cfg.id == "portal-1" and second.cfg.id == "portal-2"
    desktop = lienzo.widgets["escritorio"]
    assert (first.x(), first.y()) == (desktop.x() + desktop.width() + 20, 32)  # beside the desktop window
    assert second.x() == first.x() and second.y() > first.y()
    lienzo.save_now()
    assert [w["kind"] for w in lienzo.saved[-1]["widgets"]].count(PORTAL) == 2

    lienzo.set_edit_mode(True)
    first.hide_requested.emit(first)  # the × of edit mode removes a portal
    assert "portal-1" not in lienzo.widgets and lienzo.config.widget("portal-1") is None
    second.remove_requested.emit(second)
    assert lienzo.portals() == []
    third = lienzo.add_portal(str(root))
    assert third.cfg.id == "portal-1"  # ids are reused once free
    assert lienzo.add_portal("") is None


def test_portals_come_back_after_a_restart(make, make_files, tmp_path):
    root = make_files("a.txt")
    path = tmp_path / "config.json"
    first = make()
    first.add_portal(str(root))
    first.widgets["portal-1"].drop_at(400, 300)
    save_config(first.config, path)
    second = make(load_config(path))
    widget = second.widgets["portal-1"]
    assert isinstance(widget, PortalWidget) and widget.folder == root and (widget.x(), widget.y()) == (400, 304)


def test_portals_in_the_control_panel(make, make_files):
    lienzo = make()
    lienzo.open_panel()
    panel = lienzo.panel
    assert panel.portal_buttons == {}
    root = make_files("a.txt")
    lienzo.add_portal(str(root))
    assert list(panel.portal_buttons) == ["portal-1"]
    panel.portal_buttons["portal-1"].click()
    assert lienzo.portals() == [] and panel.portal_buttons == {}
    panel.restyle()  # the labels of removed rows are forgotten, not repainted


def test_portal_from_the_desktop_in_mini(app, theme, tmp_path, monkeypatch, make):
    desktop = tmp_path / "Escritorio"
    (desktop / "Alpine").mkdir(parents=True)
    (desktop / "nota.txt").write_text("x")
    monkeypatch.setattr(popup_module, "special_folder", lambda name: desktop if name == "desktop" else tmp_path / "nada")
    popup = DesktopPopup(theme)
    popup.reload()
    asked = []
    popup.portal_requested.connect(asked.append)
    folder_menu = popup.item_menu(popup.items.item(0))
    file_menu = popup.item_menu(popup.items.item(1))
    assert [a.text() for a in file_menu.actions()] == ["Abrir"]
    next(a for a in folder_menu.actions() if "portal" in a.text()).trigger()
    assert asked == [str(desktop / "Alpine")]

    lienzo = make()
    lienzo.widgets["dock"].portal_requested.emit(str(desktop / "Alpine"))
    assert lienzo.portals()[0].options["folder"] == str(desktop / "Alpine")
