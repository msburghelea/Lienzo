from datetime import date
from types import SimpleNamespace

import pytest
from PySide6.QtCore import QRect, Qt
from PySide6.QtGui import QColor, QGuiApplication, QImage
from PySide6.QtTest import QTest

from lienzo.app import Lienzo
from lienzo.core import catalog
from lienzo.core.catalog import BREAK, FOCUS, ClipboardHistory, Pomodoro, RateMeter, clock_text, list_disks, month_grid, one_line, speed
from lienzo.core.config import Config, WidgetConfig, load_config, save_config
from lienzo.core.layouts import CALENDAR, CATALOG, CLIPBOARD, DISKS, FORECAST, NETWORK, POMODORO, SIZES, default_layout, free_spot
from lienzo.core.search import FILE, FOLDER, PROGRAM, RESULT, WEB, build_index, calculate, fold, rank, web_item
from lienzo.core.weather import Weather, parse_daily, parse_forecast
from lienzo.ui import quick_search as search_module
from lienzo.ui.quick_search import QuickSearch
from lienzo.ui.widgets import dock as dock_module
from lienzo.ui.widgets.catalog import CalendarWidget, ClipboardWidget, DisksWidget, ForecastWidget, NetworkWidget, PomodoroWidget

AREA = (0, 0, 1920, 1032)


# ------------------------------------------------------------------- calendar
def test_month_grid_starts_on_monday_and_marks_the_month():
    weeks = month_grid(2026, 12)
    assert len(weeks) == 6 and all(len(week) == 7 for week in weeks)
    assert weeks[0][0] == (date(2026, 11, 30), False) and weeks[0][1] == (date(2026, 12, 1), True)
    assert sum(inside for week in weeks for _, inside in week) == 31
    assert catalog.shift_month(2026, 12, 1) == (2027, 1) and catalog.shift_month(2026, 1, -1) == (2025, 12)
    assert catalog.month_title(2026, 12) == "diciembre 2026" and catalog.days_in_month(2028, 2) == 29


def test_calendar_widget_navigates_and_comes_back_to_today(app, theme):
    widget = CalendarWidget(WidgetConfig(CALENDAR, CALENDAR), theme, None, AREA)
    widget.today = lambda: date(2026, 12, 11)
    widget.go_today()
    assert widget.title.text() == "Diciembre 2026"
    widget.next.click()
    assert (widget.year, widget.month) == (2027, 1) and widget.title.text() == "Enero 2027"
    widget.previous.click()
    widget.previous.click()
    assert widget.title.text() == "Noviembre 2026"
    widget.go_today()
    assert (widget.year, widget.month) == (2026, 12)
    image = QImage(widget.grid.size(), QImage.Format_ARGB32_Premultiplied)
    image.fill(Qt.transparent)
    widget.grid.render(image)  # paints without errors


# ------------------------------------------------------------------- pomodoro
def test_pomodoro_counts_down_pauses_and_switches():
    timer = Pomodoro(focus_minutes=25, break_minutes=5)
    assert timer.remaining(0) == 1500 and not timer.running
    timer.start(100)
    assert timer.remaining(160) == 1440 and timer.progress(160) == pytest.approx(0.04)
    timer.pause(160)
    assert timer.remaining(9999) == 1440  # paused: time does not pass
    timer.start(200)
    assert timer.tick(200 + 1439) is None
    assert timer.tick(200 + 1440) == BREAK and timer.rounds == 1 and timer.running
    assert timer.remaining(1640) == 300
    assert timer.tick(1640 + 300) == FOCUS
    timer.reset()
    assert (timer.phase, timer.running, timer.remaining(0)) == (FOCUS, False, 1500)
    assert clock_text(1499.2) == "25:00" and clock_text(59.0) == "00:59" and clock_text(0) == "00:00"


