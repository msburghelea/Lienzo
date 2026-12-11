"""The demo video and GIFs of the README (requires ffmpeg and numpy): python scripts/crear_video.py

Everything is drawn offscreen over the demo wallpaper (``crear_capturas.py``),
with invented data, so nobody's files or screen end up in the video.

    docs/lienzo-demo.mp4      1920x1080, for LinkedIn and the release page
    docs/plantillas.gif       templates, one after another
    docs/menu.gif             the Lienzo menu dropping down
    docs/panel-estilo.gif     the control panel wearing each style
"""

from __future__ import annotations

import os
import subprocess
import sys
import tempfile
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
sys.path.insert(0, str(ROOT / "scripts"))
os.environ.setdefault("LIENZO_CONFIG_DIR", tempfile.mkdtemp(prefix="lienzo-video-"))
os.environ.setdefault("LIENZO_TRASH", tempfile.mkdtemp(prefix="lienzo-papelera-"))

import numpy as np  # noqa: E402
import preview  # noqa: E402
from PySide6.QtCore import QPoint, QRect, QRectF, Qt  # noqa: E402
from PySide6.QtGui import QColor, QFont, QImage, QPainter, QPainterPath  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

from lienzo.app import Lienzo  # noqa: E402
from lienzo.core import catalog, extras  # noqa: E402
from lienzo.core.config import Config  # noqa: E402
from lienzo.core.desktop import LIENZO_ICON, WindowInfo  # noqa: E402
from lienzo.core.sysinfo import Snapshot  # noqa: E402
from lienzo.core.weather import Day, Weather  # noqa: E402

W, H, FPS, BAR = 1920, 1080, 30, 48
DOCS = ROOT / "docs"
NOW = datetime(2026, 12, 11, 9, 41)
TODAY = NOW.date()


class DemoDesktop(preview.DemoDesktop):
    """The invented programs, plus Lienzo's own panel while it is open."""

    panel_open = False

    def list_windows(self) -> list[WindowInfo]:
        windows = super().list_windows()
        return [*windows, WindowInfo(9, "Lienzo", LIENZO_ICON)] if self.panel_open else windows

    def foreground_window(self) -> int:
        return 9 if self.panel_open else super().foreground_window()


