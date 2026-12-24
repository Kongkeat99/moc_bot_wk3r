"""Firefox login bot for co.moc.gov.kh (Selenium)."""
import os
import shutil
import subprocess
import time
from pathlib import Path

from selenium import webdriver
from selenium.common.exceptions import TimeoutException, WebDriverException
from selenium.webdriver.common.by import By
from selenium.webdriver.common.keys import Keys
from selenium.webdriver.support.ui import WebDriverWait

URL = "https://co.moc.gov.kh"
PROFILE = Path(__file__).parent / "firefox_profile"  # keeps browser data

# app.py compares against these, so change the wording here only
LOGIN_SENT = "Login sent. Check Firefox, then press “Check status”."
ON_LOGIN_FORM = "Still on the login form."


def profile_locked():
    """True while a running Firefox holds the profile (Windows)."""
    try:
        (PROFILE / "parent.lock").unlink(missing_ok=True)
        return False
    except PermissionError:
        return True


def close_profile_firefox():
    """Close Firefox windows using the bot's profile. Other Firefox windows stay open."""
    if os.name != "nt" or not profile_locked():
        return
    find = ("Get-CimInstance Win32_Process -Filter \"name='firefox.exe'\" | "
            "Where-Object { $_.CommandLine -and $_.CommandLine.Contains($env:BOT_PROFILE) } | "
            "ForEach-Object { ")
    env = {**os.environ, "BOT_PROFILE": str(PROFILE)}
    # ask the window to close first (keeps the login), force only if it stays
    for action in ("(Get-Process -Id $_.ProcessId).CloseMainWindow() }",
                   "Stop-Process -Id $_.ProcessId -Force }"):
        subprocess.run(["powershell", "-NoProfile", "-Command", find + action],
                       env=env, capture_output=True, timeout=30)
        for _ in range(16):
            if not profile_locked():
                return
            time.sleep(0.5)
    raise RuntimeError("Firefox is still using the bot profile. "
                       "End firefox.exe in Task Manager, then try again.")


def start():
    PROFILE.mkdir(exist_ok=True)
    close_profile_firefox()
    opts = webdriver.FirefoxOptions()
    opts.add_argument("-profile")
    opts.add_argument(str(PROFILE))
    driver = webdriver.Firefox(options=opts)  # geckodriver is fetched automatically
    driver.maximize_window()
    return driver


def alive(driver):
    try:
        return bool(driver.window_handles)
    except WebDriverException:
        return False


def _visible(driver, css):
    return [e for e in driver.find_elements(By.CSS_SELECTOR, css) if e.is_displayed()]


def login(driver, username, password, press_enter):
    driver.get(URL)
    wait = WebDriverWait(driver, 30)
    wait.until(lambda d: d.execute_script("return document.readyState") == "complete")

    # Open the login form. A JS click works even with the announcement popup on top.
    if not _visible(driver, "input[type=password]"):
        try:
            link = wait.until(lambda d: d.find_element(
                By.XPATH, "//*[self::a or self::button][contains(., 'Login')]"))
        except TimeoutException:
            return ("No Login link found. You may already be logged in "
                    "(go to step 2), or Cloudflare is blocking the page.")
        driver.execute_script("arguments[0].click()", link)

    try:
        pw = wait.until(lambda d: _visible(d, "input[type=password]"))[0]
    except TimeoutException:
        return "Login form not found. Log in by hand in Firefox."

    users = pw.find_elements(
        By.XPATH, "preceding::input[not(@type) or @type='text' or @type='email']")
    users = [u for u in users if u.is_displayed()]
    if not users:
        return "Username box not found. Log in by hand in Firefox."

    users[-1].clear()
    users[-1].send_keys(username)
    pw.clear()
    pw.send_keys(password)

    if not press_enter:
        return "Filled in. Finish any code or CAPTCHA in Firefox, then click Login there."
    pw.send_keys(Keys.ENTER)
    return LOGIN_SENT


def status(driver):
    if _visible(driver, "input[type=password]"):
        return ON_LOGIN_FORM
    return f"No login form showing. Page: {driver.title} ({driver.current_url})"


def open_manual():
    """Normal Firefox (not automated) on the same profile, for logging in by hand."""
    PROFILE.mkdir(exist_ok=True)
    # restore the previous session, so login cookies survive closing the window
    (PROFILE / "user.js").write_text('user_pref("browser.startup.page", 3);\n')
    exe = find_firefox()
    subprocess.Popen([exe, "-no-remote", "-profile", str(PROFILE), URL])


def open_with_bot(driver):
    driver.get(URL)
    WebDriverWait(driver, 30).until(
        lambda d: d.execute_script("return document.readyState") == "complete")
    return status(driver)


def find_firefox():
    """Find firefox.exe: FIREFOX_PATH, PATH, Windows registry, then common folders."""
    found = [os.environ.get("FIREFOX_PATH"), shutil.which("firefox")]
    try:
        import winreg
        key = r"SOFTWARE\Microsoft\Windows\CurrentVersion\App Paths\firefox.exe"
        for root in (winreg.HKEY_CURRENT_USER, winreg.HKEY_LOCAL_MACHINE):
            try:
                found.append(winreg.QueryValue(root, key))
            except OSError:
                pass
    except ImportError:
        pass
    for var in ("ProgramFiles", "ProgramFiles(x86)", "LOCALAPPDATA"):
        base = os.environ.get(var)
        if base:
            for name in ("Mozilla Firefox", "Firefox Developer Edition", r"Microsoft\WindowsApps"):
                found.append(os.path.join(base, name, "firefox.exe"))
    for path in found:
        if path and os.path.lexists(path.strip('"')):
            return path.strip('"')
    raise FileNotFoundError(
        "firefox.exe not found. Set FIREFOX_PATH in run.bat to its full path.")