def test_pomodoro_widget_with_a_fake_clock(app, theme):
    widget = PomodoroWidget(WidgetConfig(POMODORO, POMODORO), theme, None, AREA)
    clock = {"now": 0.0}
    widget.now = lambda: clock["now"]
    messages, phases = [], []
    widget.message.connect(messages.append)
    widget.finished.connect(phases.append)
    widget.play.click()
    assert widget.timer.running and widget.play.text() == "Pausar" and widget._ticker.isActive()
    clock["now"] = 600
    widget.play.click()
    assert widget.play.text() == "Seguir" and not widget._ticker.isActive()
    widget.play.click()
    clock["now"] = 2000
    widget._tick()
    assert phases == [BREAK] and "descansar" in messages[0] and widget.phase.text() == "Descanso"
    assert widget.rounds.text() == "1 completado"
    widget.reset.click()
    assert widget.phase.text() == "Concentración" and widget.play.text() == "Empezar"


# ------------------------------------------------------------------ clipboard
def test_clipboard_history_keeps_recent_unique_texts():
    history = ClipboardHistory(limit=3)
    for text in ("uno", "dos", "uno", "tres", "cuatro", "", "   "):
        history.add(text)
    assert history.items == ["cuatro", "tres", "uno"]
    assert not history.add("cuatro")  # the same again: nothing changes
    assert one_line("hola\n\n  mundo   grande", 11) == "hola mundo…" and one_line("corto") == "corto"


def test_clipboard_widget_follows_the_clipboard(app, theme):
    widget = ClipboardWidget(WidgetConfig(CLIPBOARD, CLIPBOARD), theme, None, AREA)
    clipboard = QGuiApplication.clipboard()
    clipboard.setText("primero")
    clipboard.setText("segundo texto")
    assert [b.text() for b in widget.buttons][:2] == ["segundo texto", "primero"]
    assert widget.empty.isHidden()
    widget.buttons[1].click()  # copy "primero" again
    assert clipboard.text() == "primero" and widget.buttons[0].text() == "primero"
    widget.clear()
    assert widget.buttons == [] and not widget.empty.isHidden()


# -------------------------------------------------------------------- network
def test_rate_meter_and_speeds():
    meter = RateMeter(history=5)
    assert meter.update(0, 1000) == 0
    assert meter.update(2, 5096) == 2048
    assert meter.update(3, 100) == 0  # the counter restarted
    assert list(meter.history)[-2:] == [2048, 0]
    assert speed(0) == "0 B/s" and speed(999) == "999 B/s" and speed(1536) == "1,5 KB/s"
    assert speed(150 * 1024) == "150 KB/s" and speed(3 * 1024**3) == "3 GB/s"


def test_network_widget_shows_rates(app, theme):
    widget = NetworkWidget(WidgetConfig(NETWORK, NETWORK), theme, None, AREA)
    widget.show_rates(1536, 512)
    assert widget.down_label.text() == "↓ 1,5 KB/s" and widget.up_label.text() == "↑ 512 B/s"


# ---------------------------------------------------------------------- disks
def fake_psutil(partitions, usage):
    return SimpleNamespace(
        disk_partitions=lambda all=False: [SimpleNamespace(mountpoint=m, opts=o, fstype=f) for m, o, f in partitions],
        disk_usage=lambda mount: SimpleNamespace(used=usage[mount][0], total=usage[mount][1]),
    )


