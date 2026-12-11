import struct

import pytest
from PySide6.QtCore import QPoint, QRect, Qt
from PySide6.QtGui import QColor, QImage
from PySide6.QtTest import QTest
from fakes import FakeDesktop, FakeTrayHost

from lienzo.app import Lienzo
from lienzo.core import sysinfo
from lienzo.core.config import Config, load_config, save_config
from lienzo.core.layouts import DOCK, default_layout
from lienzo.core.tray import (
    DOUBLE,
    LEFT,
    NIF_GUID,
    NIF_ICON,
    NIF_MESSAGE,
    NIF_STATE,
    NIF_TIP,
    NIM_ADD,
    NIM_DELETE,
    NIM_MODIFY,
    NIM_SETVERSION,
    NIN_SELECT,
    NIS_HIDDEN,
    RIGHT,
    SIGNATURE,
    WM_CONTEXTMENU,
    WM_LBUTTONDBLCLK,
    WM_LBUTTONDOWN,
    WM_LBUTTONUP,
    WM_RBUTTONDOWN,
    WM_RBUTTONUP,
    TrayIcon,
    TrayMessage,
    TrayModel,
    click_messages,
    parse_icon_rect_request,
    parse_notify,
)
from lienzo.core.weather import (
    Place,
    Weather,
    current_weather,
    describe,
    forecast_url,
    geocoding_url,
    locate,
    parse_forecast,
    parse_geocoding,
    parse_ip_location,
)
from lienzo.ui.tray_popup import TrayPopup
from lienzo.ui.weather_service import WeatherService
from lienzo.ui.widgets import dock as dock_module

AREA = (0, 0, 1920, 1032)
STRIP = QRect(0, 1032, 1920, 48)
GUID = bytes(range(1, 17))


def notify_bytes(action, hwnd=0x1234, uid=7, flags=NIF_MESSAGE | NIF_ICON | NIF_TIP, callback=0x8001, hicon=0x55,
                 tip="Discord", state=0, state_mask=0, version=0, guid=None, size=956, signature=SIGNATURE):  # fmt: skip
    """The bytes a program's Shell_NotifyIcon call reaches the taskbar with."""
    body = bytearray(size)
    struct.pack_into("<IIIIII", body, 0, size, hwnd, uid, flags | (NIF_GUID if guid else 0), callback, hicon)
    encoded = tip.encode("utf-16-le")[:254]
    body[24 : 24 + len(encoded)] = encoded
    if size >= 288:
        struct.pack_into("<II", body, 280, state, state_mask)
    if size >= 804:
        struct.pack_into("<I", body, 800, version)
    if guid and size >= 952:
        body[936:952] = guid
    return struct.pack("<II", signature, action) + bytes(body)


# -------------------------------------------------------------- the protocol
def test_parse_a_full_add():
    message = parse_notify(notify_bytes(NIM_ADD, tip="Steam · conectado"))
    assert message == TrayMessage(NIM_ADD, 0x1234, 7, NIF_MESSAGE | NIF_ICON | NIF_TIP, 0x8001, 0x55, "Steam · conectado", 0, 0, 0, None)


def test_parse_old_programs_with_a_short_structure():
    message = parse_notify(notify_bytes(NIM_ADD, size=88, tip="Viejo"))  # the Windows 95 size
    assert message.tip == "Viejo"[:32] and message.version == 0 and message.hicon == 0x55


def test_parse_guid_state_and_version():
    message = parse_notify(notify_bytes(NIM_MODIFY, flags=NIF_STATE, state=NIS_HIDDEN, state_mask=NIS_HIDDEN, version=4, guid=GUID))
    assert message.guid == GUID and message.state == NIS_HIDDEN and message.version == 4
    assert message.hicon == 0 and message.callback == 0  # not in the flags: not taken


@pytest.mark.parametrize("data", [b"", b"\x23\x34\x75\x34", notify_bytes(NIM_ADD, signature=1), notify_bytes(9)])
def test_parse_rejects_what_is_not_a_tray_message(data):
    assert parse_notify(data) is None


def test_parse_icon_rect_request():
    data = struct.pack("<IIIIII", SIGNATURE, 1, 40, 0, 0x1234, 7) + bytes(16)
    assert parse_icon_rect_request(data) == (1, 0x1234, 7, None)
    assert parse_icon_rect_request(data[:-16][:20]) is None
    assert parse_icon_rect_request(struct.pack("<IIIIII", 5, 1, 40, 0, 1, 1)) is None


