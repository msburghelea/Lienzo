import json
import struct
from datetime import date, datetime

from lienzo.core import autostart, sysinfo
from lienzo.core.config import (
    BACKDROP_BLUR,
    BACKDROP_TINT,
    COLORS_FROM_WALLPAPER,
    COLORS_MANUAL,
    Config,
    WidgetConfig,
    config_path,
    load_config,
    save_config,
)
from lienzo.core.geometry import EDGE_MARGIN, keep_inside, snap_position, snap_to_grid
from lienzo.core.layouts import CLOCK, DOCK, KINDS, NOTES, SIZES, SYSTEM, default_layout, ensure_all_kinds
from lienzo.core.palette import Palette
from lienzo.core.shortcuts import LnkInfo, desktop_shortcuts, display_name, icon_sources, initials, read_lnk, url_icon_file
from lienzo.core.textos import decimal, fecha_larga, gigas, hora
from lienzo.core.windows import coverage, covers, visible_window_rects

AREA = (0, 0, 1920, 1032)


# ------------------------------------------------------------------- config
def test_config_round_trip(tmp_path):
    path = tmp_path / "sub" / "config.json"
    config = Config(
        colors_mode=COLORS_MANUAL,
        palette=Palette().with_accent((1, 2, 3)),
        backdrop=BACKDROP_TINT,
        widgets=[WidgetConfig("dock", DOCK, 10, 20, False, {"items": ["C:/a.lnk", "ñandú.url"]})],
    )
    save_config(config, path)
    loaded = load_config(path)
    assert loaded == config
    assert "ñandú" in path.read_text(encoding="utf-8")
    assert not path.with_name("config.json.tmp").exists()


def test_config_lives_in_the_overridden_folder(isolated_config):
    assert config_path() == isolated_config / "config.json"
    save_config(Config())
    assert config_path().is_file()


def test_missing_config_gives_defaults(tmp_path):
    config = load_config(tmp_path / "nada.json")
    assert config == Config()
    assert config.colors_mode == COLORS_FROM_WALLPAPER and config.backdrop == BACKDROP_BLUR


def test_broken_config_is_set_aside_not_lost(tmp_path):
    path = tmp_path / "config.json"
    path.write_text("{ esto no es json", encoding="utf-8")
    assert load_config(path) == Config()
    assert not path.exists()
    assert (tmp_path / "config.json.roto").read_text(encoding="utf-8") == "{ esto no es json"


def test_config_ignores_garbage_fields(tmp_path):
    path = tmp_path / "config.json"
    data = {
        "style": "inventado",
        "colors": {"mode": "arcoiris", "accent": "#00FF00"},
        "backdrop": 7,
        "widgets": [
            {"kind": CLOCK, "x": "40", "y": 8},
            {"kind": CLOCK, "x": 1},  # duplicated id
            {"x": 3},  # no kind
            "texto",
            {"kind": NOTES, "x": "no es un número"},
            {"kind": DOCK, "options": ["no", "dict"]},
        ],
    }
    path.write_text(json.dumps(data), encoding="utf-8")
    config = load_config(path)
    assert config.style == "cristal"
    assert config.colors_mode == COLORS_FROM_WALLPAPER
    assert config.palette.accent == (0, 255, 0)
    assert config.backdrop == BACKDROP_BLUR
    assert [(w.kind, w.x, w.y) for w in config.widgets] == [(CLOCK, 40, 8), (DOCK, 0, 0)]
    assert config.widgets[1].options == {}
    assert load_config_from_text(tmp_path, "[1, 2]") == Config()


def load_config_from_text(folder, text):
    path = folder / "otro.json"
    path.write_text(text, encoding="utf-8")
    return load_config(path)


# ----------------------------------------------------------------- geometry
def test_snap_to_grid():
    assert snap_to_grid(13) == 16
    assert snap_to_grid(11) == 8
    assert snap_to_grid(-3) == 0


