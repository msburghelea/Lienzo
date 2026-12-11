import json

import pytest
from PySide6.QtCore import QRect
from PySide6.QtGui import QColor, QImage
from PySide6.QtWidgets import QMessageBox

from lienzo.app import Lienzo
from lienzo.core.config import Config, WidgetConfig, load_config, save_config
from lienzo.core.layouts import CLOCK, DESKTOP, DOCK, NOTES, SYSTEM
from lienzo.core.style import (
    BARE,
    BENTO,
    CLARO,
    CRISTAL,
    CUSTOM_PREFIX,
    DISPLAY_FONTS,
    GLASS,
    SOLID,
    derive_style,
    edit_style,
    get_style,
    style_from_dict,
    style_to_dict,
)
from lienzo.ui import control_panel as panel_module
from lienzo.ui.widgets import dock as dock_module
from lienzo.ui.widgets.desktop_window import DesktopWindow

AREA = (0, 0, 1920, 1032)


# --------------------------------------------------------------- the data
def test_style_round_trip_and_corrections():
    mine = derive_style(BENTO, "propio-1", "Mi bento")
    assert style_from_dict(style_to_dict(mine)) == mine
    odd = style_from_dict({"name": "  Raro  ", "id": "propio-7", "surface": "plasma", "radius": 400, "panel_alpha": "mucho",
                           "dim_alpha": 0.1, "display_font": "Comic", "tiles": True, "light": "sí"})  # fmt: skip
    assert odd.name == "Raro" and odd.surface == GLASS and odd.radius == 40 and odd.panel_alpha == CRISTAL.panel_alpha
    assert odd.dim_alpha == 0.45 and odd.display_fonts == DISPLAY_FONTS["Space Grotesk"]
    assert not odd.tiles and not odd.light  # tiles only make sense on solid; "sí" is not True
    assert style_from_dict({"name": ""}) is None and style_from_dict("estilo") is None
    assert style_from_dict({"name": "x", "id": "cristal"}).id.startswith(CUSTOM_PREFIX)  # never takes a built-in id


def test_edit_style_keeps_the_id_and_checks_values():
    mine = derive_style(CRISTAL, "propio-2", "Mío")
    changed = edit_style(mine, radius=8, display_font="Bahnschrift", surface=SOLID, tiles=True)
    assert changed.id == "propio-2" and changed.radius == 8 and changed.display_fonts == DISPLAY_FONTS["Bahnschrift"]
    assert changed.surface == SOLID and changed.tiles
    assert edit_style(mine, radius=-5).radius == 0


def test_get_style_looks_in_the_users_styles_first():
    mine = derive_style(CLARO, "propio-1", "Claro mío")
    assert get_style("propio-1", {"propio-1": mine}) is mine
    assert get_style("propio-1") is CRISTAL and get_style("bento") is BENTO


def test_config_keeps_own_styles_and_drops_broken_ones(tmp_path):
    path = tmp_path / "config.json"
    mine = derive_style(BENTO, "propio-1", "Mi bento")
    save_config(Config(style="propio-1", custom_styles=[mine]), path)
    loaded = load_config(path)
    assert loaded.custom_styles == [mine] and loaded.style == "propio-1"
    data = json.loads(path.read_text(encoding="utf-8"))
    data["custom_styles"].append({"nombre": "roto"})
    data["custom_styles"].append(dict(data["custom_styles"][0]))  # duplicated id
    data["style"] = "propio-9"
    path.write_text(json.dumps(data), encoding="utf-8")
    loaded = load_config(path)
    assert [s.id for s in loaded.custom_styles] == ["propio-1"] and loaded.style == "cristal"


# ------------------------------------------------------------------ the app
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