def test_model_follows_add_modify_hide_and_delete():
    released = []
    model = TrayModel(release=released.append)
    assert model.apply(parse_notify(notify_bytes(NIM_ADD, hicon=0x55)))
    assert [(i.hwnd, i.uid, i.tip, i.hicon) for i in model.visible()] == [(0x1234, 7, "Discord", 0x55)]
    assert model.apply(parse_notify(notify_bytes(NIM_MODIFY, flags=NIF_ICON | NIF_TIP, hicon=0x66, tip="Discord · 3")))
    icon = model.visible()[0]
    assert icon.hicon == 0x66 and icon.tip == "Discord · 3" and icon.callback == 0x8001 and icon.revision == 2
    assert released == [0x55]  # the old picture is freed
    model.apply(parse_notify(notify_bytes(NIM_MODIFY, flags=NIF_STATE, state=NIS_HIDDEN, state_mask=NIS_HIDDEN)))
    assert model.visible() == [] and len(model) == 1  # hidden by its program, but still there
    model.apply(parse_notify(notify_bytes(NIM_MODIFY, flags=NIF_STATE, state=0, state_mask=NIS_HIDDEN)))
    assert len(model.visible()) == 1
    assert model.apply(parse_notify(notify_bytes(NIM_SETVERSION, flags=0, version=4)))
    assert model.find((0x1234, 7)).version == 4
    assert model.apply(parse_notify(notify_bytes(NIM_DELETE, flags=0)))
    assert len(model) == 0 and released == [0x55, 0x66]


def test_model_refuses_what_windows_refuses():
    model = TrayModel()
    assert not model.apply(parse_notify(notify_bytes(NIM_MODIFY)))  # unknown icon: the program adds it again
    assert not model.apply(parse_notify(notify_bytes(NIM_DELETE, flags=0)))
    assert not model.apply(parse_notify(notify_bytes(NIM_SETVERSION, flags=0)))
    assert len(model) == 0


def test_icons_with_a_guid_are_identified_by_it():
    model = TrayModel()
    model.apply(parse_notify(notify_bytes(NIM_ADD, hwnd=1, uid=1, guid=GUID)))
    model.apply(parse_notify(notify_bytes(NIM_MODIFY, hwnd=2, uid=9, flags=NIF_TIP, tip="Otro texto", guid=GUID)))
    assert len(model) == 1 and model.visible()[0].tip == "Otro texto"


def test_icons_without_picture_or_of_dead_programs_are_not_shown():
    model = TrayModel()
    model.apply(parse_notify(notify_bytes(NIM_ADD, hwnd=1, flags=NIF_MESSAGE | NIF_TIP, hicon=0)))
    model.apply(parse_notify(notify_bytes(NIM_ADD, hwnd=2, hicon=0x77)))
    assert [i.hwnd for i in model.visible()] == [2]
    assert model.remove_dead(lambda hwnd: hwnd != 2)
    assert len(model) == 1 and model.visible() == []
    assert not model.remove_dead(lambda hwnd: True)


def test_click_messages_for_old_and_new_programs():
    old = TrayIcon(hwnd=1, uid=7, callback=0x8001)
    assert click_messages(old, LEFT, 100, 200) == [(7, WM_LBUTTONDOWN), (7, WM_LBUTTONUP)]
    assert click_messages(old, RIGHT, 100, 200) == [(7, WM_RBUTTONDOWN), (7, WM_RBUTTONUP)]
    assert click_messages(old, DOUBLE, 0, 0) == [(7, WM_LBUTTONDBLCLK), (7, WM_LBUTTONUP)]
    new = TrayIcon(hwnd=1, uid=7, callback=0x8001, version=4)
    position = (200 << 16) | 100
    assert click_messages(new, LEFT, 100, 200) == [
        (position, (7 << 16) | WM_LBUTTONDOWN), (position, (7 << 16) | WM_LBUTTONUP), (position, (7 << 16) | NIN_SELECT),
    ]  # fmt: skip
    assert click_messages(new, RIGHT, 100, 200)[-1] == (position, (7 << 16) | WM_CONTEXTMENU)


# -------------------------------------------------------------------- popup
def tray_with(count=3):
    return FakeTrayHost([parse_notify(notify_bytes(NIM_ADD, hwnd=100 + i, uid=i, tip=f"App {i}", hicon=0x50 + i)) for i in range(count)])


