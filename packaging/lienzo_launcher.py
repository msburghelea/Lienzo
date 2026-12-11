"""Entry point of the packaged Lienzo.exe (PyInstaller cannot start from ``python -m``)."""

import sys

from lienzo.__main__ import run

if __name__ == "__main__":
    sys.exit(run())