class Stage:
    """One Lienzo, set up with invented files, programs and numbers."""

    def __init__(self, wallpaper: Path) -> None:
        self.app = QApplication.instance() or QApplication([])
        self.wallpaper = QImage(str(wallpaper)).convertToFormat(QImage.Format_ARGB32_Premultiplied)
        self.photos = Path(tempfile.mkdtemp(prefix="lienzo-fotos-"))
        for index, (x, y) in enumerate(((900, 420), (200, 600), (1300, 700))):
            self.wallpaper.copy(x, y, 520, 360).save(str(self.photos / f"foto{index}.jpg"))
        self.desktop_folder = Path(tempfile.mkdtemp(prefix="lienzo-escritorio-"))
        for name in preview.DEMO_DESKTOP:
            (self.desktop_folder / name).mkdir() if "." not in name else (self.desktop_folder / name).write_text("x", encoding="utf-8")
        self.demo = DemoDesktop()
        self.lienzo = Lienzo(
            self.app, Config(weather=False), save=lambda _c: None, area=(0, 0, W, H - BAR), screen_rect=QRect(0, 0, W, H),
            grab=lambda: self.wallpaper, window_rects=lambda: [], tray=False, desktop=self.demo,
        )  # fmt: skip
        self.lienzo._save_timer.stop()
        self.dress()

    def dress(self) -> None:
        """Invented data in every widget on screen (call again after a template adds widgets)."""
        lienzo = self.lienzo
        self.app.processEvents()  # new widgets ask for their data on the next turn of the loop: let them, then overwrite it
        weather = Weather(8.4, 1, True, "Madrid", tuple(Day(TODAY + timedelta(days=i), code, hi, lo) for i, (code, hi, lo) in enumerate(
            ((1, 12, 4), (3, 10, 5), (61, 9, 6), (2, 11, 3), (0, 13, 2)))))  # fmt: skip
        for kind, widget in lienzo.widgets.items():
            for name in ("_poll", "_timer", "_ticker"):
                if hasattr(widget, name):
                    getattr(widget, name).stop()
            if kind == "dock":
                widget.cfg.options["items"] = list(preview.DEMO_DOCK)
                widget._rebuild()
                widget.set_strip(QRect(0, H - BAR, W, BAR))
                widget.set_tray_host(preview.DemoTray())
                widget.set_weather(weather)
                widget.status_button.network, widget.status_button.power = "wifi", None
                widget.refresh_windows()
                widget.clock_button._now = lambda: NOW
                widget.clock_button.refresh()
            elif kind == "escritorio" and widget.view.root != self.desktop_folder:
                widget.cfg.options["folder"] = str(self.desktop_folder)
                widget.view.extra_roots = []
                widget.view.set_root(self.desktop_folder)
            elif kind == "reloj":
                widget._now = lambda: NOW
                widget.refresh()
            elif kind == "notas":
                widget.editor.setPlainText("Subir Lienzo 1.2 a GitHub\nPost de LinkedIn con el vídeo\nRepasar COBOL: PERFORM y PIC")
                widget._save_timer.stop()
            elif kind == "sistema":
                widget.show_snapshot(Snapshot(23, int(9.8 * 1024**3), 16 * 1024**3, 412 * 1024**3, 931 * 1024**3, "C:"))
                for meter in widget.meters.values():
                    meter._animation.stop()
                    meter._shown = meter.value()
            elif kind == "prevision":
                widget.set_weather(weather)
            elif kind == "calendario":
                widget.today = lambda: TODAY
                widget.refresh()
            elif kind == "red":
                for down, up in ((1.2e6, 2e5), (3.4e6, 4e5), (2.1e6, 3e5), (5.8e6, 6e5), (4.4e6, 5e5)):
                    widget.show_rates(down, up)
            elif kind == "discos":
                widget.show_disks([catalog.Disk("C:", 519 * 1024**3, 931 * 1024**3), catalog.Disk("E:", 610 * 1024**3, 1863 * 1024**3)])
            elif kind == "analogico":
                widget._now = lambda: NOW
            elif kind == "mundial":
                widget.now = lambda: datetime(2026, 12, 11, 9, 41, tzinfo=timezone(timedelta(hours=1)))
                widget.refresh()
            elif kind == "cuenta":
                widget.today = lambda: TODAY
                widget.set_target("Vacaciones", date(2026, 12, 23))
            elif kind == "frase":
                widget.today = lambda: TODAY
                widget.refresh()
            elif kind == "agua":
                widget.today = lambda: TODAY
                widget.cfg.options.update({"fecha": TODAY.isoformat(), "vasos": 5})
                widget.refresh()
            elif kind == "habitos":
                widget.today = lambda: TODAY
                days = [(TODAY - timedelta(days=i)).isoformat() for i in range(4)]
                widget.cfg.options["habitos"] = {"Agua": days, "Ejercicio": days[1:2], "Leer": days[:2]}
                widget.rebuild()
            elif kind == "fotos":
                widget.set_folder(self.photos)
            elif kind == "lanzador":
                widget.set_items(["C:/Apps/Brave.lnk", "C:/Apps/Discord.lnk", "C:/Apps/Steam.lnk", "C:/Apps/Blender.lnk", "C:/Apps/Spotify.lnk", "C:/Apps/Code.lnk"])
            elif kind == "musica":
                widget.show_playing(extras.Playing("Nuvole bianche", "Ludovico Einaudi", "Spotify"))
            elif kind == "pomodoro":
                widget.refresh()
        self.app.processEvents()

    def template(self, template_id: str) -> None:
        self.lienzo.apply_template(template_id)
        self.lienzo._save_timer.stop()
        self.dress()

    def desktop(self) -> QImage:
        """The wallpaper with every widget on it."""
        self.app.processEvents()
        canvas = QImage(self.wallpaper)
        painter = QPainter(canvas)
        for widget in self.lienzo.widgets.values():
            if widget.isVisible() or widget.cfg.visible:
                widget.render(painter, QPoint(widget.x(), widget.y()))
        painter.end()
        return canvas


# ----------------------------------------------------------------- drawing
def caption(image: QImage, text: str, *, alpha: float = 1.0) -> QImage:
    """A quiet label at the top, so the video reads with the sound off."""
    if alpha <= 0:
        return image
    out = QImage(image)
    painter = QPainter(out)
    painter.setRenderHint(QPainter.Antialiasing)
    painter.setOpacity(alpha)
    font = QFont("Inter", 22)
    font.setWeight(QFont.Medium)
    painter.setFont(font)
    width = painter.fontMetrics().horizontalAdvance(text) + 56
    box = QRectF((W - width) / 2, 36, width, 60)
    path = QPainterPath()
    path.addRoundedRect(box, 30, 30)
    painter.fillPath(path, QColor(22, 24, 22, 215))
    painter.setPen(QColor(240, 238, 232))
    painter.drawText(box, Qt.AlignCenter, text)
    painter.end()
    return out