def test_tray_popup_lists_and_forwards_clicks(app, theme):
    host = tray_with(3)
    picture = QImage(32, 32, QImage.Format_ARGB32_Premultiplied)
    picture.fill(QColor(200, 30, 30))
    popup = TrayPopup(host, theme, image_for=lambda icon: picture)
    popup.open_over(QRect(1700, 1035, 40, 40), AREA)
    assert popup.isVisible() and len(popup.buttons) == 3 and popup.empty.isHidden()
    assert [b.toolTip() for b in popup.buttons] == ["App 0", "App 1", "App 2"]
    assert popup.y() + popup.height() <= 1035 and popup.x() + popup.width() <= 1920
    QTest.mouseClick(popup.buttons[1], Qt.RightButton)
    assert host.clicks[0][:2] == ((101, 1), RIGHT) and not popup.isVisible()
    popup.open_over(QRect(1700, 1035, 40, 40), AREA)
    QTest.mouseClick(popup.buttons[0], Qt.LeftButton)
    assert host.clicks[-1][:2] == ((100, 0), LEFT)


def test_tray_popup_keeps_pictures_until_they_change(app, theme):
    host = tray_with(1)
    asked = []
    popup = TrayPopup(host, theme, image_for=lambda icon: asked.append(icon.hicon) or None)
    popup.reload()
    popup.reload()
    assert asked == [0x50]  # asked once
    host.model.apply(parse_notify(notify_bytes(NIM_MODIFY, hwnd=100, uid=0, flags=NIF_ICON, hicon=0x99)))
    popup.reload()
    assert asked == [0x50, 0x99]


def test_empty_tray_popup(app, theme):
    popup = TrayPopup(FakeTrayHost(), theme)
    popup.reload()
    assert popup.buttons == [] and not popup.empty.isHidden()


# ------------------------------------------------------------------ weather
def test_weather_codes_in_spanish():
    assert describe(0, True) == ("Despejado", "sol") and describe(0, False) == ("Despejado", "luna")
    assert describe(63)[0] == "Lluvia" and describe(95)[1] == "tormenta" and describe(75)[1] == "nieve"
    assert describe(12345) == ("Tiempo", "nubes")
    assert Weather(-0.3, 0, True, "").degrees == "0 °C" and Weather(8.6, 0, True, "").degrees == "9 °C"


def test_weather_parsers_take_what_is_good_and_refuse_the_rest():
    assert parse_geocoding({"results": [{"latitude": 40.4, "longitude": -3.7, "name": "Madrid"}]}) == Place(40.4, -3.7, "Madrid")
    assert parse_geocoding({"results": []}) is None and parse_geocoding({}) is None and parse_geocoding("x") is None
    assert parse_ip_location({"latitude": 41.4, "longitude": 2.2, "city": "Barcelona"}) == Place(41.4, 2.2, "Barcelona")
    assert parse_ip_location({"error": True, "reason": "RateLimited"}) is None
    forecast = {"current": {"temperature_2m": 8.4, "weather_code": 0, "is_day": 0}}
    assert parse_forecast(forecast, "Madrid") == Weather(8.4, 0, False, "Madrid")
    assert parse_forecast({"current": {"temperature_2m": "8"}}) is None and parse_forecast(None) is None


def test_weather_urls():
    assert "name=San+Sebasti%C3%A1n" in geocoding_url(" San Sebastián ") and "language=es" in geocoding_url("x")
    url = forecast_url(Place(40.41678, -3.70379, "Madrid"))
    assert "latitude=40.4168" in url and "longitude=-3.7038" in url and "weather_code" in url


def fake_internet(calls):
    def fetch(url):
        calls.append(url)
        if "ipapi" in url:
            return {"latitude": 40.4, "longitude": -3.7, "city": "Madrid"}
        if "geocoding" in url:
            return {"results": [{"latitude": 43.3, "longitude": -2.0, "name": "Donostia"}]}
        return {"current": {"temperature_2m": 8.0, "weather_code": 1, "is_day": 1}}

    return fetch


def test_locate_by_city_or_by_connection():
    calls = []
    assert locate("", fake_internet(calls)).name == "Madrid" and "ipapi" in calls[-1]
    assert locate("Donostia", fake_internet(calls)).name == "Donostia" and "geocoding" in calls[-1]
    assert current_weather(Place(1, 2, "X"), fake_internet(calls)).text == "Poco nuboso"


