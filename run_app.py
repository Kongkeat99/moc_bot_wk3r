"""Launcher: starts the Streamlit app from inside the .exe."""
import os
import sys

from streamlit.web import cli as stcli

if False:  # never runs; tells PyInstaller which files and libraries to include
    import app, crf_flow, crf_reader, moc_bot, product_rules  # noqa

if __name__ == "__main__":
    base = os.path.dirname(os.path.abspath(sys.executable if getattr(sys, "frozen", False) else __file__))
    os.chdir(base)
    sys.path.insert(0, base)
    sys.argv = [
        "streamlit", "run", os.path.join(base, "app.py"),
        "--global.developmentMode=false",
        "--server.address=localhost",
        "--server.headless=false",
    ]
    sys.exit(stcli.main())
