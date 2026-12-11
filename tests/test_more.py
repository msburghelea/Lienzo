"""The second batch of widgets, the app wheel, the new styles and fading with apps."""

from datetime import date, datetime, timedelta, timezone
from types import SimpleNamespace

import pytest
from PySide6.QtCore import QMimeData, QPoint, QRect, QRectF, Qt, QUrl
from PySide6.QtGui import QColor, QImage, QPainter
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication

from lienzo.app import Lienzo
from lienzo.core import extras, trash
from lienzo.core.config import Config, WidgetConfig
from lienzo.core.desktop import NoDesktop, WindowInfo
from lienzo.core.layouts import (
    ANALOG,
    CATALOG,
    COUNTDOWN,
    HABITS,
    LAUNCHER,
    MUSIC,
    NAMES,
    PHOTOS,
    POWER,
    QUOTE,
    RECYCLE,
    SIZES,
    WATER,
    WORLD,
)  # fmt: skip
from lienzo.core.palette import Palette
from lienzo.core.style import (
    STYLES,
    edit_style,
    resolve,
    style_from_dict,
    style_to_dict,
)
from lienzo.ui import surface
from lienzo.ui.control_panel import DESCRIPTIONS
from lienzo.ui.widgets import dock as dock_module
from lienzo.ui.widgets import more
from lienzo.ui.widgets.more import (
    AnalogClockWidget,
    ConfirmButton,
    CountdownWidget,
    HabitsWidget,
    LauncherWidget,
    MusicWidget,
    PhotoFrameWidget,
    PowerWidget,
    QuoteWidget,
    RecycleBinWidget,
    WaterWidget,
    WorldClockWidget,
)  # fmt: skip

AREA = (0, 0, 1920, 1032)
HERE = datetime(2026, 12, 11, 19, 42, tzinfo=timezone(timedelta(hours=1)))


def widget(cls, kind, theme, **options):
    made = cls(WidgetConfig(kind, kind, 10, 10, options=dict(options)), theme, None, AREA)
    made.show()
    return made


def paints(w) -> None:
    image = QImage(w.size(), QImage.Format_ARGB32_Premultiplied)
    image.fill(Qt.transparent)
    w.render(image)


# --------------------------------------------------------------------- logic
def test_world_clock_logic():
    tokyo = extras.city_time("Tokio", HERE)
    assert tokyo.time.hour == 3 and tokyo.day_shift == 1 and tokyo.hours == 8
    york = extras.city_time("Nueva York", HERE)
    assert york.time.hour == 13 and york.day_shift == 0 and york.hours == -6
    assert extras.city_time("Atlántida", HERE) is None
    assert extras.offset_text(8) == "+8 h" and extras.offset_text(-6) == "−6 h" and extras.offset_text(5.5) == "+5 h 30 min"
    assert extras.offset_text(0) == "misma hora"
    assert set(extras.DEFAULT_CITIES) <= set(extras.CITIES)


def test_countdown_logic():
    today = date(2026, 12, 11)
    assert extras.countdown_text(date(2026, 12, 25), today) == ("14", "días · 2 semanas")
    assert extras.countdown_text(date(2026, 12, 12), today) == ("1", "día · mañana")
    assert extras.countdown_text(today, today) == ("¡Hoy!", "es el día")
    assert extras.countdown_text(date(2026, 12, 1), today) == ("10", "días desde entonces")
    assert extras.next_new_year(today) == date(2027, 1, 1) and extras.parse_date("2026-13-01") is None