def test_weather_service_updates_and_remembers_the_place(app):
    calls = []
    service = WeatherService(fake_internet(calls), threaded=False)
    seen = []
    service.updated.connect(seen.append)
    service.start("")
    assert seen and seen[-1].place == "Madrid" and seen[-1].degrees == "8 °C"
    assert service._timer.isActive() and service.problem == ""
    service.refresh()
    assert sum("ipapi" in url for url in calls) == 1  # the place is not looked up again
    service.set_city("Donostia")
    assert seen[-2] is None and seen[-1].place == "Donostia"  # the old weather goes away at once
    service.stop()
    assert not service._timer.isActive()


def test_weather_service_survives_no_internet(app):
    def offline(url):
        raise OSError("sin red")

    service = WeatherService(offline, threaded=False)
    seen = []
    service.updated.connect(seen.append)
    service.start("Madrid")
    assert seen == [] and service.weather is None and "Sin conexión" in service.problem
    assert not service.busy and service._timer.interval() < 10 * 60 * 1000  # tries again soon
    unknown = WeatherService(lambda url: {"results": []}, threaded=False)
    unknown.start("Ciudadinventada")
    assert "Ciudadinventada" in unknown.problem


def test_weather_service_in_a_thread(app):
    service = WeatherService(fake_internet([]))
    seen = []
    service.updated.connect(seen.append)
    service.start("")
    for _ in range(100):
        if seen:
            break
        QTest.qWait(20)
    assert seen and seen[0].place == "Madrid" and not service.busy


# ---------------------------------------------------------------- status
def test_network_and_battery_never_fail(monkeypatch):
    assert sysinfo.network_kind() in (sysinfo.WIFI, sysinfo.CABLE, sysinfo.OFFLINE)
    monkeypatch.setattr(sysinfo, "psutil", None)
    assert sysinfo.network_kind() == sysinfo.CABLE and sysinfo.battery() is None


def test_network_kind_from_adapters(monkeypatch):
    class Stats:
        def __init__(self, up):
            self.isup = up

    class FakePsutil:
        adapters = {}

        def net_if_stats(self):
            return self.adapters

    fake = FakePsutil()
    monkeypatch.setattr(sysinfo, "psutil", fake)
    fake.adapters = {"Wi-Fi": Stats(True), "Loopback Pseudo-Interface 1": Stats(True)}
    assert sysinfo.network_kind() == sysinfo.WIFI
    fake.adapters = {"Ethernet": Stats(True), "vEthernet (WSL)": Stats(True)}
    assert sysinfo.network_kind() == sysinfo.CABLE
    fake.adapters = {"Ethernet": Stats(False), "Loopback Pseudo-Interface 1": Stats(True), "vEthernet (WSL)": Stats(True)}
    assert sysinfo.network_kind() == sysinfo.OFFLINE


# ------------------------------------------------------------------ in the app
@pytest.fixture
def make(app, monkeypatch, tmp_path):
    monkeypatch.setattr(dock_module, "special_folder", lambda name: tmp_path / "vacio")
    created = []

    def _make(config=None, host=None, fetch=None, desktop=None):
        image = QImage(1920, 1080, QImage.Format_ARGB32_Premultiplied)
        image.fill(QColor(30, 30, 60))
        desktop = desktop or FakeDesktop()
        hosts = []

        def factory():
            made = host if host is not None else FakeTrayHost()
            hosts.append(made)
            return made

        lienzo = Lienzo(
            app,
            config if config is not None else Config(),
            save=lambda cfg: None,
            area=AREA,
            screen_rect=QRect(0, 0, 1920, 1080),
            grab=lambda: image,
            window_rects=lambda: [],
            desktop=desktop,
            tray_host_factory=factory,
            weather_fetch=fetch,
            weather_threaded=False,
            tray=False,
        )
        lienzo.layer._timer.stop()
        lienzo.hosts, lienzo.desktop = hosts, desktop
        created.append(lienzo)
        return lienzo

    yield _make
    for lienzo in created:
        lienzo._retry_timer.stop()
        lienzo._save_timer.stop()
        lienzo._tray_timer.stop()
        lienzo.weather.stop()
        lienzo.layer.stop()
        try:
            app.aboutToQuit.disconnect(lienzo.shutdown)
        except (RuntimeError, TypeError):
            pass
        for widget in list(lienzo.widgets.values()):
            if hasattr(widget, "_poll"):
                widget._poll.stop()
            widget.close()