def test_list_disks_skips_cd_drives_and_tiny_partitions(monkeypatch):
    monkeypatch.setattr(catalog.sys, "platform", "win32")
    gb = 1024**3
    module = fake_psutil(
        [("E:\\", "rw,fixed", "NTFS"), ("C:\\", "rw,fixed", "NTFS"), ("D:\\", "cdrom", "CDFS"), ("R:\\", "rw", "NTFS")],
        {"C:\\": (400 * gb, 931 * gb), "E:\\": (100 * gb, 1863 * gb), "R:\\": (0, gb // 2)},
    )
    disks = list_disks(module)
    assert [d.name for d in disks] == ["C:", "E:"] and disks[0].free == 531 * gb


def test_disks_widget(app, theme):
    widget = DisksWidget(WidgetConfig(DISKS, DISKS), theme, None, AREA)
    gb = 1024**3
    widget.show_disks([catalog.Disk("C:", 400 * gb, 931 * gb), catalog.Disk("E:", 100 * gb, 1863 * gb)])
    assert [name.text() for name, _, _ in widget.rows] == ["Disco C:", "Disco E:"]
    assert widget.rows[1][1].text() == "1,7 TB libres de 1,8 TB"


# ------------------------------------------------------------------- forecast
DAILY = {"time": ["2026-12-11", "2026-12-12", "mal"], "weather_code": [0, 61, 3],
         "temperature_2m_max": [12.4, 9.0, 8], "temperature_2m_min": [3.1, 4.0, None]}  # fmt: skip


def test_daily_forecast_is_read_and_bad_days_dropped():
    days = parse_daily(DAILY)
    assert [(d.day, d.text, round(d.high), round(d.low)) for d in days] == [(date(2026, 12, 11), "Despejado", 12, 3), (date(2026, 12, 12), "Lluvia", 9, 4)]
    assert parse_daily(None) == () and parse_daily({"time": "x"}) == ()
    weather = parse_forecast({"current": {"temperature_2m": 8, "weather_code": 0, "is_day": 1}, "daily": DAILY}, "Madrid")
    assert len(weather.days) == 2


def test_forecast_widget(app, theme):
    widget = ForecastWidget(WidgetConfig(FORECAST, FORECAST), theme, None, AREA)
    widget.set_weather(None, "Sin conexión")
    assert widget.note == "Sin conexión" and widget.title.text() == "PREVISIÓN"
    widget.set_weather(Weather(8, 0, True, "Madrid", parse_daily(DAILY)))
    assert widget.title.text() == "PREVISIÓN · MADRID"
    image = QImage(widget.size(), QImage.Format_ARGB32_Premultiplied)
    image.fill(Qt.transparent)
    widget.render(image)


# --------------------------------------------------------------------- search
@pytest.fixture
def start_menu(tmp_path):
    programs, desktop = tmp_path / "Programs", tmp_path / "Desktop"
    (programs / "Steam").mkdir(parents=True)
    (programs / "Riot Games").mkdir()
    desktop.mkdir()
    for path in ("Steam/Steam.lnk", "Steam/Uninstall Steam.lnk", "Riot Games/League of Legends.lnk", "Blender.lnk", "léeme.txt"):
        (programs / path).write_text("x")
    (desktop / "Alpine").mkdir()
    (desktop / "presupuesto mudanza.pdf").write_text("x")
    (desktop / "Steam.lnk").write_text("x")  # also on the desktop: listed once
    return programs, desktop


def test_index_and_rank(start_menu):
    programs, desktop = start_menu
    index = build_index([programs], [desktop], ["C:/Apps/Brave.lnk"])
    names = {item.name: item.kind for item in index}
    assert names == {"Steam": PROGRAM, "League of Legends": PROGRAM, "Blender": PROGRAM, "Alpine": FOLDER,
                     "presupuesto mudanza.pdf": FILE, "Brave": PROGRAM}  # fmt: skip
    assert [i.name for i in rank(index, "leg")] == ["League of Legends"]
    assert [i.name for i in rank(index, "ll")] == ["League of Legends"]  # initials
    assert [i.name for i in rank(index, "mudanza")] == ["presupuesto mudanza.pdf"]
    assert [i.name for i in rank(index, "b")][:2] == ["Blender", "Brave"]
    assert rank(index, "") == [] and rank(index, "zzz") == []
    assert fold("Canción ÁRBOL") == "cancion arbol"


def test_calculate():
    assert calculate("(12+3)*2") == "30" and calculate("7,5 / 3") == "2,5" and calculate("2^10") == "1024"
    assert calculate("10 x 3") == "30" and calculate("1/3") == "0,3333333333"
    for text in ("hola", "12", "1/0", "9**999999", "__import__('os')", "2 +", ""):
        assert calculate(text) is None
    assert web_item("tiempo madrid").path.endswith("q=tiempo+madrid")


def test_quick_search_popup(app, theme, start_menu, monkeypatch):
    programs, desktop = start_menu
    opened, urls = [], []
    monkeypatch.setattr(search_module, "launch", opened.append)
    monkeypatch.setattr(search_module.QDesktopServices, "openUrl", lambda url: urls.append(url.toString()))
    box = QuickSearch(theme, lambda: ([programs], [desktop], []))
    box.popup()
    assert box.isVisible() and box.results == [] and box.list.isHidden()
    box.field.setText("leg")
    assert box.results[0].name == "League of Legends" and box.results[-1].kind == WEB
    QTest.keyClick(box.field, Qt.Key_Return)
    assert opened and opened[0].endswith("League of Legends.lnk") and not box.isVisible()

    box.popup()
    box.field.setText("12*7")
    assert box.results[0].kind == RESULT and box.results[0].path == "84"
    QTest.keyClick(box.field, Qt.Key_Return)
    assert QGuiApplication.clipboard().text() == "84"

    box.popup()
    box.field.setText("receta tortilla")
    QTest.keyClick(box.field, Qt.Key_Down)
    assert box.list.currentRow() == 0  # only the web search: stays there
    QTest.keyClick(box.field, Qt.Key_Return)
    assert urls and "receta+tortilla" in urls[0]
    box.popup()
    QTest.keyClick(box.field, Qt.Key_Escape)
    assert not box.isVisible()


# ------------------------------------------------------------------------ app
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
        if lienzo.quick_search is not None:
            lienzo.quick_search.close()
        try:
            app.aboutToQuit.disconnect(lienzo.shutdown)
        except (RuntimeError, TypeError):
            pass
        for widget in list(lienzo.widgets.values()):
            for timer_name in ("_poll", "_timer", "_ticker"):
                if hasattr(widget, timer_name):
                    getattr(widget, timer_name).stop()
            widget.close()


def test_catalog_widgets_are_off_until_turned_on_and_find_a_free_place(make):
    lienzo = make()
    assert not any(kind in lienzo.widgets for kind in CATALOG)
    first = CATALOG[:6]  # while there is room, nothing overlaps
    for kind in first:
        lienzo.set_widget_visible(kind, True)
        assert lienzo.widgets[kind].isVisible()
    rects = [lienzo.widgets[k].geometry() for k in lienzo.widgets if k != "dock"]
    for index, a in enumerate(rects):
        for b in rects[index + 1 :]:
            assert not a.intersects(b), (a, b)
    for kind in CATALOG[6:]:  # all of them at once: they may overlap, but stay on the screen
        lienzo.set_widget_visible(kind, True)
        geometry = lienzo.widgets[kind].geometry()
        assert lienzo.widgets[kind].isVisible() and QRect(*AREA).contains(geometry), kind
    before = lienzo.widgets[CALENDAR].geometry()
    lienzo.set_widget_visible(CALENDAR, False)
    lienzo.set_widget_visible(CALENDAR, True)  # comes back where it was
    assert lienzo.widgets[CALENDAR].geometry() == before
    assert lienzo._widget_actions[POMODORO].isChecked()


def test_free_spot_avoids_everything():
    widgets = default_layout(AREA)
    taken = [(w.x, w.y, *SIZES[w.kind]) for w in widgets]
    x, y = free_spot(SIZES[CALENDAR], taken, AREA)
    rect = QRect(x, y, *SIZES[CALENDAR])
    assert all(not rect.intersects(QRect(*t)) for t in taken) and rect.right() < 1920
    assert free_spot((5000, 5000), taken, AREA) == (0, 0)  # no room: as centred as it can


def test_forecast_follows_the_weather_setting(make):
    lienzo = make()
    lienzo.set_widget_visible(FORECAST, True)
    QTest.qWait(10)
    widget = lienzo.widgets[FORECAST]
    assert "Sin conexión" in widget.note or "Buscando" in widget.note  # no network in the tests
    lienzo.set_weather_enabled(False)
    assert "Activa" in widget.note


def test_catalog_widgets_are_saved(tmp_path):
    path = tmp_path / "c.json"
    save_config(Config(widgets=[WidgetConfig(NETWORK, NETWORK, 10, 20)], quick_search=False), path)
    loaded = load_config(path)
    assert loaded.widget(NETWORK).x == 10 and loaded.quick_search is False


def test_quick_search_from_the_tray_and_panel(make):
    lienzo = make()
    lienzo.toggle_quick_search()
    assert lienzo.quick_search.isVisible()
    lienzo.toggle_quick_search()
    assert not lienzo.quick_search.isVisible()
    lienzo.open_panel("sistema")
    assert lienzo.panel.search_switch.isChecked()
    lienzo.panel.search_switch.click()
    assert lienzo.config.quick_search is False
