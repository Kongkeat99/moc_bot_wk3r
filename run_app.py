"""Launcher: starts the Streamlit app from inside the single .exe."""
import os
import shutil
import sys

from streamlit.web import cli as stcli

if False:  # never runs; tells PyInstaller which libraries to include
    import app, crf_flow, crf_reader, moc_bot, product_rules  # noqa

CODE = ["app.py", "crf_flow.py", "crf_reader.py", "moc_bot.py", "product_rules.py"]
DATA = ["crf_fields.json"]


def find_firefox():
    """Tell the app where firefox.exe is (run.bat is not used by the .exe)."""
    if os.path.isfile(os.environ.get("FIREFOX_PATH", "")):
        return
    for root in ("ProgramFiles", "ProgramFiles(x86)", "LOCALAPPDATA"):
        path = os.path.join(os.environ.get(root, ""), "Mozilla Firefox", "firefox.exe")
        if os.environ.get(root) and os.path.isfile(path):
            os.environ["FIREFOX_PATH"] = path
            return


def prepare():
    """Copy the app to a permanent folder so saved files and logins survive restarts."""
    source = getattr(sys, "_MEIPASS", os.path.dirname(os.path.abspath(__file__)))
    target = os.path.join(os.environ.get("LOCALAPPDATA", os.path.expanduser("~")), "MOC_CO_App")
    os.makedirs(target, exist_ok=True)
    for name in CODE:  # always use the newest code
        shutil.copy2(os.path.join(source, name), os.path.join(target, name))
    for name in DATA:  # keep any changes already made on this PC
        if not os.path.exists(os.path.join(target, name)):
            shutil.copy2(os.path.join(source, name), os.path.join(target, name))
    return target


if __name__ == "__main__":
    find_firefox()
    folder = prepare()
    os.chdir(folder)
    sys.path.insert(0, folder)
    sys.argv = [
        "streamlit", "run", os.path.join(folder, "app.py"),
        "--global.developmentMode=false",
        "--server.address=localhost",
        "--server.headless=false",
        "--server.showEmailPrompt=false",
        "--browser.gatherUsageStats=false",
    ]
    sys.exit(stcli.main())
