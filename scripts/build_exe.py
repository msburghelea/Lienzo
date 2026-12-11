"""Build dist/Lienzo.exe and check it.

    .venv\\Scripts\\python -m pip install pyinstaller
    .venv\\Scripts\\python scripts\\build_exe.py

(A Python script rather than a .ps1, so it works where PowerShell scripts are blocked.)
"""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def main() -> int:
    try:
        import PyInstaller.__main__ as pyinstaller
    except ImportError:
        print("Falta PyInstaller:  python -m pip install pyinstaller")
        return 1
    if sys.platform == "win32":
        # comtypes writes the UI Automation wrapper the first time it is used; do it now
        # so that it goes inside the .exe (the folder preview needs it).
        import comtypes.client

        comtypes.client.GetModule("UIAutomationCore.dll")
    pyinstaller.run([str(ROOT / "packaging" / "lienzo.spec"), "--noconfirm", "--clean",
                     "--distpath", str(ROOT / "dist"), "--workpath", str(ROOT / "build")])  # fmt: skip
    exe = ROOT / "dist" / ("Lienzo.exe" if sys.platform == "win32" else "Lienzo")
    result = subprocess.run([str(exe), "--self-test"], check=False)  # noqa: S603
    if result.returncode != 0:
        print(f"La prueba del ejecutable ha fallado: mira lienzo-selftest.log en {Path.home() / 'AppData/Local/Temp'}")
        return 1
    size = exe.stat().st_size / 1024 / 1024
    print(f"Listo: {exe} ({size:.0f} MB), prueba superada")
    return 0


if __name__ == "__main__":
    sys.exit(main())