def test_sayings_and_habits_logic():
    day = date(2026, 12, 11)
    assert extras.saying_of_the_day(day) != extras.saying_of_the_day(day, 1)
    assert extras.saying_of_the_day(day) == extras.saying_of_the_day(day + timedelta(days=len(extras.SAYINGS)))
    week = extras.week_days(day)
    assert week[0] == date(2026, 12, 7) and week[-1] == date(2026, 12, 13)
    done = extras.toggle_day([], day)
    assert done == ["2026-12-11"] and extras.toggle_day(done, day) == []
    run = ["2026-12-08", "2026-12-09", "2026-12-10"]
    assert extras.streak(run, day) == 3  # today not ticked yet: the run still counts
    assert extras.streak([*run, "2026-12-11"], day) == 4 and extras.streak(["2026-12-01"], day) == 0
    assert extras.clean_habits({"  Leer ": ["2026-12-01", "mal", 3], "": [], "Correr": "x"}) == {"Leer": ["2026-12-01"], "Correr": []}
    assert list(extras.clean_habits(None)) == extras.DEFAULT_HABITS
    assert extras.water_today({"fecha": "2026-12-11", "vasos": 5}, day) == 5
    assert extras.water_today({"fecha": "2026-12-10", "vasos": 5}, day) == 0


def test_now_playing_from_window_titles():
    def win(title, exe):
        return SimpleNamespace(title=title, exe=exe)

    assert extras.now_playing([win("Spotify Premium", "C:/x/Spotify.exe")]) is None  # paused
    assert extras.now_playing([win("Rosalía - Despechá", "C:/x/Spotify.exe")]) == extras.Playing("Despechá", "Rosalía", "Spotify")
    yt = extras.now_playing([win("(3) Lofi beats - YouTube - Google Chrome", "C:/x/chrome.exe")])
    assert yt == extras.Playing("Lofi beats", "", "YouTube")
    assert extras.now_playing([win("Mi canción - YouTube Music - Brave", "C:/x/brave.exe")]).source == "YouTube Music"
    assert extras.now_playing([win("Correo - Outlook", "C:/x/msedge.exe")]) is None


def test_pictures_and_cover(tmp_path):
    (tmp_path / "sub").mkdir()
    for name in ("b.jpg", "a.PNG", "nota.txt", "sub/c.webp"):
        (tmp_path / name).write_bytes(b"x")
    assert [p.name for p in extras.pictures_in(tmp_path)] == ["a.PNG", "b.jpg", "c.webp"]
    assert extras.cover_rect((800, 400), (200, 200)) == (200, 0, 400, 400)
    assert extras.cover_rect((400, 800), (200, 100)) == (0, 300, 400, 200)


# ------------------------------------------------------------------- widgets
def test_every_new_widget_is_in_the_catalog():
    for kind in (RECYCLE, MUSIC, ANALOG, WORLD, COUNTDOWN, QUOTE, HABITS, WATER, POWER, PHOTOS, LAUNCHER):
        assert kind in CATALOG and kind in NAMES and kind in SIZES and kind in DESCRIPTIONS and kind in more.MORE_FACTORIES


def test_recycle_bin_widget(app, theme, tmp_path):
    bin_widget = widget(RecycleBinWidget, RECYCLE, theme)
    assert bin_widget.count.text() == "Vacía" and not bin_widget.empty_button.isEnabled()
    victim = tmp_path / "viejo.txt"
    victim.write_text("1234")
    data = QMimeData()
    data.setUrls([QUrl.fromLocalFile(str(victim))])
    event = SimpleNamespace(mimeData=lambda: data, acceptProposedAction=lambda: None)
    messages = []
    bin_widget.message.connect(messages.append)
    bin_widget.dropEvent(event)
    assert not victim.exists() and bin_widget.count.text() == "1 elemento" and messages == ["1 a la papelera"]
    bin_widget.empty_button.click()
    assert trash.info().items == 1 and bin_widget.empty_button.text() == "¿Seguro?"  # first click only asks
    bin_widget.empty_button.click()
    assert trash.info().items == 0 and bin_widget.count.text() == "Vacía"
    paints(bin_widget)
    bin_widget._timer.stop()
    bin_widget.close()