def end_card(image: QImage) -> QImage:
    out = QImage(image)
    painter = QPainter(out)
    painter.setRenderHint(QPainter.Antialiasing)
    painter.fillRect(out.rect(), QColor(16, 18, 16, 200))
    painter.setPen(QColor(244, 240, 232))
    title = QFont("Space Grotesk", 120)
    title.setWeight(QFont.Bold)
    painter.setFont(title)
    painter.drawText(QRectF(0, 330, W, 180), Qt.AlignCenter, "Lienzo")
    painter.setFont(QFont("Inter", 30))
    painter.setPen(QColor(214, 206, 190))
    painter.drawText(QRectF(0, 520, W, 60), Qt.AlignCenter, "Tu escritorio de Windows, a tu manera")
    painter.setFont(QFont("Inter", 24))
    painter.setPen(QColor(170, 176, 164))
    painter.drawText(QRectF(0, 600, W, 50), Qt.AlignCenter, "Código abierto · Python + Qt · github.com/msburghelea/Lienzo")
    painter.end()
    return out


def array(image: QImage) -> np.ndarray:
    image = image.convertToFormat(QImage.Format_RGB888)
    return np.frombuffer(image.constBits(), np.uint8).reshape(image.height(), image.bytesPerLine())[:, : image.width() * 3].reshape(image.height(), image.width(), 3).copy()


class Film:
    """Frames straight into ffmpeg; crossfades blended here."""

    def __init__(self, path: Path) -> None:
        self.path = path
        self.temp = path.with_name(path.stem + ".tmp.mp4")
        self.proc = subprocess.Popen(
            ["ffmpeg", "-y", "-loglevel", "error", "-f", "rawvideo", "-pix_fmt", "rgb24", "-s", f"{W}x{H}", "-r", str(FPS), "-i", "-",
             "-c:v", "libx264", "-preset", "veryfast", "-crf", "18", "-pix_fmt", "yuv420p", "-movflags", "+faststart", str(self.temp)],
            stdin=subprocess.PIPE,
        )  # fmt: skip
        self.last: np.ndarray | None = None
        self.count = 0

    def frame(self, picture: np.ndarray) -> None:
        self.proc.stdin.write(picture.tobytes())
        self.last = picture
        self.count += 1

    def hold(self, picture: np.ndarray, seconds: float) -> None:
        for _ in range(round(seconds * FPS)):
            self.frame(picture)

    def fade_to(self, picture: np.ndarray, seconds: float = 0.45) -> None:
        start = self.last if self.last is not None else picture
        steps = max(1, round(seconds * FPS))
        for step in range(1, steps + 1):
            t = step / steps
            t = t * t * (3 - 2 * t)  # smoothstep
            self.frame((start.astype(np.float32) * (1 - t) + picture.astype(np.float32) * t).astype(np.uint8))

    def close(self) -> None:
        self.proc.stdin.close()
        if self.proc.wait() != 0:
            raise SystemExit("ffmpeg falló")
        self.temp.replace(self.path)
        print(f"{self.path}  {self.count / FPS:.1f} s")


# ------------------------------------------------------------------ scenes
TEMPLATES = (("productividad", "Plantilla Productividad"), ("estudio", "Plantilla Estudio"), ("hacker", "Plantilla Terminal"),
             ("bienestar", "Plantilla Bienestar"), ("retro", "Plantilla Retro 95"), ("minimal", "Plantilla Minimalista"))  # fmt: skip
PANEL_STYLES = (("cristal", "El panel se viste con tu estilo"), ("papel", "Papel"), ("brutalista", "Brutalista"), ("terminal", "Terminal"))


def scene_templates(stage: Stage, film: Film, gif_frames: list) -> None:
    for index, (template, label) in enumerate(TEMPLATES):
        stage.template(template)
        picture = array(caption(stage.desktop(), label))
        if index == 0:
            film.fade_to(picture, 0.6)
        else:
            film.fade_to(picture)
        film.hold(picture, 1.7)
        gif_frames.append(picture)


