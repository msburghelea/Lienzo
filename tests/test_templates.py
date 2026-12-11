"""Templates (ready-made desktops and the user's own) and the diagnostics page."""


import pytest
from PySide6.QtCore import QRect
from PySide6.QtGui import QColor, QImage
from PySide6.QtWidgets import QApplication

from lienzo.app import Lienzo
from lienzo.core import config as config_module
from lienzo.core import templates
from lienzo.core.config import Config, load_config, save_config
from lienzo.core.layouts import CATALOG, DESKTOP, KINDS, SIZES
from lienzo.core.navigation import NAV_STYLES
from lienzo.core.style import STYLES
from lienzo.ui.widgets import dock as dock_module

AREA = (0, 0, 1920, 1032)


def overlaps(a, b) -> bool:
    return QRect(*a).intersects(QRect(*b))


@pytest.mark.parametrize("template", templates.BUILTIN, ids=lambda t: t.id)
def test_builtin_templates_are_sound_and_fit(template):
    assert template.style in STYLES and template.nav_style in NAV_STYLES
    assert all(kind in (*KINDS, *CATALOG) for kind in template.widgets)
    places = templates.arrange(template.widgets, AREA)
    rects = [(x, y, *SIZES[k]) for k, (x, y) in places.items()]
    for index, a in enumerate(rects):
        assert QRect(*AREA).contains(QRect(*a)), (template.id, a)
        for b in rects[index + 1 :]:
            assert not overlaps(a, b), (template.id, a, b)


def test_arrange_details():
    places = templates.arrange((DESKTOP, "reloj", "notas"), AREA)
    assert places[DESKTOP] == (32, 32)
    assert places["reloj"][0] + SIZES["reloj"][0] == 1920 - 32  # against the right edge
    assert places["notas"][1] == 32 + SIZES["reloj"][1] + templates.GAP  # under it
    many = templates.arrange(("calendario", "fotos", "habitos", "lanzador", "mundial"), AREA)
    columns = {x + SIZES[k][0] for k, (x, _) in many.items()}
    assert len(columns) == 2  # did not fit in one column: a second one to the left


def test_user_templates_survive_the_file(tmp_path):
    own = templates.Template("mia-1", "Trabajo", "3 widgets", "neon", ("reloj", "notas"), places={"reloj": (10, 20), "notas": (30, 40)})
    path = tmp_path / "c.json"
    save_config(Config(user_templates=[templates.to_dict(own), {"id": "hack", "name": "x"}, "basura"]), path)
    loaded = load_config(path)
    assert [templates.from_dict(t) for t in loaded.user_templates] == [own]


@pytest.fixture
def lienzo(app, monkeypatch, tmp_path):
    monkeypatch.setattr(dock_module, "special_folder", lambda name: tmp_path / "vacio")
    image = QImage(1920, 1080, QImage.Format_ARGB32_Premultiplied)
    image.fill(QColor(30, 30, 60))
    made = Lienzo(app, Config(), save=lambda c: None, area=AREA, screen_rect=QRect(0, 0, 1920, 1080), grab=lambda: image,
                  window_rects=lambda: [], tray=False)  # fmt: skip
    yield made
    made._retry_timer.stop()
    made._save_timer.stop()
    if made.panel is not None:
        made.panel.close()
    try:
        app.aboutToQuit.disconnect(made.shutdown)
    except (RuntimeError, TypeError):
        pass
    for widget in made.widgets.values():
        for name in ("_poll", "_timer", "_ticker"):
            if hasattr(widget, name):
                getattr(widget, name).stop()
        widget.close()


def visible(lienzo) -> set[str]:
    return {w.kind for w in lienzo.config.widgets if w.visible and w.kind != "dock"}


def test_apply_and_undo_a_template(lienzo):
    before = visible(lienzo)
    clock_before = (lienzo.config.widget("reloj").x, lienzo.config.widget("reloj").y)
    assert lienzo.apply_template("gaming")
    gaming = templates.builtin("gaming")
    assert visible(lienzo) == set(gaming.widgets)
    assert lienzo.config.style == "neon" and lienzo.config.nav_style == "sao"
    places = templates.arrange(gaming.widgets, lienzo.area(), lienzo._sizes())
    assert (lienzo.widgets["red"].x(), lienzo.widgets["red"].y()) == places["red"]
    assert lienzo.can_undo_template()
    lienzo.undo_template()
    assert visible(lienzo) == before and lienzo.config.style == "cristal"
    assert (lienzo.config.widget("reloj").x, lienzo.config.widget("reloj").y) == clock_before
    assert not lienzo.can_undo_template()
    assert not lienzo.apply_template("no-existe")