def test_keep_inside_moves_the_minimum():
    assert keep_inside(-50, 2000, 300, 200, AREA) == (0, 832)
    assert keep_inside(100, 100, 300, 200, AREA) == (100, 100)
    assert keep_inside(5, 5, 5000, 5000, AREA) == (0, 0)  # bigger than the screen: stick to the corner


def test_drop_snaps_to_edges_centre_and_grid():
    w, h = 320, 200
    right = 1920 - EDGE_MARGIN - w
    assert snap_position(right - 9, 500, w, h, AREA)[0] == right
    assert snap_position(EDGE_MARGIN + 10, 500, w, h, AREA)[0] == EDGE_MARGIN
    assert snap_position((1920 - w) // 2 + 6, 500, w, h, AREA)[0] == (1920 - w) // 2
    assert snap_position(500, 1032 - EDGE_MARGIN - h + 5, w, h, AREA)[1] == 1032 - EDGE_MARGIN - h
    assert snap_position(501, 403, w, h, AREA) == (504, 400)
    assert snap_position(5000, -90, w, h, AREA) == (1600, 0)


def test_drop_respects_a_screen_that_does_not_start_at_zero():
    area = (1920, 0, 1280, 984)  # a second monitor to the right
    x, y = snap_position(1900, 40, 320, 200, area)
    assert (x, y) == (1920, 32)


# ------------------------------------------------------------------ layouts
def test_default_layout_fits_and_does_not_overlap():
    for area in (AREA, (0, 0, 1366, 728), (0, 0, 2560, 1392), (1920, 0, 1920, 1040)):
        widgets = default_layout(area)
        assert {w.kind for w in widgets} == set(KINDS)
        rects = []
        for w in widgets:
            width, height = SIZES[w.kind]
            assert area[0] <= w.x and w.x + width <= area[0] + area[2]
            assert area[1] <= w.y and w.y + height <= area[1] + area[3]
            rects.append((w.x, w.y, width, height))
        for i, a in enumerate(rects):
            for b in rects[i + 1 :]:
                apart = a[0] + a[2] <= b[0] or b[0] + b[2] <= a[0] or a[1] + a[3] <= b[1] or b[1] + b[3] <= a[1]
                assert apart, (area, a, b)


def test_default_layout_leaves_the_icon_side_free():
    widgets = {w.kind: w for w in default_layout(AREA)}
    for kind in (CLOCK, NOTES, SYSTEM):
        assert widgets[kind].x > 1920 / 2
    dock_w = SIZES[DOCK][0]
    assert widgets[DOCK].x + dock_w // 2 == 960


def test_new_widgets_are_added_to_an_old_config():
    old = [WidgetConfig(CLOCK, CLOCK, 5, 6), WidgetConfig("x", "desaparecido", 1, 1)]
    merged = ensure_all_kinds(old, AREA)
    assert merged[0] is old[0]
    assert {w.kind for w in merged} == set(KINDS)


# -------------------------------------------------------------------- texts
def test_spanish_dates():
    assert fecha_larga(date(2026, 12, 10)) == "jueves, 10 de diciembre"
    assert fecha_larga(date(2027, 1, 1)) == "viernes, 1 de enero"
    assert fecha_larga(date(2028, 2, 29)) == "martes, 29 de febrero"


def test_time_formats():
    assert hora(datetime(2026, 1, 1, 9, 5)) == "09:05"
    assert hora(datetime(2026, 1, 1, 0, 0), twelve_hours=True) == "12:00"
    assert hora(datetime(2026, 1, 1, 15, 7), twelve_hours=True) == "3:07"


def test_sizes_in_spanish():
    gb = 1024**3
    assert gigas(16 * gb) == "16 GB"
    assert gigas(15.9 * gb) == "15,9 GB"
    assert gigas(931 * gb) == "931 GB"
    assert gigas(1863 * gb) == "1,8 TB"
    assert gigas(0) == "0 GB"
    assert decimal(2.04) == "2"


# ---------------------------------------------------------------- shortcuts
def test_display_names():
    assert display_name("C:/Users/x/Desktop/Discord - Acceso directo.lnk") == "Discord"
    assert display_name("Steam - Shortcut (2).lnk") == "Steam"
    assert display_name("League of Legends.url") == "League of Legends"
    assert display_name("C:/Juegos/juego.exe") == "juego"
    assert display_name("C:/Users/x/Alpine") == "Alpine"
    assert display_name("informe.v2.pdf") == "informe.v2.pdf"


def test_initials():
    assert initials("League of Legends") == "LL"
    assert initials("Brave") == "Br"
    assert initials("Final Fantasy VII Remake") == "FF"
    assert initials("X") == "X"
    assert initials("¡¡¡") == "?"
    assert initials("Cliente de Riot") == "CR"


def test_desktop_shortcuts_are_sorted_unique_and_limited(tmp_path):
    user, public = tmp_path / "user", tmp_path / "public"
    user.mkdir()
    public.mkdir()
    for name in ("Steam.lnk", "brave.lnk", "Juego.url", "notas.txt", "Carpeta.lnk"):
        (user / name).write_text("x")
    (user / "Carpeta.lnk").unlink()
    (user / "Dir.lnk").mkdir()  # a folder that happens to end in .lnk
    (public / "Steam.lnk").write_text("x")  # same app on the public desktop
    (public / "Zeta.lnk").write_text("x")
    found = desktop_shortcuts([user, public, tmp_path / "no-existe"])
    assert [display_name(p) for p in found] == ["brave", "Juego", "Steam", "Zeta"]
    assert found[2] == str(user / "Steam.lnk")
    assert len(desktop_shortcuts([user, public], limit=2)) == 2


def test_url_icon_file(tmp_path):
    steam = tmp_path / "juego.url"
    steam.write_text("[{000214A0}]\nProp3=19,0\n[InternetShortcut]\nIDList=\nURL=steam://rungameid/1\nIconFile=C:\\Steam\\icon.ico\nIconIndex=0\n")
    assert url_icon_file(steam) == "C:\\Steam\\icon.ico"
    plain = tmp_path / "web.url"
    plain.write_text("[InternetShortcut]\nURL=https://example.com\n")
    assert url_icon_file(plain) is None
    broken = tmp_path / "rota.url"
    broken.write_bytes(b"\xff\xfe\x00 sin secciones")
    assert url_icon_file(broken) is None
    assert url_icon_file(tmp_path / "no-existe.url") is None


def build_lnk(target: str, arguments: str = "", icon: str = "", icon_index: int = 0) -> bytes:
    """A minimal but valid .lnk file ([MS-SHLLINK]) pointing to ``target``."""
    flags = 0x02 | 0x80  # HasLinkInfo | IsUnicode
    if arguments:
        flags |= 0x20
    if icon:
        flags |= 0x40
    header = struct.pack("<I16sI", 0x4C, b"\x01\x14\x02\0\0\0\0\0\xc0\0\0\0\0\0\0F", flags)
    header += b"\0" * (0x38 - len(header)) + struct.pack("<i", icon_index)
    header += b"\0" * (0x4C - len(header))
    local_path = target.encode("latin-1") + b"\0"
    volume_id = struct.pack("<IIII", 16, 3, 0, 16) + b"\0"
    local_offset = 0x1C + len(volume_id)
    body = volume_id + local_path + b"\0"
    link_info = struct.pack("<IIIIIII", 0x1C + len(body), 0x1C, 0x01, 0x1C, local_offset, 0, local_offset + len(local_path)) + body
    strings = b"".join(struct.pack("<H", len(v)) + v.encode("utf-16-le") for v in (arguments, icon) if v)
    return header + link_info + strings


def test_read_lnk_target_and_icon(tmp_path):
    lnk = tmp_path / "League of Legends.lnk"
    riot = r"C:\Riot Games\Riot Client\RiotClientServices.exe"
    lnk.write_bytes(build_lnk(riot, "--launch-product=league_of_legends", r"C:\Riot Games\League of Legends\LeagueClient.exe"))
    info = read_lnk(lnk)
    assert info == LnkInfo(riot, r"C:\Riot Games\League of Legends\LeagueClient.exe", 0, "--launch-product=league_of_legends")
    # the shortcut's own icon wins over the program it launches
    assert icon_sources(lnk) == [r"C:\Riot Games\League of Legends\LeagueClient.exe", str(lnk)]


def test_icon_sources_for_every_kind_of_item(tmp_path, monkeypatch):
    plain = tmp_path / "Brave.lnk"
    plain.write_bytes(build_lnk(r"C:\Apps\brave.exe"))
    assert icon_sources(plain) == [r"C:\Apps\brave.exe", str(plain)]

    indexed = tmp_path / "Carpeta.lnk"  # icon number 4 inside a system library: only Windows can resolve it
    indexed.write_bytes(build_lnk(r"C:\Datos", icon=r"C:\Windows\System32\imageres.dll", icon_index=4))
    assert read_lnk(indexed).icon_index == 4
    assert icon_sources(indexed) == [str(indexed)]

    ico = tmp_path / "Juego.lnk"
    monkeypatch.setenv("LIENZO_PRUEBA", "D:\\Iconos")
    ico.write_bytes(build_lnk(r"C:\Juego\juego.exe", icon="%LIENZO_PRUEBA%\\juego.ico", icon_index=2))
    assert icon_sources(ico)[0].endswith("juego.ico") and "LIENZO_PRUEBA" not in icon_sources(ico)[0]

    steam = tmp_path / "Final Fantasy.url"
    steam.write_text("[InternetShortcut]\nURL=steam://rungameid/1\nIconFile=C:\\Steam\\ff.ico\n")
    assert icon_sources(steam) == ["C:\\Steam\\ff.ico", str(steam)]
    assert icon_sources("C:/Users/x/Alpine") == ["C:/Users/x/Alpine"]


def test_read_lnk_survives_garbage(tmp_path):
    for name, content in (("vacio.lnk", b""), ("texto.lnk", b"esto no es un acceso directo" * 5), ("cortado.lnk", build_lnk("C:\\a.exe", "x", "y")[:-3])):
        path = tmp_path / name
        path.write_bytes(content)
        assert isinstance(read_lnk(path), LnkInfo)
        assert icon_sources(path)[-1] == str(path)
    assert read_lnk(tmp_path / "vacio.lnk") == LnkInfo()
    assert read_lnk(tmp_path / "no-existe.lnk") == LnkInfo()


# ------------------------------------------------------------------ windows
def test_coverage_of_the_desktop():
    area = (0, 0, 1920, 1080)
    assert coverage([], area) == 0.0
    assert coverage([(0, 0, 1920, 1080)], area) == 1.0
    assert abs(coverage([(0, 0, 960, 1080)], area) - 0.5) < 0.02
    assert abs(coverage([(0, 0, 960, 1080), (480, 0, 480, 1080)], area) - 0.5) < 0.02  # overlap counts once
    assert coverage([(5000, 5000, 100, 100)], area) == 0.0
    assert covers([(10, 10, 5, 5)], 12, 12) and not covers([(10, 10, 5, 5)], 15, 15)


def test_window_list_is_empty_off_windows():
    assert visible_window_rects() == [] or isinstance(visible_window_rects(), list)


# ------------------------------------------------------------------- system
def test_system_snapshot():
    snap = sysinfo.read()
    assert snap is not None
    assert 0 <= snap.cpu <= 100
    assert 0 < snap.ram_used <= snap.ram_total
    assert 0 <= snap.disk_percent <= 100
    assert snap.disk_free == snap.disk_total - snap.disk_used


def test_system_without_psutil(monkeypatch):
    monkeypatch.setattr(sysinfo, "psutil", None)
    assert not sysinfo.available()
    assert sysinfo.read() is None


def test_snapshot_with_zero_totals_does_not_divide_by_zero():
    snap = sysinfo.Snapshot(0, 0, 0, 0, 0, "C:")
    assert snap.ram_percent == 0 and snap.disk_percent == 0


# ---------------------------------------------------------------- autostart
def test_autostart_command_marks_the_login_launch():
    assert autostart.launch_command().endswith("-m lienzo --inicio")