def test_confirm_button_forgets(app):
    button = ConfirmButton("Apagar", "")
    fired = []
    button.confirmed.connect(lambda: fired.append(True))
    button.click()
    button.disarm()  # time passed
    button.click()
    assert fired == [] and button.text() == "¿Seguro?"


class MusicDesktop(NoDesktop):
    def __init__(self):
        self.pressed = []

    def list_windows(self):
        return [WindowInfo(1, "Bad Bunny - Monaco", "C:/x/Spotify.exe")]

    def press_keys(self, *keys):
        self.pressed.append(keys)


def test_music_widget(app, theme):
    music = widget(MusicWidget, MUSIC, theme)
    assert music.song.text() == "Nada sonando"
    desktop = MusicDesktop()
    music.set_desktop(desktop)
    assert music.song.text() == "Monaco" and music.artist.text() == "Bad Bunny · Spotify"
    music.buttons["play"].click()
    music.buttons["next"].click()
    music.buttons["up"].click()
    assert desktop.pressed == [(extras.VK_MEDIA_PLAY_PAUSE,), (extras.VK_MEDIA_NEXT,), (extras.VK_VOLUME_UP,)]
    music._timer.stop()
    music.close()


def test_clocks(app, theme):
    analog = widget(AnalogClockWidget, ANALOG, theme)
    analog._now = lambda: datetime(2026, 12, 11, 10, 9, 36)
    paints(analog)
    analog._timer.stop()
    world = widget(WorldClockWidget, WORLD, theme)
    world.now = lambda: HERE
    world.refresh()
    assert [r[2].text() for r in world.rows] == ["13:42", "18:42", "03:42"] and "mañana" in world.rows[2][1].text()
    saved = []
    world.options_changed.connect(lambda: saved.append(True))
    world.set_cities(["Madrid", "Lima", "Inventada"])
    assert world.cities() == ["Madrid", "Lima"] and saved and [r[0].text() for r in world.rows] == ["Madrid", "Lima"]
    menu = world.city_menu()
    checked = [a.text() for a in menu.actions() if a.isChecked()]
    assert checked == ["Lima", "Madrid"]
    world._timer.stop()
    for w in (analog, world):
        w.close()


def test_countdown_and_quote(app, theme):
    count = widget(CountdownWidget, COUNTDOWN, theme)
    count.today = lambda: date(2026, 12, 11)
    count.refresh()
    assert count.title.text() == "AÑO NUEVO" and count.number.text() == "21"
    count.set_target("Vacaciones", date(2026, 12, 19))
    assert count.cfg.options == {"titulo": "Vacaciones", "fecha": "2026-12-19"} and count.number.text() == "8"
    quote = widget(QuoteWidget, QUOTE, theme)
    first = quote.text.text()
    quote.more.click()
    assert quote.text.text() != first and quote.text.text().startswith("«")
    for w in (count, quote):
        w._timer.stop()
        w.close()


def test_habits_widget(app, theme):
    habits = widget(HabitsWidget, HABITS, theme)
    habits.today = lambda: date(2026, 12, 11)
    habits.rebuild()
    assert list(habits.habits()) == extras.DEFAULT_HABITS
    days = habits.findChildren(more.HabitDays)
    agua = next(d for d in days if d.name == "Agua")
    QTest.mouseClick(agua, Qt.LeftButton, Qt.NoModifier, QPoint(int(agua.width() / 7 * 4.5), 10))  # Friday = today
    assert habits.habits()["Agua"] == ["2026-12-11"]
    QApplication.processEvents()
    agua = next(d for d in habits.findChildren(more.HabitDays) if d.name == "Agua" and d.isVisible())
    QTest.mouseClick(agua, Qt.LeftButton, Qt.NoModifier, QPoint(int(agua.width() / 7 * 6.5), 10))  # Sunday: not yet
    assert habits.habits()["Agua"] == ["2026-12-11"]
    habits.add_habit("Meditar")
    habits.rename_habit("Leer", "Leer 20 min")
    habits.remove_habit("Ejercicio")
    assert list(habits.habits()) == ["Agua", "Leer 20 min", "Meditar"]
    for name in ("Uno", "Dos", "Tres"):
        habits.add_habit(name)
    assert len(habits.habits()) == 5 and not habits.add_button.isVisible()
    paints(habits)
    habits.close()


