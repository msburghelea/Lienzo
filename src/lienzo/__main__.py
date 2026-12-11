import sys


def run() -> int:
    args = sys.argv[1:]
    if args == ["--self-test"]:  # used by the release workflow
        from .selftest import main

        return main()
    if args[:1] == ["--guardian"]:  # see core/guardian.py
        from .core.guardian import main as guardian

        return guardian(args[1:])
    if args == ["--restaurar"]:  # emergency: give Windows its taskbar and icons back
        from .core.desktop import make_desktop
        from .core.guardian import restore

        restore(make_desktop())
        return 0
    from .app import main

    return main()


if __name__ == "__main__":
    sys.exit(run())