def test_app_hosts_the_tray_while_it_replaces_the_taskbar(make):
    host = tray_with(2)
    lienzo = make(host=host)
    dock = lienzo.widgets[DOCK]
    assert host.started and lienzo.tray_host is host
    assert not dock.tray_button.isHidden() and dock.tray_host is host
    for _ in range(8):
        lienzo._tend_tray()
    assert host.kept_on_top == 8 and host.tidied == 1  # placement often, cleaning now and then
    dock.show()
    QTest.mouseClick(dock.tray_button, Qt.LeftButton)
    assert dock._tray_popup.isVisible() and len(dock._tray_popup.buttons) == 2

    lienzo.set_replace_taskbar(False)  # back to the Windows taskbar: the icons go back too
    assert not host.started and host.stopped == 1 and lienzo.tray_host is None
    assert dock.tray_host is None and dock.tray_button.isHidden()
    lienzo.set_replace_taskbar(True)
    assert lienzo.tray_host is host and host.started


def test_tray_can_be_left_to_windows(make):
    lienzo = make(Config(tray_icons=False, widgets=default_layout(AREA)))
    assert lienzo.hosts == [] and lienzo.tray_host is None
    lienzo.set_tray_icons(True)
    assert lienzo.tray_host is not None
    lienzo.set_tray_icons(False)
    assert lienzo.tray_host is None and lienzo.hosts[0].stopped == 1


def test_a_tray_host_that_cannot_start_is_dropped(make):
    class Broken(FakeTrayHost):
        def start(self):
            return False

    lienzo = make(host=Broken())
    assert lienzo.tray_host is None and lienzo.widgets[DOCK].tray_button.isHidden()


def test_tray_changes_reach_an_open_popup(make):
    host = tray_with(1)
    lienzo = make(host=host)
    dock = lienzo.widgets[DOCK]
    dock.show()
    dock.toggle_tray_popup()
    host.model.apply(parse_notify(notify_bytes(NIM_ADD, hwnd=999, uid=3, hicon=0x88)))
    host.on_change()  # as the Windows window procedure does
    QTest.qWait(10)
    assert len(dock._tray_popup.buttons) == 2


def test_shutdown_gives_the_tray_back(make):
    lienzo = make()
    host = lienzo.tray_host
    lienzo.shutdown()
    assert host.stopped == 1 and lienzo.tray_host is None


def test_weather_appears_at_the_left_of_the_bar(make):
    lienzo = make(fetch=fake_internet([]))
    dock = lienzo.widgets[DOCK]
    assert not dock.weather_button.isHidden()
    assert dock.weather_button.lines == ("8 °C", "Poco nuboso")
    dock.show()
    dock._row.activate()
    assert dock.weather_button.x() < dock.start_button.x()
    lienzo.set_weather_enabled(False)
    assert dock.weather_button.isHidden() and not lienzo.weather._timer.isActive()


def test_weather_city_from_the_panel(make):
    calls = []
    lienzo = make(fetch=fake_internet(calls))
    lienzo.open_panel()
    panel = lienzo.panel
    assert "Madrid" in panel.weather_status.text()
    panel.city_edit.setText("Donostia")
    panel.city_edit.editingFinished.emit()
    assert lienzo.config.weather_city == "Donostia"
    assert "Donostia" in panel.weather_status.text() and "geocoding" in calls[-2]
    panel.weather_switch.click()
    assert not lienzo.config.weather and not panel.city_edit.isEnabled() and panel.weather_status.text() == "Apagado"
    panel.close()


def test_right_click_on_the_bar_opens_lienzo_menu(make, monkeypatch):
    lienzo = make()
    shown = []
    monkeypatch.setattr(lienzo.menu, "popup", lambda position: shown.append(position))
    dock = lienzo.widgets[DOCK]
    dock.menu_requested.emit(QPoint(10, 1050))
    assert shown == [QPoint(10, 1050)]
    assert lienzo.menu.actions()[0].text() == "Panel de control…"


def test_new_settings_are_saved(tmp_path):
    path = tmp_path / "c.json"
    save_config(Config(tray_icons=False, weather=False, weather_city="Bilbao"), path)
    loaded = load_config(path)
    assert (loaded.tray_icons, loaded.weather, loaded.weather_city) == (False, False, "Bilbao")
    path.write_text('{"weather_city": 5}', encoding="utf-8")
    assert load_config(path).weather_city == "" and load_config(path).tray_icons is True


def test_guardian_sends_the_tray_icons_back_to_windows():
    from lienzo.core import guardian

    desktop = FakeDesktop()
    guardian.restore(desktop)
    assert desktop.broadcasts == 1
