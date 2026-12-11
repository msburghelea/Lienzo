import os

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")


@pytest.fixture(autouse=True)
def isolated_config(tmp_path, monkeypatch):
    """No test ever reads or writes the real configuration."""
    folder = tmp_path / "config"
    monkeypatch.setenv("LIENZO_CONFIG_DIR", str(folder))
    return folder


@pytest.fixture(scope="session")
def app():
    from PySide6.QtWidgets import QApplication

    return QApplication.instance() or QApplication([])


@pytest.fixture
def theme(app):
    from lienzo.core.palette import Palette
    from lienzo.core.style import CRISTAL, resolve
    from lienzo.ui import fonts

    fonts.load_bundled()
    return resolve(CRISTAL, Palette())


@pytest.fixture(autouse=True)
def hands_off_windows(monkeypatch, tmp_path):
    """Tests never touch the real desktop, taskbar or icons, even when run on Windows.

    Whoever needs a desktop passes a fake one; and no guardian process is started.
    """
    from lienzo import app as app_module
    from lienzo.core import guardian
    from lienzo.core import weather as weather_module
    from lienzo.core.desktop import NoDesktop

    def no_network(url):  # noqa: ANN001, ANN202
        raise OSError("sin red en las pruebas")

    class InlineWeather(app_module.WeatherService):
        """No background threads in tests: a thread could outlive the test and its patches."""

        def __init__(self, fetch=None, *, threaded=True):  # noqa: ANN001
            super().__init__(fetch, threaded=False)

    started = []
    monkeypatch.setattr(app_module, "WeatherService", InlineWeather)
    monkeypatch.setattr(app_module, "make_desktop", NoDesktop)
    monkeypatch.setattr(app_module, "make_tray_host", lambda: None)
    monkeypatch.setattr(app_module, "make_hotkeys", lambda: None)  # never take a shortcut from the real system
    monkeypatch.setattr(app_module, "make_mouse_watcher", lambda *args: None)  # never hook the real mouse
    from lienzo.core import trash

    monkeypatch.setattr(trash, "WINDOWS", False)  # a folder stands in for the Recycle Bin
    monkeypatch.setenv("LIENZO_TRASH", str(tmp_path / "papelera"))
    monkeypatch.setattr(app_module.FolderView, "peek_gesture", None)  # a class setting: back to off after each test
    monkeypatch.setattr(guardian, "start", lambda pid: started.append(pid) or True)
    monkeypatch.setattr(weather_module, "fetch_json", no_network)
    return started
