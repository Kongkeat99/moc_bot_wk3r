"""Control panel (opens in Chrome) for the Firefox login bot."""
import ctypes
import subprocess
from ctypes import wintypes

import streamlit as st

import crf_flow
import crf_reader
import moc_bot

st.set_page_config(page_title="MOC CO automation", page_icon="🔐")


@st.cache_resource
def session():
    return {"driver": None}


def get_driver():
    s = session()
    if s["driver"] is None or not moc_bot.alive(s["driver"]):
        s["driver"] = moc_bot.start()
    return s["driver"]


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


st.title("MOC CO Automation")
st.caption("This page controls a Firefox window. You log in there yourself.")
settings = crf_flow.load_settings()
crf_flow.PACE["seconds"] = float(settings["pause"])

batch_tab, single_tab, settings_tab = st.tabs(["Batch run", "Fix one invoice", "Settings"])

side = st.sidebar
status_box = side.empty()  # filled at the end, after any button has acted
with side:
    st.subheader("Log in")
    try:
        st.markdown("**Step 1.** Open Firefox and log in yourself.")
        if st.button("Log in by hand"):
            d = session()["driver"]
            if d and moc_bot.alive(d):
                d.quit()
            session()["driver"] = None
            moc_bot.open_manual()
            st.info("Firefox is opening. Log in there.")

        st.markdown("**Step 2.** Close that Firefox window completely.")

        st.markdown("**Step 3.** Let the bot take over.")
        if st.button("Continue with bot", type="primary"):
            with st.spinner("Opening the form..."):
                d = get_driver()
                message = moc_bot.open_with_bot(d)
                if message == moc_bot.ON_LOGIN_FORM:
                    st.warning("Not logged in yet. Start again from step 1.")
                else:
                    crf_flow.one_tab(d)
                    crf_flow.go_to_form(d)
                    st.success("CO Reference Form is open.")

        st.divider()
        if st.button("Close Firefox"):
            d = session()["driver"]
            if d:
                d.quit()
                session()["driver"] = None
            st.success("Firefox closed.")

        left, right = st.columns(2)
        if left.button("Hide browser") and not set_bot_browser(False):
            st.warning("Bot browser not found.")
        if right.button("Show browser") and not set_bot_browser(True):
            st.warning("Bot browser not found.")
    except Exception as e:
        st.error(f"Firefox action failed: {e}")


def open_driver():
    d = session()["driver"]
    return d if d and moc_bot.alive(d) else None


def log_in(driver):
    raise RuntimeError("Not logged in. In the sidebar, follow "
                       "the three Log in steps.")


with batch_tab:
    crf_flow.render_loop_sheets(get_driver, log_in)

with single_tab:
    run_all_area = st.container()  # filled last, once every step is known
    st.subheader("Invoice")
    country = None
    key = "manual"
    header = None
    marks = ""
    descriptions = []
    items = []
    file = st.file_uploader("Invoice / packing list workbook", type=["xlsx", "xlsm"])
    if file:
        try:
            wb = crf_reader.load(file)
            sheets = crf_reader.invoice_sheets(wb)
            if not sheets:
                st.warning(f"No invoice sheet found. Sheets in this file: {', '.join(wb.sheetnames)}")
            else:
                sheet = st.selectbox("Invoice sheet", sheets)
                data = crf_reader.read_invoice(wb, sheet, crf_flow.COUNTRIES)
                header = data["header"]
                country = header["Country"]
                key = f"{file.name}:{sheet}"
                for warning in data["warnings"]:
                    st.warning(warning)
                st.table({k: str(v or "") for k, v in data["header"].items()})
                st.dataframe(data["items"])
                descriptions = data["descriptions"]
                items = data["items"]
                marks = crf_reader.read_marks(wb, sheet)
                if not marks:
                    st.warning("No SHIPPING MARKS block found. Type the marks in step 8.")
        except KeyError as e:
            st.error(f"Sheet missing from the workbook: {e}")
        except Exception as e:
            st.error(f"Could not read the invoice: {e}")


    crf_flow.render(open_driver, country, key, header)
    crf_flow.render_item(open_driver, marks, descriptions, key)
    crf_flow.render_product(open_driver, descriptions, key, items)
    with run_all_area:
        crf_flow.render_run_all(get_driver, log_in)

with settings_tab:
    with st.form("settings"):
        new = {k: st.text_input(k, settings[k])
               for k in ("Exporter Name", "Place of Submission", "Signatory")}
        new["pause"] = st.slider("Pause for Add Item and Add Product (seconds)",
                                 0.5, 5.0, float(settings["pause"]), 0.5)
        if st.form_submit_button("Save settings"):
            if all(new.values()):
                crf_flow.save_settings(new)
                st.rerun()
            st.warning("Fill in every field.")

d = session()["driver"]
if not (d and moc_bot.alive(d)):
    status_box.info("Firefox: closed")
elif moc_bot.status(d) == moc_bot.ON_LOGIN_FORM:
    status_box.warning("Firefox: needs login")
else:
    status_box.success("Firefox: open")
