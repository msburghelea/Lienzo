"""Lienzo's own windows in its bar."""

from lienzo.core.desktop import LIENZO_ICON
from lienzo.core.taskbar import program_name


def test_lienzo_own_windows_are_named_lienzo():
    assert program_name(LIENZO_ICON) == "Lienzo"
    assert program_name(r"C:\Program Files\Mozilla Firefox\firefox.exe") != "Lienzo"
