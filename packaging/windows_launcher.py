"""GUI entry point used by the Windows PyInstaller bundle."""

from perflens.gui import run_gui


if __name__ == "__main__":
    raise SystemExit(run_gui())