def test_water_widget(app, theme):
    water = widget(WaterWidget, WATER, theme)
    water.today = lambda: date(2026, 12, 11)
    clock = {"t": 0.0}
    water.clock = lambda: clock["t"]
    water.hour = lambda: 12
    water._last = 0.0
    water.refresh()
    for _ in range(3):
        water.plus.click()
    water.minus.click()
    assert water.glasses() == 2 and water.count.text() == "2 de 8"
    messages = []
    water.message.connect(messages.append)
    clock["t"] = 3599
    water.check_reminder()
    clock["t"] = 3601
    water.check_reminder()
    assert messages == ["Un vaso de agua: llevas 2 de 8"]
    water.hour = lambda: 23
    clock["t"] = 99999
    water.check_reminder()
    assert len(messages) == 1  # not at night
    water._timer.stop()
    water.close()


def test_power_widget_asks_before_shutting_down(app, theme):
    power = widget(PowerWidget, POWER, theme)
    done = []
    power.run = done.append
    power.buttons["bloquear"].click()
    power.buttons["apagar"].click()
    assert done == ["bloquear"]
    power.buttons["apagar"].click()
    assert done == ["bloquear", "apagar"]
    power.close()


def test_photo_frame(app, theme, tmp_path):
    for index, color in enumerate(("red", "blue")):
        image = QImage(80, 40, QImage.Format_RGB32)
        image.fill(QColor(color))
        image.save(str(tmp_path / f"foto{index}.png"))
    frame = widget(PhotoFrameWidget, PHOTOS, theme, carpeta=str(tmp_path))
    assert len(frame.pictures) == 2 and frame._pixmap is not None
    QTest.mouseClick(frame, Qt.LeftButton, Qt.NoModifier, QPoint(100, 100))
    assert frame.index == 1
    paints(frame)
    frame.set_folder(tmp_path / "vacia")
    assert frame.pictures == [] and frame._pixmap is None
    paints(frame)
    frame._timer.stop()
    frame.close()


def test_launcher(app, theme, monkeypatch):
    opened = []
    monkeypatch.setattr(more, "launch", opened.append)
    launcher = widget(LauncherWidget, LAUNCHER, theme)
    assert not launcher.hint.isHidden()
    data = QMimeData()
    data.setUrls([QUrl.fromLocalFile("/apps/Steam.lnk"), QUrl.fromLocalFile("/apps/Blender.lnk")])
    launcher.dropEvent(SimpleNamespace(mimeData=lambda: data, acceptProposedAction=lambda: None))
    assert [t.text() for t in launcher.tiles] == ["Steam", "Blender"] and launcher.hint.isHidden()
    launcher.tiles[1].click()
    assert opened == ["/apps/Blender.lnk"]
    launcher.set_items(["/apps/Steam.lnk"])
    assert len(launcher.tiles) == 1
    launcher.close()


# ------------------------------------------------------------------- styles
def test_new_style_fields_survive_a_file_and_are_checked():
    for style in STYLES.values():
        data = style_to_dict(style)
        again = style_from_dict(data, style_id="propio-1")
        for key in ("shadow", "texture", "glow", "bevel", "gloss", "gradient", "panel_color", "text_mode", "border_tint", "border_width", "ui_fonts", "display_fonts"):
            assert getattr(again, key) == getattr(style, key), (style.id, key)
    odd = style_from_dict({"name": "Raro", "shadow": "explosión", "texture": 5, "glow": 9, "border_width": -2,
                           "panel_color": "rojo", "text_mode": "x", "ui_font": "Comic", "bevel": "sí"})  # fmt: skip
    assert (odd.shadow, odd.texture, odd.glow, odd.border_width, odd.panel_color, odd.text_mode, odd.bevel) == ("ninguna", "ninguna", 1.0, 0.0, "", "auto", False)
    edited = edit_style(STYLES["cristal"], panel_color="#C0C0C0", texture="puntos", shadow="dura")
    assert (edited.panel_color, edited.texture, edited.shadow) == ("#c0c0c0", "puntos", "dura")