def test_one_widget_can_have_its_own_style(make):
    lienzo = make()
    lienzo.set_widget_style(CLOCK, "bento")
    clock, system = lienzo.widgets[CLOCK], lienzo.widgets[SYSTEM]
    assert clock.theme.style is BENTO and clock.theme.panel == lienzo.theme.accent  # its accent tile
    assert system.theme.style is CRISTAL
    lienzo.set_style("claro")  # the rest change, the clock keeps its own
    assert lienzo.widgets[SYSTEM].theme.style is CLARO and lienzo.widgets[CLOCK].theme.style is BENTO
    lienzo.set_style("bento")  # same as its own: nothing special any more
    assert lienzo.widget_style(lienzo.config.widget(CLOCK)) is None
    lienzo.set_widget_style(CLOCK, None)
    assert "style" not in lienzo.config.widget(CLOCK).options
    lienzo.set_widget_style(CLOCK, "no-existe")
    assert "style" not in lienzo.config.widget(CLOCK).options


def test_right_click_in_edit_mode_offers_the_widget_style(make):
    lienzo = make()
    lienzo.set_edit_mode(True)
    menu = lienzo.widget_style_menu(NOTES)
    texts = [a.text() for a in menu.actions() if not a.isSeparator()]
    assert texts[0].startswith("Estilo de: Notas") and "Como el resto" in texts and "Bento sólido" in texts
    next(a for a in menu.actions() if a.text() == "Tipográfico (sin panel)").trigger()
    assert lienzo.config.widget(NOTES).options["style"] == "tipografico"


def test_create_edit_use_and_delete_an_own_style(make):
    lienzo = make()
    style_id = lienzo.new_style("bento")
    assert style_id == "propio-1" and lienzo.style(style_id).name == "Mi estilo 1"
    assert lienzo.style(style_id).surface == SOLID
    lienzo.set_style(style_id)
    lienzo.update_style(style_id, radius=6, name="Cuadrado")
    assert lienzo.theme.style.radius == 6 and lienzo.widgets[SYSTEM].corner_radius() == 6  # live
    assert lienzo._style_actions[style_id].text() == "Cuadrado" and lienzo._style_actions[style_id].isChecked()
    lienzo.set_widget_style(NOTES, style_id)
    second = lienzo.new_style()
    assert second == "propio-2" and lienzo.style(second).radius == 6  # starts from the one in use
    lienzo.delete_style(style_id)
    assert lienzo.config.style == "cristal" and "style" not in lienzo.config.widget(NOTES).options
    assert style_id not in lienzo._style_actions
    lienzo.update_style("propio-99", radius=1)  # unknown: nothing happens


def test_export_and_import_a_style(make, tmp_path):
    lienzo = make()
    style_id = lienzo.new_style("claro", name="Para compartir")
    lienzo.update_style(style_id, radius=12)
    path = tmp_path / "estilo.json"
    assert lienzo.export_style(style_id, str(path))
    data = json.loads(path.read_text(encoding="utf-8"))
    assert data["formato"] == "lienzo-estilo" and data["name"] == "Para compartir" and data["radius"] == 12

    other = make()
    imported = other.import_style(str(path))
    assert other.style(imported).radius == 12 and other.style(imported).light
    again = other.import_style(str(path))
    assert other.style(again).name == "Para compartir (importado)" and again != imported

    path.write_text('{"formato": "otra-cosa", "name": "x"}', encoding="utf-8")
    assert other.import_style(str(path)) is None
    path.write_text("no es json", encoding="utf-8")
    assert other.import_style(str(path)) is None
    assert other.import_style(str(tmp_path / "no-existe.json")) is None
    assert lienzo.export_style("cristal", str(tmp_path / "base.json"))  # built-in styles can be shared too


# ---------------------------------------------------------------- the panel
def test_editor_page_creates_and_edits_live(make, monkeypatch):
    lienzo = make()
    lienzo.open_panel("estilos")
    panel = lienzo.panel
    assert not panel.editor_empty.isHidden() and panel.editor.isHidden()
    panel._new_style()
    assert not panel.editor.isHidden() and panel.editing_id == "propio-1"
    assert "propio-1" in panel.style_cards  # its card is offered with the others
    panel.editor_sliders["radius"][0].setValue(4)
    assert lienzo.style("propio-1").radius == 4 and panel.editor_sliders["radius"][1].text() == "4 px"
    panel.surface_box.setCurrentIndex(2)  # sin panel
    assert lienzo.style("propio-1").surface == BARE and not panel.editor_sliders["panel_alpha"][0].isEnabled()
    panel.bold_switch.click()
    assert lienzo.style("propio-1").display_bold
    panel.name_edit.setText("Noche")
    panel.name_edit.editingFinished.emit()
    assert lienzo.style("propio-1").name == "Noche" and panel.editing_box.currentText() == "Noche"
    panel.use_button.click()
    assert lienzo.config.style == "propio-1" and panel.use_button.text() == "En uso"
    assert panel.style_cards["propio-1"].isChecked()

    monkeypatch.setattr(panel_module.QMessageBox, "question", lambda *a, **k: QMessageBox.Yes)
    panel._delete_style()
    assert lienzo.config.custom_styles == [] and panel.editor.isHidden() and "propio-1" not in panel.style_cards


