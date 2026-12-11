"""Render Lienzo over a wallpaper without opening any window.

    python scripts/preview.py fondo.jpg salida.png [--edit] [--tint] [--flotante] [--banda] [--estilo=claro|tipografico|bento]

Useful to see how a wallpaper will look (colours taken from it, glass, layout)
and to produce the screenshots of the README.
"""

from __future__ import annotations

import os
import sys
import tempfile
from datetime import datetime
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from PySide6.QtCore import QPoint, QRect  # noqa: E402
from PySide6.QtGui import QImage, QPainter  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

from lienzo.app import Lienzo  # noqa: E402
from lienzo.core.config import BACKDROP_TINT, Config  # noqa: E402
from lienzo.core.desktop import NoDesktop, WindowInfo  # noqa: E402
from lienzo.core.sysinfo import Snapshot  # noqa: E402
from lienzo.core.weather import Weather  # noqa: E402


class DemoTray:
    """A notification area with nothing in it: enough to show the ^ button."""

    def icons(self) -> list:
        return []

TASKBAR = 48
DEMO_DOCK = ["Brave.lnk", "Discord.lnk", "Steam.lnk", "League of Legends.lnk", "Blender.lnk", "Wallpaper Engine.url", "Alpine"]
DEMO_DESKTOP = ["Alpine", "Alpine-diseños", "Fotos", "presupuesto.pdf", "logo.png", "notas.txt", "web.html", "contrato.docx"]
DEMO_NOTE = "Subir Lienzo 0.1 a GitHub\nGrabar el vídeo para LinkedIn\nRepasar COBOL: PERFORM y PIC"


class DemoDesktop(NoDesktop):
    """Pretends a few programs are open, to draw the bar as it looks in use."""

    available = True
    maximized = False

    def list_windows(self) -> list[WindowInfo]:
        return [
            WindowInfo(1, "Lienzo · GitHub", "C:/Apps/brave.exe", maximized=self.maximized),
            WindowInfo(2, "app.py · Visual Studio Code", "C:/Apps/Code.exe"),
            WindowInfo(3, "Discord", "C:/Apps/Discord.exe"),
        ]

    def foreground_window(self) -> int:
        return 2


def render(wallpaper: Path, output: Path, *, edit: bool = False, tint: bool = False, floating: bool = False, band: bool = False, style: str = "cristal") -> None:
    app = QApplication.instance() or QApplication([])
    image = QImage(str(wallpaper)).convertToFormat(QImage.Format_ARGB32_Premultiplied)
    if image.isNull():
        raise SystemExit(f"No se puede abrir {wallpaper}")
    width, height = image.width(), image.height()

    config = Config(style=style, weather=False)  # no downloads: a fixed weather is drawn below
    if tint:
        config.backdrop = BACKDROP_TINT
    lienzo = Lienzo(
        app,
        config,
        save=lambda _config: None,
        area=(0, 0, width, height - TASKBAR),
        screen_rect=QRect(0, 0, width, height),
        grab=lambda: image,
        window_rects=lambda: [],
        tray=False,
    )
    desktop = lienzo.widgets.get("escritorio")
    if desktop is not None:  # an invented desktop, not the files of whoever runs this
        demo = Path(tempfile.mkdtemp(prefix="lienzo-escritorio-"))
        for name in DEMO_DESKTOP:
            (demo / name).mkdir() if "." not in name else (demo / name).write_text("x", encoding="utf-8")
        desktop.cfg.options["folder"] = str(demo)
        desktop.view.extra_roots = []
        desktop.view.set_root(demo)
    dock = lienzo.widgets["dock"]
    dock.cfg.options["items"] = list(DEMO_DOCK)
    dock._rebuild()
    if not floating:  # as it looks when it replaces the Windows taskbar
        demo = DemoDesktop()
        demo.maximized = band  # a maximised program: the bar becomes a band from edge to edge
        dock.set_desktop(demo)
        dock._poll.stop()
        dock.set_strip(QRect(0, height - TASKBAR, width, TASKBAR))
        dock.set_tray_host(DemoTray())
        dock.set_weather(Weather(8.4, 0, False, "Madrid"))
        dock.status_button.network, dock.status_button.power = "wifi", None
        dock.refresh_windows()
        dock.clock_button._now = lambda: datetime(2026, 12, 10, 21, 10)
        dock.clock_button.refresh()
    notes = lienzo.widgets["notas"]
    notes.editor.setPlainText(DEMO_NOTE)
    notes._save_timer.stop()
    clock = lienzo.widgets["reloj"]
    clock._now = lambda: datetime(2026, 12, 10, 21, 10)
    clock.refresh()
    system = lienzo.widgets["sistema"]
    system._timer.stop()
    system.show_snapshot(Snapshot(23, int(9.8 * 1024**3), 16 * 1024**3, 412 * 1024**3, 931 * 1024**3, "C:"))
    for meter in system.meters.values():
        meter._animation.stop()
        meter._shown = meter.value()
    lienzo.set_edit_mode(edit)
    app.processEvents()

    canvas = QImage(image)
    painter = QPainter(canvas)
    for widget in lienzo.widgets.values():
        widget.render(painter, QPoint(widget.x(), widget.y()))
    painter.end()
    canvas.save(str(output))
    print(f"{output}  acento {lienzo.config.palette.to_dict()}  alfa {lienzo.theme.panel_alpha}")


if __name__ == "__main__":
    args = [a for a in sys.argv[1:] if not a.startswith("--")]
    if len(args) != 2:
        raise SystemExit(__doc__)
    render(Path(args[0]), Path(args[1]), edit="--edit" in sys.argv, tint="--tint" in sys.argv, floating="--flotante" in sys.argv, band="--banda" in sys.argv,
           style=next((a.split("=", 1)[1] for a in sys.argv if a.startswith("--estilo=")), "cristal"))  # fmt: skip
