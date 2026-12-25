# ---- Hide / show the bot's Firefox window (Windows only) ----
import ctypes
import subprocess
from ctypes import wintypes

import streamlit as st


def set_bot_browser(visible):
    """Hide or show only the Firefox that uses the firefox_profile folder."""
    query = ("Get-CimInstance Win32_Process -Filter \"Name='firefox.exe'\" | "
             "Where-Object { $_.CommandLine -like '*firefox_profile*' } | "
             "ForEach-Object { $_.ProcessId }")
    out = subprocess.run(["powershell", "-NoProfile", "-Command", query],
                         capture_output=True, text=True,
                         creationflags=subprocess.CREATE_NO_WINDOW).stdout
    pids = {int(p) for p in out.split()}
    user32 = ctypes.windll.user32
    found = []

    @ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)
    def check(hwnd, _):
        pid = wintypes.DWORD()
        user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
        name = ctypes.create_unicode_buffer(64)
        user32.GetClassNameW(hwnd, name, 64)
        if (pid.value in pids and name.value == "MozillaWindowClass"
                and user32.GetWindowTextLengthW(hwnd) > 0):
            user32.ShowWindow(hwnd, 5 if visible else 0)  # 5 = show, 0 = hide
            found.append(hwnd)
        return True

    user32.EnumWindows(check, 0)
    return len(found)


left, right = st.sidebar.columns(2)
if left.button("Hide browser") and not set_bot_browser(False):
    st.sidebar.warning("Bot browser not found.")
if right.button("Show browser") and not set_bot_browser(True):
    st.sidebar.warning("Bot browser not found.")