def scene_menu(stage: Stage, film: Film) -> list[np.ndarray]:
    """The Lienzo menu, dropping down like a game menu, then moving through it."""
    lienzo = stage.lienzo
    stage.template("productividad")
    lienzo.set_nav_style("sao")
    base = caption(stage.desktop(), "Menú de Lienzo · Ctrl + Alt + Espacio")
    navigator = lienzo.navigator()
    navigator.open_menu(lienzo.menu_sections(), QPoint(760, 230))
    navigator._drop.stop()
    where = QPoint(760, 230)
    frames = []

    def shot(progress: float, selected: int = 0, row: int = -1) -> np.ndarray:
        navigator.progress, navigator.selected, navigator.hover_row = progress, selected, row
        navigator._icons = {}
        canvas = QImage(base)
        painter = QPainter(canvas)
        navigator.render(painter, where)
        painter.end()
        return array(canvas)

    film.fade_to(array(base), 0.4)
    film.hold(array(base), 0.3)
    for step in range(1, 16):  # 0.5 s drop
        t = step / 15
        picture = shot(1 - (1 - t) ** 3)
        film.frame(picture)
        frames.append(picture)
    for selected, row in ((0, -1), (0, 0), (0, 1), (0, 2), (1, -1), (1, 0), (1, 1), (2, -1), (2, 0)):
        picture = shot(1.0, selected, row)
        film.hold(picture, 0.38)
        frames.extend([picture] * 4)
    navigator.close()
    return frames


def scene_panel(stage: Stage, film: Film) -> list[np.ndarray]:
    lienzo = stage.lienzo
    lienzo.open_panel("apariencia")
    panel = lienzo.panel
    panel.resize(1100, 720)
    stage.demo.panel_open = True  # the panel shows up in the bar, like any program
    frames = []
    for style, label in PANEL_STYLES:
        lienzo.set_style(style)
        stage.dress()
        lienzo.open_panel("apariencia")
        stage.app.processEvents()
        canvas = stage.desktop()
        painter = QPainter(canvas)
        painter.setRenderHint(QPainter.Antialiasing)
        where = QPoint((W - panel.width()) // 2, (H - BAR - panel.height()) // 2 + 20)
        painter.fillRect(QRect(where.x() + 6, where.y() + 10, panel.width(), panel.height()), QColor(0, 0, 0, 70))  # a soft lift
        painter.drawImage(where, panel.grab().toImage())
        painter.end()
        picture = array(caption(canvas, label))
        film.fade_to(picture)
        film.hold(picture, 1.5)
        frames.append(picture)
    panel.close()
    stage.demo.panel_open = False
    return frames


def gif(frames: list[np.ndarray], path: Path, *, hold: int, width: int = 960, fps: int = 12) -> None:
    """A small looping GIF: each still is held ``hold`` frames (motion frames pass once)."""
    with tempfile.TemporaryDirectory() as temp:
        raw = Path(temp) / "in.mp4"
        proc = subprocess.Popen(
            ["ffmpeg", "-y", "-loglevel", "error", "-f", "rawvideo", "-pix_fmt", "rgb24", "-s", f"{W}x{H}", "-r", str(fps), "-i", "-",
             "-c:v", "libx264", "-preset", "veryfast", "-crf", "14", "-pix_fmt", "yuv444p", str(raw)],
            stdin=subprocess.PIPE,
        )  # fmt: skip
        for picture in frames:
            for _ in range(hold):
                proc.stdin.write(picture.tobytes())
        proc.stdin.close()
        proc.wait()
        subprocess.run(
            ["ffmpeg", "-y", "-loglevel", "error", "-i", str(raw), "-vf",
             f"scale={width}:-1:flags=lanczos,split[a][b];[a]palettegen=max_colors=200:stats_mode=diff[p];[b][p]paletteuse=dither=sierra2_4a",
             "-loop", "0", str(path)],
            check=True,
        )  # fmt: skip
    print(f"{path}  {path.stat().st_size // 1024} KB")


def main() -> None:
    background = DOCS / "fondo-demo.jpg"
    if not background.exists():
        import crear_capturas

        crear_capturas.wallpaper().save(background, quality=90)
    stage = Stage(background)
    film = Film(DOCS / "lienzo-demo.mp4")
    template_stills: list[np.ndarray] = []
    film.hold(array(QImage(stage.wallpaper).convertToFormat(QImage.Format_RGB888)), 0.4)
    scene_templates(stage, film, template_stills)
    menu_frames = scene_menu(stage, film)
    panel_stills = scene_panel(stage, film)
    stage.template("productividad")
    closing = end_card(stage.desktop())
    film.fade_to(array(closing), 0.6)
    film.hold(array(closing), 2.6)
    film.close()

    gif(template_stills, DOCS / "plantillas.gif", hold=18)
    gif(menu_frames, DOCS / "menu.gif", hold=1, fps=30)
    gif(panel_stills, DOCS / "panel-estilo.gif", hold=16)


if __name__ == "__main__":
    main()
