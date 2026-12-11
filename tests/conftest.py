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
def hands_off_windows(monkeypatch):
    """Tests never touch the real desktop, taskbar or icons, even when run on Windows.

    Whoever needs a desktop passes a fake one; and no guardian process is started.
    """
    from lienzo import app as app_module
    from lienzo.core import guardian
    from lienzo.core.desktop import NoDesktop

    started = []
    monkeypatch.setattr(app_module, "make_desktop", NoDesktop)
    monkeypatch.setattr(guardian, "start", lambda pid: started.append(pid) or True)
    return started