def test_per_widget_boxes_in_the_panel(make):
    lienzo = make()
    lienzo.open_panel("apariencia")
    panel = lienzo.panel
    assert set(panel.widget_style_boxes) >= {CLOCK, SYSTEM, NOTES, DOCK, DESKTOP}
    box = panel.widget_style_boxes[SYSTEM]
    box.setCurrentIndex(box.findData("bento"))
    assert lienzo.config.widget(SYSTEM).options["style"] == "bento"
    lienzo.set_widget_style(SYSTEM, None)
    assert panel.widget_style_boxes[SYSTEM].currentIndex() == 0


# --------------------------------------------------------- the desktop window
@pytest.fixture
def desktop_folders(tmp_path, monkeypatch):
    mine, public = tmp_path / "Escritorio", tmp_path / "Publico"
    (mine / "Alpine").mkdir(parents=True)
    (mine / "notas.txt").write_text("x")
    public.mkdir()
    (public / "Steam.lnk").write_text("x")
    (public / "notas.txt").write_text("repetido")
    from lienzo.ui.widgets import desktop_window as module

    monkeypatch.setattr(module, "special_folder", lambda name: mine if name == "desktop" else public)
    return mine, public


def test_desktop_window_shows_both_desktops(app, theme, desktop_folders):
    mine, public = desktop_folders
    window = DesktopWindow(WidgetConfig(DESKTOP, DESKTOP, 32, 32), theme, None, AREA)
    names = [window.view.items.item(i).text() for i in range(window.view.items.count())]
    assert names == ["Alpine", "notas.txt", "Steam"]  # folders first, no duplicates, shortcuts without .lnk
    window.view._activate(window.view.items.item(0))
    assert window.view.current == mine / "Alpine"
    window.view.go_back()
    assert window.view.items.count() == 3
    menu = window.view.context_menu(window.view.items.item(0))
    asked = []
    window.portal_requested.connect(asked.append)
    next(a for a in menu.actions() if "portal" in a.text()).trigger()
    assert asked == [str(mine / "Alpine")]
    window.close()


def test_desktop_window_remembers_its_size(app, theme, desktop_folders):
    cfg = WidgetConfig(DESKTOP, DESKTOP, 32, 32)
    window = DesktopWindow(cfg, theme, None, AREA)
    window.show()
    saved = []
    window.moved.connect(lambda: saved.append(1))
    assert (window.width(), window.height()) == (600, 440)
    window.resize(700, 500)
    assert cfg.options["width"] == 700 and cfg.options["height"] == 500 and saved
    again = DesktopWindow(cfg, theme, None, AREA)
    assert (again.width(), again.height()) == (700, 500)
    window.set_edit_mode(True)
    assert window.grip.isHidden()
    window.close()
    again.close()


def test_bar_button_opens_and_closes_the_desktop_window(make, desktop_folders):
    lienzo = make()
    dock = lienzo.widgets[DOCK]
    assert lienzo.widgets[DESKTOP].isVisible()
    dock.desktop_button.clicked.emit()
    assert DESKTOP not in lienzo.widgets and not lienzo.config.widget(DESKTOP).visible
    dock.desktop_button.clicked.emit()
    assert lienzo.widgets[DESKTOP].isVisible()


def test_desktop_window_portal_request_reaches_the_app(make, desktop_folders):
    mine, _ = desktop_folders
    lienzo = make()
    lienzo.widgets[DESKTOP].portal_requested.emit(str(mine / "Alpine"))
    assert lienzo.portals()[0].options["folder"] == str(mine / "Alpine")