def test_save_my_desktop_as_a_template(lienzo):
    lienzo.set_widget_visible("calendario", True)
    lienzo.widgets["calendario"].drop_at(700, 300)
    ident = lienzo.save_template("  Mi mesa  ")
    assert ident == "mia-1" and lienzo.template(ident).name == "Mi mesa"
    saved = lienzo.template(ident)
    assert "calendario" in saved.widgets and saved.places["calendario"] == (lienzo.widgets["calendario"].x(), lienzo.widgets["calendario"].y())
    lienzo.apply_template("minimal")
    assert "calendario" not in visible(lienzo)
    lienzo.apply_template(ident)
    assert "calendario" in visible(lienzo) and lienzo.widgets["calendario"].pos().x() == saved.places["calendario"][0]
    assert lienzo.save_template("") == "mia-2"
    lienzo.delete_template("mia-1")
    assert [t.id for t in lienzo.templates() if t.id.startswith("mia-")] == ["mia-2"]


def test_templates_page(lienzo):
    lienzo.open_panel("plantillas")
    panel = lienzo.panel
    assert set(t.id for t in templates.BUILTIN) <= set(panel.template_cards)
    assert not panel.undo_button.isEnabled()
    panel.template_cards["estudio"].click()
    assert lienzo.config.style == "papel" and panel.undo_button.isEnabled()
    panel.undo_button.click()
    assert lienzo.config.style == "cristal"
    lienzo.save_template("Escritorio de prueba")
    panel.sync()
    assert "mia-1" in panel.template_cards
    image = QImage(panel.template_cards["gaming"].size(), QImage.Format_ARGB32_Premultiplied)
    panel.template_cards["gaming"].render(image)


def test_diagnostics(lienzo):
    checks = {name: (ok, detail) for name, ok, detail in lienzo.diagnostics()}
    assert checks["Lienzo"][0] is True and "Python" in checks["Lienzo"][1]
    assert checks["Esquina activa"] == (None, "Ninguna elegida")
    assert checks["Zonas horarias (reloj mundial)"][0] is True
    report = lienzo.diagnostics_report()
    assert report.startswith("Informe de Lienzo") and "Atajo de la búsqueda" in report
    lienzo.open_panel("diagnostico")
    QApplication.processEvents()
    assert lienzo.panel.diagnostic_rows.count() == len(checks)


def test_real_config_dir_for_the_store_python(tmp_path, monkeypatch):
    monkeypatch.setattr(config_module.sys, "platform", "win32")
    monkeypatch.delenv("LIENZO_CONFIG_DIR")
    monkeypatch.setenv("APPDATA", str(tmp_path / "Roaming"))
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path / "Local"))
    family = "PythonSoftwareFoundation.Python.3.12_qbz5n2kfra8p0"
    monkeypatch.setattr(config_module, "_package_family", lambda: family)
    assert config_module.real_config_dir() == tmp_path / "Roaming" / "Lienzo"  # nothing moved yet
    moved = tmp_path / "Local" / "Packages" / family / "LocalCache" / "Roaming" / "Lienzo"
    moved.mkdir(parents=True)
    assert config_module.real_config_dir() == moved


def test_a_template_refreshes_the_panel_once_not_per_step(lienzo, monkeypatch):
    lienzo.open_panel("plantillas")
    calls = []
    original = lienzo.panel.restyle
    monkeypatch.setattr(lienzo.panel, "restyle", lambda: (calls.append(1), original()))
    sheets = []
    monkeypatch.setattr(lienzo.app, "setStyleSheet", lambda sheet: sheets.append(sheet))
    lienzo.apply_template("productividad")
    assert len(calls) <= 2 and len(sheets) <= 1  # it used to be ten repaints of the panel
    lienzo.undo_template()
    assert lienzo.config.style != "" and not getattr(lienzo, "_batching", False)


def test_the_panel_wears_the_style(lienzo):
    lienzo.open_panel("estilos")
    lienzo.set_style("papel")
    light = lienzo.panel.grab().toImage().pixelColor(lienzo.panel.width() - 20, lienzo.panel.height() - 20)
    lienzo.set_style("cristal")
    dark = lienzo.panel.grab().toImage().pixelColor(lienzo.panel.width() - 20, lienzo.panel.height() - 20)
    assert light.lightness() > 180 and dark.lightness() < 80