def test_fixed_panel_colours_keep_text_readable():
    from lienzo.core.color import contrast

    for palette in (Palette(), Palette(accent=(30, 200, 90), panel=(240, 240, 240), text=(20, 20, 20), bright=(255, 255, 255))):
        for style_id in ("retro", "papel", "neon", "terminal", "puntos", "brutalista", "cuaderno"):
            theme = resolve(STYLES[style_id], palette)
            assert contrast(theme.text, theme.panel) >= 4.5, style_id
    terminal = resolve(STYLES["terminal"], Palette())
    assert terminal.text != (250, 247, 240)  # the text takes the accent colour


@pytest.mark.parametrize("style_id", sorted(STYLES))
def test_every_style_paints(app, style_id):
    theme = resolve(STYLES[style_id], Palette())
    image = QImage(200, 120, QImage.Format_ARGB32_Premultiplied)
    image.fill(Qt.transparent)
    painter = QPainter(image)
    body = surface.paint_panel(painter, QRectF(0, 0, 200, 120), theme, theme.radius)
    painter.end()
    assert QRectF(0, 0, 200, 120).contains(body)
    if STYLES[style_id].shadow == "dura":
        assert body.right() <= 200 - surface.HARD_OFFSET + 1
    if theme.panel_alpha > 0:
        assert image.pixelColor(100, 60).alpha() > 0


# ------------------------------------------------------------- fade with apps
class AppsDesktop(NoDesktop):
    foreground = 0

    def list_windows(self):
        return [WindowInfo(7, "Blender", "C:/x/blender.exe")]

    def foreground_window(self):
        return self.foreground


def test_widgets_fade_while_an_app_is_used(app, monkeypatch, tmp_path):
    monkeypatch.setattr(dock_module, "special_folder", lambda name: tmp_path / "vacio")
    image = QImage(1920, 1080, QImage.Format_ARGB32_Premultiplied)
    image.fill(QColor(30, 30, 60))
    desktop = AppsDesktop()
    lienzo = Lienzo(app, Config(dim_with_apps=True), save=lambda c: None, area=AREA, screen_rect=QRect(0, 0, 1920, 1080),
                    grab=lambda: image, window_rects=lambda: [], tray=False, desktop=desktop)  # fmt: skip
    assert not lienzo.app_in_use() and not lienzo._dimmed
    desktop.foreground = 7
    lienzo._check_dim()
    assert lienzo._dimmed
    QTest.qWait(300)
    assert lienzo.widgets["reloj"].windowOpacity() == pytest.approx(lienzo.DIM_OPACITY, abs=0.02)
    assert lienzo.widgets["dock"].windowOpacity() == 1.0  # the bar stays
    desktop.foreground = 0
    lienzo._check_dim()
    QTest.qWait(300)
    assert lienzo.widgets["reloj"].windowOpacity() == pytest.approx(1.0, abs=0.02)
    lienzo.set_dim_with_apps(False)
    assert not lienzo._dim_timer.isActive()
    lienzo._retry_timer.stop()
    lienzo._save_timer.stop()
    app.aboutToQuit.disconnect(lienzo.shutdown)
    for w in lienzo.widgets.values():
        for timer_name in ("_poll", "_timer", "_ticker"):
            if hasattr(w, timer_name):
                getattr(w, timer_name).stop()
        w.close()
