"""Launcher: starts the Streamlit app from inside the single .exe."""
import glob
import os
import shutil
import sys

from streamlit.web import cli as stcli

if False:  # never runs; tells PyInstaller which libraries to include
    import app, crf_flow, crf_reader, moc_bot, product_rules  # noqa

CODE = ["app.py", "crf_flow.py", "crf_reader.py", "moc_bot.py", "product_rules.py"]
DATA = ["crf_fields.json"]


# Checked in this order. %USERPROFILE% means C:\\Users\\<the user's name>.
FIREFOX_PATHS = [
    r"C:\Program Files\Mozilla Firefox\firefox.exe",                      # path 1
    r"%USERPROFILE%\.cache\selenium\firefox\win64\162.0.2\firefox.exe",  # path 2
]


def registry_value(hive, key, name=""):
    import winreg
    try:
        with winreg.OpenKey(getattr(winreg, hive), key) as handle:
            return winreg.QueryValueEx(handle, name)[0]
    except OSError:
        return None


def firefox_candidates():
    """Places where firefox.exe may be, best first."""
    yield os.environ.get("FIREFOX_PATH")
    for path in FIREFOX_PATHS:
        yield os.path.expandvars(path)
    for hive in ("HKEY_CURRENT_USER", "HKEY_LOCAL_MACHINE"):
        yield registry_value(hive, r"SOFTWARE\Microsoft\Windows\CurrentVersion\App Paths\firefox.exe")
        for root in (r"SOFTWARE\Mozilla", r"SOFTWARE\WOW6432Node\Mozilla"):
            for product in ("Mozilla Firefox", "Firefox Developer Edition", "Mozilla Firefox ESR"):
                base = root + "\\" + product
                version = registry_value(hive, base, "CurrentVersion")
                if version:
                    yield registry_value(hive, base + "\\" + version + r"\Main", "PathToExe")
    for variable in ("ProgramW6432", "ProgramFiles", "ProgramFiles(x86)", "LOCALAPPDATA"):
        if os.environ.get(variable):
            yield os.path.join(os.environ[variable], "Mozilla Firefox", "firefox.exe")
    yield shutil.which("firefox.exe")
    # Firefox downloaded by Selenium, e.g. C:\\Users\\<name>\\.cache\\selenium\\firefox\\win64\\162.0.2
    pattern = os.path.join(os.path.expanduser("~"), ".cache", "selenium", "firefox", "*", "*", "firefox.exe")
    yield from sorted(glob.glob(pattern), reverse=True,
                      key=lambda p: [int(n) if n.isdigit() else 0
                                     for n in os.path.basename(os.path.dirname(p)).split(".")])


def find_firefox():
    """Set FIREFOX_PATH automatically, so users do not have to."""
    for path in firefox_candidates():
        path = (path or "").strip().strip('"')
        if path.lower().endswith("firefox.exe") and os.path.isfile(path):
            os.environ["FIREFOX_PATH"] = path
            print("Firefox found:", path, flush=True)
            return
    print("Firefox NOT found. Install it from mozilla.org.", flush=True)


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
