"""Steps after login: open the CRF form, pick CRF Type, save the field list."""
import json
import re
import time
from datetime import datetime
from pathlib import Path
from urllib.parse import urlparse

from selenium.common.exceptions import (NoAlertPresentException, TimeoutException,
                                        WebDriverException)
from selenium.webdriver.common.keys import Keys
from selenium.webdriver.support.ui import WebDriverWait

import crf_reader
import product_rules

_words = product_rules.words

APPLY_URL = "https://co.moc.gov.kh/FormCRF/Apply"
FIELDS_FILE = Path(__file__).parent / "crf_fields.json"

REX = [
    "Italy", "Ukraine", "Denmark", "Greece", "Russia", "Netherlands", "Türkiye",
    "Egypt", "Belgium", "Germany", "Spain", "Sweden", "UK", "France", "Jordan",
]
STANDARD = [
    "Australia", "Hong Kong", "Indonesia", "Japan", "Malaysia", "New Zealand",
    "Philippines", "Singapore", "Taiwan", "Chinese Taipei", "Thailand", "UAE",
    "India", "China", "Vietnam", "Ecuador", "Uruguay", "Argentina", "Colombia",
    "Paraguay", "Canada", "USA", "Bolivia", "Brazil", "Chile", "El Salvador",
    "Mexico", "Panama", "Peru", "Venezuela", "Israel", "South Africa", "Morocco",
    "Kazakhstan", "Korea", "Switzerland",
]
COUNTRIES = sorted(REX + STANDARD)

# Find the dropdown by its options (no element id needed), select, fire change.
SELECT_JS = """
const key = arguments[0];
const seen = [];
for (const s of document.querySelectorAll('select')) {
  for (const o of s.options) {
    const text = (o.value + ' ' + o.text).toUpperCase();
    if (!text.includes('CRF')) continue;
    seen.push(o.text.trim());
    if (text.includes(key)) {
      s.value = o.value;
      if (window.jQuery) window.jQuery(s).trigger('change');
      else s.dispatchEvent(new Event('change', {bubbles: true}));
      return {ok: true, picked: o.text.trim()};
    }
  }
}
return {ok: false, seen: seen};
"""

# Describe every form field. Typed values are not saved.
FIELDS_JS = """
return Array.from(document.querySelectorAll('input, select, textarea, button'))
  .filter(e => !['hidden', 'password'].includes(e.type))
  .map(e => ({
    tag: e.tagName.toLowerCase(),
    type: e.type,
    id: e.id,
    name: e.name,
    label: (e.labels && e.labels[0] ? e.labels[0].innerText
            : e.placeholder || (e.tagName === 'BUTTON' ? e.innerText : '')).trim(),
    required: e.required,
    visible: e.offsetParent !== null,
    options: e.tagName === 'SELECT'
      ? Array.from(e.options).slice(0, 15).map(o => o.text.trim()) : undefined
  }));
"""


PACE = {"seconds": 1.5}  # pause after each action; changed by the slider

def settle(driver):
    """Pause only. The steps already wait for their own window or line."""
    time.sleep(PACE["seconds"])


def crf_type(country):
    if country in REX:
        return "CRF_REX"
    if country in STANDARD:
        return "CRF_STANDARD"
    raise ValueError(f"No CRF type rule for {country!r}.")


CLOSE_POPUP_JS = """
const close = Array.from(document.querySelectorAll(
    '.modal [data-dismiss=modal], .modal [data-bs-dismiss=modal], .modal .close, ' +
    '.modal .btn-close, .swal2-close, .swal2-confirm, .mfp-close, .fancybox-close-small'))
  .find(e => e.getClientRects().length);
if (close) close.click();
return !!close;
"""

MENU_JS = """
const clean = t => t.replace(/\\s+/g, ' ').trim().toLowerCase();
const item = Array.from(document.querySelectorAll('a, button'))
  .find(e => clean(e.textContent) === clean(arguments[0]));
if (item) {
  if (item.target) item.target = '_self';  // stay in this tab
  item.click();
}
return !!item;
"""

MENU = ["Certificate of Origin", "New Application", "CO Reference Form"]


def close_popup(driver, wait=3):
    """Close the announcement popup if one shows up within a few seconds."""
    try:
        WebDriverWait(driver, wait).until(lambda d: d.execute_script(CLOSE_POPUP_JS))
    except TimeoutException:
        pass  # no popup


def on_form(driver):
    return urlparse(driver.current_url).path.rstrip("/").lower() == "/formcrf/apply"


def one_tab(driver):
    """Work in one tab: keep the site's newest tab, close its others and blank ones."""
    tabs = {}
    for handle in driver.window_handles:
        driver.switch_to.window(handle)
        tabs[handle] = driver.current_url
    site = [h for h, url in tabs.items() if urlparse(url).hostname == "co.moc.gov.kh"]
    keep = site[-1] if site else list(tabs)[-1]
    for handle, url in tabs.items():
        if handle != keep and (handle in site
                               or url in ("about:blank", "about:newtab", "about:home")):
            driver.switch_to.window(handle)
            driver.close()
    driver.switch_to.window(keep)


def go_to_form(driver):
    """Close the popup, then use the menu; open the address directly if that fails."""
    close_popup(driver)
    try:
        for name in MENU:
            WebDriverWait(driver, 5).until(lambda d: d.execute_script(MENU_JS, name))
        WebDriverWait(driver, 10).until(on_form)
        close_popup(driver, 1)
    except TimeoutException:
        open_form(driver)


def open_form(driver):
    driver.get(APPLY_URL)
    wait = WebDriverWait(driver, 30)
    wait.until(lambda d: d.execute_script("return document.readyState") == "complete")
    if not on_form(driver):
        raise RuntimeError("The form did not open. Log in first, then try again.")
    close_popup(driver, 1)


# nothing is filled or saved in these steps that a page reload could duplicate
HEADER_STEPS = ("CRF type", "Exporter details", "Consignee details", "Transport details")
FORM_TRIES = 3


def page_ready(driver):
    """Wait until the page and its background requests have finished loading."""
    try:
        WebDriverWait(driver, 30, ignored_exceptions=[WebDriverException]).until(
            lambda d: d.execute_script(
                "return document.readyState === 'complete' && "
                "(!window.jQuery || window.jQuery.active === 0)"))
    except TimeoutException:
        pass  # the steps still wait for their own fields
    settle(driver)


def menu_to_form(driver, say):
    """Menu 1, 2, 3 to an empty form, in the same tab. say() reports each click."""
    close_popup(driver)  # e.g. the "saved" message
    driver.execute_script("window.crfOldPage = true")  # gone once a new page loads
    try:
        for number, name in enumerate(MENU, 1):
            WebDriverWait(driver, 10, ignored_exceptions=[WebDriverException]).until(
                lambda d: d.execute_script(MENU_JS, name))
            say(f"Menu {number}: {name}")
            settle(driver)
        WebDriverWait(driver, 15, ignored_exceptions=[WebDriverException]).until(
            lambda d: on_form(d) and not d.execute_script("return !!window.crfOldPage"))
    except TimeoutException:
        say("The menu did not open a new form, so the form address was opened.")
        open_form(driver)
    page_ready(driver)  # lists such as Signatory stay empty if filled too early
    close_popup(driver, 1)


def select_crf_type(driver, country):
    wanted = crf_type(country)
    key = wanted.replace("CRF_", "")  # REX or STANDARD
    result = {}

    def pick(d):
        result.update(d.execute_script(SELECT_JS, key))
        return result.get("ok")

    try:
        WebDriverWait(driver, 20).until(pick)
    except Exception:
        raise RuntimeError(
            f"{wanted} not found in CRF Type. Options seen: {result.get('seen')}")
    return result["picked"]


def save_fields(driver):
    fields = driver.execute_script(FIELDS_JS)
    FIELDS_FILE.write_text(
        json.dumps(fields, ensure_ascii=False, indent=2), encoding="utf-8")
    return len(fields)


# Find each control by its visible label (no element ids needed), then fill it.
FILL_JS = """
const [label, value] = arguments;
const clean = t => t.replace(/[*:]/g, '').replace(/\\s+/g, ' ').trim().toLowerCase();
const shown = e => e.getClientRects().length > 0;
const tag = Array.from(document.querySelectorAll('label'))
  .find(l => shown(l) && clean(l.innerText) === clean(label));
if (!tag) return 'label not found';
let box = tag.control;
for (let p = tag.parentElement; !box && p; p = p.parentElement)
  box = Array.from(p.querySelectorAll('input:not([type=hidden]), textarea, select'))
    .find(e => tag.compareDocumentPosition(e) & Node.DOCUMENT_POSITION_FOLLOWING);
if (!box) return 'box not found';
if (box.tagName === 'SELECT') {
  const o = Array.from(box.options).find(o => clean(o.text) === clean(value));
  if (!o) return 'no such option. Use one of: ' +
    Array.from(box.options).map(o => o.text.trim()).join(', ');
  box.value = o.value;
} else box.value = box.tagName === 'INPUT'
  ? value.replace(/\\r?\\n/g, ' ') : value;  // one-line boxes drop line breaks
for (const name of ['input', 'change', 'blur'])
  box.dispatchEvent(new Event(name, {bubbles: true}));
return box.value ? 'ok' : 'value rejected';
"""

ADD_ITEM_JS = """
const b = Array.from(document.querySelectorAll('button, a, input[type=button]'))
  .find(e => e.getClientRects().length &&
             (e.innerText || e.value || '').trim().toLowerCase() === 'add item');
if (b) b.click();
return !!b;
"""

SHOWN_JS = """
return Array.from(document.querySelectorAll('input, select, textarea'))
  .filter(e => e.getClientRects().length).length;
"""


def form_date(text):
    """'NOVEMBER 30 , 2026' -> '30/11/2026'. Unrecognised text is kept as is."""
    cleaned = " ".join(text.replace(",", " ").replace(".", " ").split())
    for pattern in ("%B %d %Y", "%b %d %Y", "%d %B %Y", "%d %b %Y"):
        try:
            return datetime.strptime(cleaned, pattern).strftime("%d/%m/%Y")
        except ValueError:
            pass
    return text


def fill_and_add_item(driver, values):
    """Fill the Item Details header, click Add Item, save the new form's fields."""
    for label, value in values.items():
        if not value:
            continue
        result = driver.execute_script(FILL_JS, label, value)
        if result != "ok":
            raise RuntimeError(f"{label}: {result}")
    before = driver.execute_script(SHOWN_JS)
    if not driver.execute_script(ADD_ITEM_JS):
        raise RuntimeError("Add Item button not found.")
    try:
        WebDriverWait(driver, 15).until(lambda d: d.execute_script(SHOWN_JS) > before)
    except Exception:
        raise RuntimeError("Clicked Add Item, but no new fields appeared. Check Firefox.")
    settle(driver)
    return save_fields(driver)


def fill_exporter(driver, values):
    """Pick each dropdown in order; later lists may load after the earlier pick."""
    for label, value in values.items():
        result = []

        def pick(d):
            result[:] = [d.execute_script(FILL_JS, label, value)]
            return result[0] == "ok"

        try:
            WebDriverWait(driver, 15).until(pick)
        except Exception:
            raise RuntimeError(f"{label}: {result[0] if result else 'no reply'}")


def plan_step(name, ready, action):
    import streamlit as st

    st.session_state.setdefault("plan", {})[name] = (bool(ready), action)


SETTINGS_FILE = Path(__file__).parent / "settings.json"
DEFAULTS = {
    "Exporter Name": "TRAX APPAREL (CAMBODIA) CO., LTD",
    "Place of Submission": "Phnom Penh",
    "Signatory": "POLLAWUT PATUMPATTANAKIT",
    "pause": 1.5,
}


def load_settings():
    try:
        return {**DEFAULTS, **json.loads(SETTINGS_FILE.read_text(encoding="utf-8"))}
    except (OSError, ValueError, TypeError):
        return dict(DEFAULTS)


def save_settings(settings):
    SETTINGS_FILE.write_text(json.dumps(settings, ensure_ascii=False, indent=2),
                             encoding="utf-8")


def exporter():
    settings = load_settings()
    return {k: settings[k] for k in ("Exporter Name", "Place of Submission", "Signatory")}


def sheet_entries(data):
    """The items and products of one sheet, as add_pairs needs them."""
    blocks, items, unsplit, titles = split_styles(data["descriptions"], data["items"])
    if unsplit or not blocks:
        raise ValueError("Styles and PO lines do not match, or no items were found.")
    entries = []
    for number, (block, title) in enumerate(zip(blocks, titles)):
        line = next((x for x in title.splitlines() if "HTS.CODE" in x), "")
        code = re.search(r"HTS\.CODE\s*:\s*(\d+)", line)
        name = line.split("(")[0].strip()
        mine = [i for i in items if i["Goods"] == number]
        amounts = {}
        for item in mine:
            po = next(iter(product_lines([item])))
            amounts[po] = amounts.get(po, 0) + (item["Amount"] or 0)
        rows = [[po, str(q), f"{amounts[po]:.2f}"]
                for po, q in product_lines(mine).items()]
        if not (code and name and rows):
            raise ValueError(f"Item {number + 1}: HTS code, name or PO lines missing.")
        entries.append({"label": f"{number + 1}. {name}", "number": number,
                        "description": block.strip(), "hs": code[1], "goods": name,
                        "choice": "", "rows": rows})
    return entries


def sheet_steps(wb, sheet):
    """[(step name, action)] for one invoice sheet. Fails before touching Firefox."""
    data = crf_reader.read_invoice(wb, sheet, COUNTRIES)
    header = data["header"]
    country, route = header["Country"], header["Route"]
    port, cartons = port_of_loading(route), header["Cartons"]
    needed = {"Importing country": country, "Port of Loading": port,
              "Consignee": header["Consignee"], "Consignee address":
              header["Consignee address"], "Invoice no": header["Invoice no"],
              "Invoice date": header["Invoice date"], "Cartons": cartons}
    missing = [k for k, v in needed.items() if not v]
    if missing:
        raise ValueError(f"Not found on the sheet: {', '.join(missing)}")
    consignee = {"Consignee Name": header["Consignee"],
                 "Consignee Address": header["Consignee address"],
                 "Importing Country": SITE_NAMES.get(country, country)}
    transport = {"Means of Transport": route, "Port of Loading": port}
    details = {"Invoice No.": header["Invoice no"],
               "Invoice Date": form_date(header["Invoice date"]),
               "Total Quantity Header": f"TOTAL:   {cartons:g} CARTONS.",
               "Unit of Measure": "PC"}
    entries = sheet_entries(data)
    marks = crf_reader.read_marks(wb, sheet).strip()
    return [
        ("CRF type", lambda d: select_crf_type(d, country)),
        ("Exporter details", lambda d: fill_exporter(d, exporter())),
        ("Consignee details", lambda d: fill_exporter(d, consignee)),
        ("Transport details", lambda d: fill_exporter(d, transport)),
        ("Item details", lambda d: fill_and_add_item(d, details)),
        ("Items and products", lambda d: add_pairs(d, entries, marks)),
        ("Save As Draft", save_draft),
    ]


CLICK_DRAFT_JS = """
const b = Array.from(document.querySelectorAll('button, a, input[type=button], input[type=submit]'))
  .find(e => e.getClientRects().length &&
             (e.innerText || e.value || '').trim().toLowerCase() === 'save as draft');
if (b) b.click();
return !!b;
"""

# what the site shows after Save As Draft; a yes/no question about saving is confirmed
DRAFT_REPLY_JS = """
const shown = Array.from(document.querySelectorAll(
    '.swal2-popup, .sweet-alert, .modal, .alert-success, .alert-danger, ' +
    '.toast, .toast-success, .toast-error, .noty_body, .gritter-item'))
  .filter(e => e.getClientRects().length);
const text = shown.map(e => e.innerText.trim()).join(' | ').slice(0, 300);
const failed = shown.some(e => e.matches('.toast-error') ||
  Array.from(e.querySelectorAll('.swal2-error, .sa-error'))
    .some(i => i.getClientRects().length));
if (failed) return {state: 'error', text};
if (shown.some(e => !e.matches('.alert-danger') &&
      /success|has been saved|saved|ជោគជ័យ/i.test(e.innerText)))
  return {state: 'saved', text};
for (const box of shown) {
  if (!/draft|save|រក្សាទុក/i.test(box.innerText)) continue;
  const yes = Array.from(box.querySelectorAll('button, a.btn'))
    .find(e => /^(yes|ok|confirm|save|យល់ព្រម)/i.test(e.innerText.trim()));
  if (yes) yes.click();
}
return {state: '', text};
"""


# the site's own message; arguments[0] = true marks ones shown before the click
SAVED_JS = """
const found = Array.from(document.querySelectorAll('div, p, span, strong'))
  .filter(e => e.getClientRects().length && e.innerText.length < 200 &&
               /draft is saved successfully/i.test(e.innerText));
if (arguments[0]) found.forEach(e => e.dataset.crfOld = '1');
return found.some(e => !e.dataset.crfOld);
"""


def save_draft(driver):
    """Click Save As Draft and wait for the reply. Never clicks Submit.

    Returns "" when the save is confirmed, or a warning when it is not.
    Raises only if the button is missing or the site shows an error.
    """
    settle(driver)
    before = driver.current_url
    driver.execute_script(SAVED_JS, True)  # an old message must not count
    if not driver.execute_script(CLICK_DRAFT_JS):
        raise RuntimeError("Save As Draft button not found.")
    seen = [""]
    moved = []  # when the address first changed

    def replied(d):
        try:  # the browser's own OK / Cancel box blocks every script
            alert = d.switch_to.alert
            seen[0] = alert.text
            alert.accept()
            if re.search(r"success|saved|ជោគជ័យ", seen[0], re.I):
                return "saved"
        except NoAlertPresentException:
            pass
        if d.execute_script(SAVED_JS, False):
            return "saved"
        if d.execute_script(
                "return !!document.querySelector('input[type=password]')"):
            return "login"
        reply = d.execute_script(DRAFT_REPLY_JS)
        seen[0] = reply["text"] or seen[0]
        if reply["state"] or d.current_url == before:
            return reply["state"]
        moved.append(time.monotonic())  # give the new page time to say "saved"
        return "moved" if moved[-1] - moved[0] >= 5 else ""

    try:
        state = WebDriverWait(driver, 30, ignored_exceptions=[WebDriverException]).until(replied)
    except TimeoutException:
        return ("Could not confirm the draft was saved. "
                f"Site message: {seen[0] or 'none seen'}")
    if state == "login":
        raise RuntimeError("The site went to the login page, so the draft may not "
                           "be saved. Check your drafts.")
    if state == "moved":
        return ("Could not confirm the draft was saved. "
                f"The page changed to {driver.current_url}")
    if state == "error":
        raise RuntimeError(f"The site refused the draft: {seen[0]}")
    settle(driver)
    return ""


def check_sheet(wb, sheet):
    """(row for the check table, True if the sheet cannot run at all)."""
    row = {"Invoice": "", "Country": "", "Cartons": None, "Quantity": None}
    problems, blocked = [], False
    try:
        data = crf_reader.read_invoice(wb, sheet, COUNTRIES)
        header = data["header"]
        row.update({"Invoice": header["Invoice no"], "Country": header["Country"] or "",
                    "Cartons": header["Cartons"],
                    "Quantity": sum(i["Qty"] for i in data["items"])})
        problems += data["warnings"]
        if not crf_reader.read_marks(wb, sheet).strip():
            problems.append("No shipping marks found.")
        sheet_steps(wb, sheet)  # fails on anything the form cannot do without
    except Exception as e:
        problems.append(str(e))
        blocked = True
    row["Problem"] = " ".join(problems)
    return row, blocked


def render_loop_sheets(get_driver, log_in):
    """Every invoice sheet of every file, one draft each, in the same tab."""
    import streamlit as st

    st.subheader("Loop all invoice files and sheets")
    files = st.file_uploader("Invoice files", type=["xlsx", "xlsm"],
                             accept_multiple_files=True, key="loop_files")
    if not files:
        return
    jobs = []  # (file name, workbook, sheet) in the order they will run
    for file in sorted(files, key=lambda f: f.name.lower()):
        try:
            wb = crf_reader.load(file)
        except Exception as e:
            st.error(f"{file.name}: could not open the file ({e})")
            return
        sheets = crf_reader.invoice_sheets(wb)
        if not sheets:
            st.warning(f"{file.name}: no INV sheet found, so it will be left out.")
        jobs += [(file.name, wb, sheet) for sheet in sheets]
    if not jobs:
        return
    checks = [check_sheet(wb, sheet) for _, wb, sheet in jobs]
    st.dataframe([{"File": name, "Sheet": sheet, **row}
                  for (name, _, sheet), (row, _) in zip(jobs, checks)],
                 hide_index=True)
    everything = "|".join(f"{name} / {sheet}" for name, _, sheet in jobs)
    include = False
    if any(row["Problem"] and not blocked for row, blocked in checks):
        include = st.checkbox("I checked the warnings. Run those sheets too.",
                              key="include:" + everything)
    runs = [not blocked and (include or not row["Problem"]) for row, blocked in checks]
    held = [f"{name} / {sheet}"
            for (name, _, sheet), run in zip(jobs, runs) if not run]
    if held:
        st.warning(f"Held back, will not run: {', '.join(held)}")
    jobs = [job for job, run in zip(jobs, runs) if run]
    if not jobs:
        return
    labels = [f"{name} / {sheet}" for name, _, sheet in jobs]
    start = st.selectbox("Start at", range(len(jobs)), format_func=lambda i: labels[i],
                         key="loop_start:" + "|".join(labels))
    todo = jobs[start:]
    if not st.button(f"▶ Run {len(todo)} sheet(s)", type="primary"):
        return
    with st.status("Running...", expanded=True) as status:
        label, step = labels[start], "Open Firefox"
        unsure = []  # drafts that could not be confirmed
        done = 0
        try:
            driver = get_driver()
            if not driver:
                raise RuntimeError("Firefox is not open. Log in from the sidebar first.")
            def new_form():
                try:
                    menu_to_form(driver, st.write)
                except RuntimeError:  # not logged in
                    log_in(driver)
                    menu_to_form(driver, st.write)

            step = "Open form"
            new_form()
            for label, (_, wb, sheet) in zip(labels[start:], todo):
                step = "Read sheet"
                steps = sheet_steps(wb, sheet)
                for attempt in range(1, FORM_TRIES + 1):
                    try:
                        for step, action in steps:
                            st.write(f"{label}: {step}")
                            result = action(driver)
                            if step == "Save As Draft" and result:
                                unsure.append(label)
                                st.warning(f"{label}: {result}")
                        break
                    except (RuntimeError, WebDriverException) as e:
                        if step not in HEADER_STEPS or attempt == FORM_TRIES:
                            raise
                        st.write(f"{label}: {e} Reloading the form to try again.")
                        new_form()
                done += 1
                if done < len(todo):  # the menu is only needed for a next invoice
                    step = "Back to the form"
                    new_form()
            summary = (f"{done} sheet(s) done. Check these drafts: {', '.join(unsure)}"
                       if unsure else
                       f"{done} sheet(s) saved as drafts. Check them before submitting.")
            status.update(label=summary, state="complete")
        except Exception as e:
            status.update(label=f"Stopped at {label}: {step}", state="error")
            st.error(f"{e} ({done} of {len(todo)} sheet(s) finished.)")
            if unsure:
                st.warning(f"Also check these drafts: {', '.join(unsure)}")


def render_run_all(get_driver, log_in):
    """One button for every step. Stops at the first problem; submits nothing."""
    import streamlit as st

    if not st.button("▶ Run all steps", type="primary"):
        return
    plan = st.session_state.get("plan", {})
    missing = [name for name, (ready, _) in plan.items() if not ready]
    if missing or len(plan) < 6:
        st.warning("Upload the invoice and fill in: " + (", ".join(missing) or "all steps"))
        return
    name = "Log in"
    with st.status("Running...", expanded=True) as status:
        try:
            driver = get_driver()
            try:
                open_form(driver)
            except RuntimeError:  # not logged in yet
                log_in(driver)
                open_form(driver)
            for name, (_, action) in plan.items():
                st.write(name)
                action(driver)
            name = "Save As Draft"
            st.write(name)
            warning = save_draft(driver)
            if warning:
                st.warning(warning)
            label = ("Check your drafts: save not confirmed." if warning
                     else "Saved as draft. Check it before submitting.")
            status.update(label=label, state="complete")
        except Exception as e:
            status.update(label=f"Stopped at: {name}", state="error")
            st.error(str(e))


def render_exporter(get_driver):
    import streamlit as st

    st.subheader("4. Exporter details")
    values = exporter()
    st.caption("Change these in the Settings tab.")
    st.table(values)
    plan_step("Exporter details", all(values.values()),
              lambda d: fill_exporter(d, values))
    if st.button("Fill exporter details", disabled=not all(values.values())):
        driver = get_driver()
        if not driver:
            st.warning("Firefox is not open. Log in from the sidebar first.")
            return
        try:
            fill_exporter(driver, values)
            st.success("Exporter details filled in. Check them in Firefox.")
        except Exception as e:
            st.error(str(e))


# short names used for the CRF rules -> names in the website's country list
SITE_NAMES = {
    "UK": "United Kingdom", "USA": "United States", "UAE": "United Arab Emirates",
    "Russia": "Russian Federation", "Taiwan": "Chinese Taipei",
}


def render_consignee(get_driver, header, country, key):
    import streamlit as st

    st.subheader("5. Consignee details")
    values = {
        "Consignee Name": st.text_input(
            "Consignee Name", header.get("Consignee", ""), key=f"name:{key}"),
        "Consignee Address": st.text_area(
            "Consignee Address", header.get("Consignee address", ""),
            height=180, key=f"address:{key}"),
        "Importing Country": st.text_input(
            "Importing Country (from step 3)", SITE_NAMES.get(country, country or ""),
            key=f"to:{key}:{country}"),
    }
    plan_step("Consignee details", all(values.values()),
              lambda d: fill_exporter(d, values))
    if st.button("Fill consignee details", disabled=not all(values.values())):
        driver = get_driver()
        if not driver:
            st.warning("Firefox is not open. Log in from the sidebar first.")
            return
        try:
            fill_exporter(driver, values)  # same label-by-label filling
            st.success("Consignee details filled in. Check them in Firefox.")
        except Exception as e:
            st.error(str(e))


# the website's "Port of Loading" list
PORTS = [
    "AIR-Phnom Penh", "AIR-Siem Reap", "AIR-SIHANOUK INTERNATIONAL",
    "AIR-TECHO INTERNATIONAL", "BOAT", "SEA-Kampong Ampil", "SEA-Kampong Cham",
    "SEA-Kampot", "SEA-Koh Kong", "SEA-Phnom Penh", "SEA-Sihanoukville", "TRUCK",
]


def port_of_loading(route):
    """Pick the website port from 'BY SEA FROM SIHANOUKVILLE ... TO ...', or None."""
    text = " ".join(route.upper().split())
    mode = re.search(r"\bBY (SEA|AIR|TRUCK|BOAT)\b", text)
    if not mode:
        return None
    if mode[1] in ("TRUCK", "BOAT"):
        return mode[1]
    origin = re.search(r"\bFROM (.*?)(?:\bVIA\b|\bTO\b|$)", text)
    squash = lambda t: re.sub("[^A-Z]", "", t.upper())
    for port in PORTS:
        if port.startswith(mode[1] + "-") and origin:
            city = squash(port.split("-", 1)[1].replace("INTERNATIONAL", ""))
            if city in squash(origin[1]):
                return port
    return None


def render_transport(get_driver, route, key):
    import streamlit as st

    st.subheader("6. Transport details")
    values = {
        "Means of Transport": st.text_area(
            "Means of Transport", route, key=f"route:{key}"),
        "Port of Loading": st.selectbox(
            "Port of Loading", PORTS,
            index=PORTS.index(found) if (found := port_of_loading(route)) else None,
            key=f"port:{key}:{route}"),
    }
    plan_step("Transport details", all(values.values()),
              lambda d: fill_exporter(d, values))
    if st.button("Fill transport details", disabled=not all(values.values())):
        driver = get_driver()
        if not driver:
            st.warning("Firefox is not open. Log in from the sidebar first.")
            return
        try:
            fill_exporter(driver, values)  # same label-by-label filling
            st.success("Transport details filled in. Shipping Date was left blank.")
        except Exception as e:
            st.error(str(e))


def render(get_driver, default=None, key="manual", header=None):
    """Streamlit section. get_driver returns the bot's open Firefox, or None."""
    import streamlit as st

    st.subheader("3. CRF application")
    index = COUNTRIES.index(default) if default in COUNTRIES else None
    # key changes with the invoice, so its country is pre-selected
    country = st.selectbox("Importing country", COUNTRIES, index=index,
                           key=f"country:{key}")
    if country:
        st.info(f"CRF Type: {crf_type(country)}")
    st.session_state.plan = {}
    plan_step("CRF type", country, lambda d: select_crf_type(d, country))

    if st.button("Open form and select CRF Type", disabled=not country):
        driver = get_driver()
        if not driver:
            st.warning("Firefox is not open. Log in from the sidebar first.")
            return
        try:
            open_form(driver)
            st.success(f"Selected: {select_crf_type(driver, country)}")
        except Exception as e:
            st.error(str(e))

    if st.button("Save form field list"):
        driver = get_driver()
        if not driver:
            st.warning("Firefox is not open. Log in from the sidebar first.")
            return
        try:
            count = save_fields(driver)
            st.success(f"Saved {count} fields to {FIELDS_FILE.name}")
        except Exception as e:
            st.error(str(e))

    render_exporter(get_driver)
    render_consignee(get_driver, header or {}, country, key)
    render_transport(get_driver, (header or {}).get("Route", ""), key)

    st.subheader("7. Item details")
    header = header or {}
    cartons = header.get("Cartons")
    values = {
        "Invoice No.": st.text_input(
            "Invoice No.", header.get("Invoice no", ""), key=f"no:{key}"),
        "Invoice Date": st.text_input(
            "Invoice Date (DD/MM/YYYY)",
            form_date(header.get("Invoice date", "")), key=f"date:{key}"),
        "Total Quantity Header": st.text_input(
            "Total Quantity Header",
            f"TOTAL:   {cartons:g} CARTONS." if cartons else "", key=f"qty:{key}"),
        "Unit of Measure": st.text_input(
            "Unit of Measure (blank = leave as is)", "PC",
            key=f"unit:{key}"),
    }
    required = list(values.values())[:3]

    plan_step("Item details", all(required), lambda d: fill_and_add_item(d, values))
    if st.button("Fill and click Add Item", disabled=not all(required)):
        driver = get_driver()
        if not driver:
            st.warning("Firefox is not open. Log in from the sidebar first.")
            return
        try:
            count = fill_and_add_item(driver, values)
            st.success(f"Add Item opened. Saved {count} fields to {FIELDS_FILE.name}")
        except Exception as e:
            st.error(str(e))


CLICK_ADD_JS = """
const b = Array.from(document.querySelectorAll('button, input[type=button], input[type=submit]'))
  .find(e => e.getClientRects().length &&
             (e.innerText || e.value || '').replace(/[^a-z ]/gi, '').trim()
               .toLowerCase() === 'add');
if (b) b.click();
return !!b;
"""

WINDOW_OPEN_JS = """
return Array.from(document.querySelectorAll('label')).some(l =>
  l.getClientRects().length && l.innerText.trim().startsWith('Marks and numbers'));
"""


BUTTONS_JS = """
return Array.from(document.querySelectorAll('button, input[type=button], input[type=submit], a.btn'))
  .filter(e => e.getClientRects().length)
  .map(e => (e.innerText || e.value || '').trim()).filter(t => t);
"""


def click_add(driver):
    """Wait for the window's Add button; if it never shows, say what is there."""
    settle(driver)
    try:
        WebDriverWait(driver, 10).until(lambda d: d.execute_script(CLICK_ADD_JS))
    except TimeoutException:
        seen = driver.execute_script(BUTTONS_JS)
        raise RuntimeError(f"Add button not found. Buttons on screen: {', '.join(seen)}")


def add_item(driver, marks, description):
    """Fill the open Add Item window, then click its Add button."""
    values = {"Marks and numbers of packages": marks,
              "Description": keep_spaces(description)}
    for label, value in values.items():
        if value:
            result = driver.execute_script(FILL_JS, label, value)
            if result != "ok":
                raise RuntimeError(f"{label}: {result}. Is the Add Item window open?")
    click_add(driver)
    try:
        WebDriverWait(driver, 10).until(lambda d: not d.execute_script(WINDOW_OPEN_JS))
    except Exception:
        raise RuntimeError("Clicked Add, but the window is still open. Check Firefox.")
    settle(driver)


def render_item(get_driver, marks="", descriptions=(), key="manual"):
    import streamlit as st

    st.subheader("8. Shipping marks")
    st.session_state["marks_value"] = st.text_area(
        "Marks and numbers of packages (first item only)", marks,
        height=180, key=f"marks:{key}").strip()


def _digits(option, hs_code):
    return product_rules.shared_digits(product_rules.code(option), hs_code)


def match_product(options, hs_code, goods):
    """(chosen or None, candidates with a fitting HS code). See product_rules.py."""
    same_code = [o for o in options
                 if product_rules.code_fits(product_rules.code(o), hs_code)]
    wanted = _words(goods)
    genders = {"MENS", "WOMENS", "BOYS", "GIRLS", "UNISEX", "BABIES"}
    fits = [o for o in same_code if _words(o) & genders == wanted & genders]
    for test in (lambda o: _words(o) == wanted, lambda o: wanted <= _words(o)):
        found = [o for o in fits if test(o)]
        if found:  # of equally good names, keep the closest HS code
            top = max(_digits(o, hs_code) for o in found)
            found = [o for o in found if _digits(o, hs_code) == top]
            return (found[0] if len(found) == 1 else None), found
    return None, same_code


OPTIONS_JS = """
const tag = Array.from(document.querySelectorAll('label')).find(l =>
  l.getClientRects().length && l.innerText.replace('*', '').trim() === 'Product');
for (let p = tag && tag.parentElement; p; p = p.parentElement) {
  const s = p.querySelector('select');
  if (s) return Array.from(s.options).map(o => o.text.trim());
}
return null;
"""

CLICK_PRODUCT_JS = """
const b = Array.from(document.querySelectorAll('button, a, input[type=button]'))
  .filter(e => e.getClientRects().length &&
               (e.innerText || e.value || '').trim().toLowerCase() === 'add product')
  .pop();
if (b) b.click();
return !!b;
"""


GENDERS = {"MENS", "WOMENS", "BOYS", "GIRLS", "UNISEX", "BABIES"}
# when the site has no option for a garment, the nearest ones (best first)
RELATED = {
    "TIGHTS": ["LEGGINGS", "PANTS", "TROUSERS", "SHORTS"],
    "TANK": ["SINGLET", "VEST", "TOP", "T-SHIRT"],
    "TOP": ["T-SHIRT", "BLOUSE", "SHIRT"],
    "JACKET": ["SWEATSHIRT", "SWEAT", "COAT"],
    "T-SHIRT": ["TOP", "SHIRT"],
}
CHOICES_FILE = Path(__file__).parent / "product_choices.json"


def _garment(goods):
    words = re.findall(r"[A-Z]+(?:-[A-Z]+)*", goods.upper())
    return next(iter(_words(words[-1])), "") if words else ""


def _group_score(option, goods):
    """2 = same group, 1 = unisex or no group named, 0 = another group."""
    theirs, ours = _words(option) & GENDERS, _words(goods) & GENDERS
    if theirs == ours:
        return 2
    return 1 if theirs <= {"UNISEX"} else 0


def best_product(candidates, goods, hs_code=""):
    """Rank by group, shared words, garment, HS code, fewest extra words."""
    wanted, garment = _words(goods), _garment(goods)
    near = [garment] + RELATED.get(garment, [])

    def score(option):
        words = _words(option)
        closeness = max((len(near) - n for n, w in enumerate(near) if w in words),
                        default=0)
        return (_group_score(option, goods), len(words & wanted - GENDERS),
                closeness, _digits(option, hs_code), -len(words - wanted))

    return max(candidates, key=score, default=None)


def needs_check(picked, goods):
    return _group_score(picked, goods) < 2 or _garment(goods) not in _words(picked)


def saved_choices():
    try:
        return json.loads(CHOICES_FILE.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def remember_choice(hs_code, goods, choice):
    """Keep a product you typed yourself, so the next invoice uses it too."""
    saved = saved_choices()
    saved[f"{hs_code}|{goods}"] = choice
    CHOICES_FILE.write_text(json.dumps(saved, ensure_ascii=False, indent=2),
                            encoding="utf-8")


# the Product dropdown as it appears on screen (some sites draw their own over it)
PRODUCT_DROPDOWN_JS = """
const tag = Array.from(document.querySelectorAll('label')).find(l =>
  l.getClientRects().length && l.innerText.replace('*', '').trim() === 'Product');
for (let p = tag && tag.parentElement; p; p = p.parentElement) {
  const s = p.querySelector('select');
  if (!s) continue;
  const drawn = p.querySelector('.select2-selection, .chosen-container, .bootstrap-select button');
  const box = drawn || s;
  box.scrollIntoView({block: 'center'});
  return box;
}
return null;
"""

CLOSE_DROPDOWN_JS = """
const [box] = arguments;
if (window.jQuery && window.jQuery.fn.select2)
  window.jQuery('select.select2-hidden-accessible').select2('close');
box.blur();
"""


def click_dropdown(driver):
    """Click the Product dropdown like a person, waiting until it can be clicked."""
    def click(d):
        box = d.execute_script(PRODUCT_DROPDOWN_JS)
        if box:
            box.click()
        return box

    try:
        return WebDriverWait(driver, 10, ignored_exceptions=[WebDriverException]).until(click)
    except TimeoutException:
        raise RuntimeError("Could not click the Product dropdown. Check Firefox.")


# the text of the option that is selected in the Product list right now
SELECTED_JS = """
const tag = Array.from(document.querySelectorAll('label')).find(l =>
  l.getClientRects().length && l.innerText.replace('*', '').trim() === 'Product');
for (let p = tag && tag.parentElement; p; p = p.parentElement) {
  const s = p.querySelector('select');
  if (s) return s.selectedIndex < 0 ? '' : s.options[s.selectedIndex].text.trim();
}
return null;
"""

SELECT_TRIES = 3


def open_products(driver):
    """Open the product window if needed; wait until the list stops changing."""
    if driver.execute_script(OPTIONS_JS) is None:
        if not driver.execute_script(CLICK_PRODUCT_JS):
            raise RuntimeError("Add Product button not found.")
    last = [None]

    def loaded(d):
        options = d.execute_script(OPTIONS_JS)
        same = options and len(options) > 1 and options == last[0]
        last[0] = options
        return options if same else False

    try:
        return WebDriverWait(driver, 20, poll_frequency=1,
                             ignored_exceptions=[WebDriverException]).until(loaded)
    except TimeoutException:
        raise RuntimeError("No products listed. Fill Exporter Name, Unit of Measure "
                           "and Importing Country first.")


def close_products(driver):
    """Close the product window so the next try loads a fresh list."""
    try:
        if driver.execute_script(CLOSE_POPUP_JS):
            WebDriverWait(driver, 5).until(
                lambda d: d.execute_script(OPTIONS_JS) is None)
    except WebDriverException:  # includes a timeout; retry in the same window
        pass
    settle(driver)


def choose_product(options, hs_code, goods):
    """Saved choice, then exact match, then nearest name with the same HS code."""
    saved = saved_choices().get(f"{hs_code}|{goods}")
    exact, candidates = match_product(options, hs_code, goods)
    choice = (saved if saved in options else None) or exact \
        or best_product(candidates, goods, hs_code)
    if not choice:  # never pick a product with a different HS code
        raise RuntimeError(f"The list has no product with HS code {hs_code}. "
                           "Type the name in 'Product'.")
    return choice


def select_product(driver, choice):
    """Select it, then check that the page did not reset the list afterwards."""
    box = click_dropdown(driver)
    try:
        result = driver.execute_script(FILL_JS, "Product", choice)
    finally:
        driver.execute_script(CLOSE_DROPDOWN_JS, box)
    if result != "ok":
        raise RuntimeError(result.split(".")[0])
    settle(driver)
    shown = driver.execute_script(SELECTED_JS)
    if " ".join((shown or "").split()).lower() != " ".join(choice.split()).lower():
        raise RuntimeError(f"the selection changed back to '{shown or 'nothing'}'")


def add_product(driver, hs_code, goods, choice=""):
    """Open the Product Details window and select the product, with retries.

    Only the selection is retried. Nothing has been added at this point, so a
    retry cannot create a duplicate line.
    """
    options, wanted = [], choice
    for attempt in range(1, SELECT_TRIES + 1):
        try:
            options = open_products(driver)
            wanted = choice or choose_product(options, hs_code, goods)
            select_product(driver, wanted)
            break
        except (RuntimeError, WebDriverException) as e:
            if attempt == SELECT_TRIES:  # list only the likely ones
                close = match_product(options, hs_code, goods)[1]
                raise RuntimeError(
                    f"Could not select '{wanted or goods}' after {SELECT_TRIES} "
                    f"tries ({e}). Likely options: {'; '.join(close) or 'none found'}")
            close_products(driver)
    if choice:
        remember_choice(hs_code, goods, choice)
    return wanted


def product_inputs(number, block, items, key, title):
    """The boxes for one product. Returns what the bot needs to enter it."""
    import streamlit as st

    line = next((x for x in title.splitlines() if "HTS.CODE" in x), "")
    code = re.search(r"HTS\.CODE\s*:\s*(\d+)", line)
    name = line.split("(")[0].strip()  # from the HTS.CODE line
    mine = [i for i in items if i["Goods"] == number]
    lines = product_lines(mine)
    tag = f"{key}:{number}"
    with st.expander(f"{number + 1}. {name or 'Product'} - {len(lines)} PO line(s)"):
        description = st.text_area("Item description", block, height=150,
                                   key=f"description:{tag}").strip()
        hs_code = st.text_input("HTS code", code[1] if code else "", key=f"hs:{tag}")
        goods = st.text_input("Goods name", name, key=f"goodsname:{tag}")
        choice = st.text_input("Product (blank = first match)", key=f"product:{tag}")
        amounts = {}
        for item in mine:
            line_name = next(iter(product_lines([item])))
            amounts[line_name] = amounts.get(line_name, 0) + (item["Amount"] or 0)
        text = st.text_area(
            "PO lines (one per line: description | quantity | FOB USD)",
            "\n".join(f"{n} | {q} | {amounts[n]:.2f}" for n, q in lines.items()),
            key=f"polines:{tag}")
    rows = [[part.strip() for part in row.rsplit("|", 2)]
            for row in text.splitlines() if row.strip()]
    ready = bool(description and hs_code.strip() and goods and rows
                 and all(len(r) == 3 and all(r) for r in rows))
    return {"label": f"{number + 1}. {goods}", "ready": ready, "number": number,
            "description": description,
            "hs": hs_code.strip(), "goods": goods, "choice": choice.strip(),
            "rows": rows}


def add_pairs(driver, entries, marks, skip_first_item=False):
    """Item 1, product 1, then item 2, product 2, and so on."""
    import streamlit as st

    for position, p in enumerate(entries):
        part = "Item"
        try:
            if position or not skip_first_item:
                if not driver.execute_script(WINDOW_OPEN_JS):
                    fill_and_add_item(driver, {})  # opens the Add Item window
                add_item(driver, marks if p["number"] == 0 else "", p["description"])
                st.write(f"{p['label']}: item added")
            part = "Product"
            resumed = position == 0 and skip_first_item
            picked = ""
            for name, quantity, fob in p["rows"]:  # one product entry per PO line
                part = f"Product ({name.split()[0]})"
                if (resumed and driver.execute_script(OPTIONS_JS) is None
                        and driver.execute_script(LISTED_JS, name)):
                    continue  # this PO was added before the stop
                picked = add_product(driver, p["hs"], p["goods"], p["choice"])
                fill_product_items(driver, fob.replace(",", ""), [[name, quantity]])
            st.write(f"{p['label']}: {picked}, {len(p['rows'])} PO line(s) added")
            if picked and needs_check(picked, p["goods"]):
                st.warning(f"CHECK {p['label']}: the bot picked the nearest "
                           f"name, {picked}")
            if picked and product_rules.code_differs(product_rules.code(picked), p["hs"]):
                st.warning(f"CHECK {p['label']}: invoice HS code {p['hs']}, "
                           f"but the selected product is {picked}")
        except Exception as e:
            raise RuntimeError(f"{part} {p['label']}: {e}")


def split_styles(descriptions, items):
    """One item per STYLE NO., each followed by only its own PO lines.

    Styles are matched in invoice order to runs of PO lines with the same Style.
    If the counts differ, the block is not split.
    """
    blocks, lines, unsplit, titles = [], [], [], []
    for number, block in enumerate(descriptions):
        mine = [i for i in items if i["Goods"] == number]
        groups = []
        for item in mine:
            if not groups or groups[-1][-1]["Style"] != item["Style"]:
                groups.append([])
            groups[-1].append(item)

        header, parts, pending = [], [], []
        for line in block.splitlines():
            if line.strip().upper().startswith("STYLE NO"):
                parts.append((pending, [line]))
                pending = []
            elif parts and line.strip().upper().startswith("PO.NO"):
                parts[-1][1].append(line)  # column heading stays under its style
            elif not line.strip():
                continue
            elif parts:
                pending.append(line)  # a new fabric line for the next style
            else:
                header.append(line)

        if len(parts) > 1 and len(parts) == len(groups):
            for position, ((own, style), group) in enumerate(zip(parts, groups)):
                # invoice text as written: the heading appears only once
                text = own if position else header + own
                titles.append(next((x for x in header if "HTS.CODE" in x), ""))
                lines += [{**i, "Goods": len(blocks)} for i in group]
                blocks.append("\n".join(text + style))
        else:
            if len(parts) > 1:
                unsplit.append((len(blocks) + 1, len(parts), len(groups)))
            lines += [{**i, "Goods": len(blocks)} for i in mine]
            blocks.append(block)
            titles.append(block)
    return blocks, lines, unsplit, titles


def render_product(get_driver, descriptions=(), key="manual", items=()):
    import streamlit as st

    st.subheader("9. Items and products")
    blocks, lines, unsplit, titles = split_styles(descriptions or [""], items)
    for number, styles, groups in unsplit:
        st.warning(f"Item {number} was not split: {styles} styles but {groups} "
                   "groups of PO lines. Check it before adding.")
    key = f"{key}:original"
    entries = [product_inputs(n, block, lines, key, titles[n])
               for n, block in enumerate(blocks)]
    start = st.selectbox(
        "Start at (change only to continue after a stop)",
        range(len(entries)), key=f"start:{key}",
        format_func=lambda i: entries[i]["label"])
    skip = st.checkbox("This item is already added, continue with its product",
                       key=f"skip:{key}:{start}")
    todo = entries[start:]
    ready = all(p["ready"] for p in todo)
    marks = st.session_state.get("marks_value", "")

    plan_step("Items and products", ready,
              lambda d: add_pairs(d, todo, marks, skip))
    if st.button(f"Add {len(todo)} item(s) with products", disabled=not ready):
        driver = get_driver()
        if not driver:
            st.warning("Firefox is not open. Log in from the sidebar first.")
            return
        try:
            add_pairs(driver, todo, marks, skip)
            st.success("Items and products added. Check them in Firefox.")
        except Exception as e:
            st.error(str(e))


# the + button sits in the same row as the Quantity box
CLICK_PLUS_JS = """
const q = Array.from(document.querySelectorAll('[placeholder="Quantity"]'))
  .find(e => e.getClientRects().length);
for (let p = q && q.parentElement; p; p = p.parentElement) {
  const b = p.querySelector('button, a.btn, input[type=button]');
  if (b) { b.click(); return true; }
}
return false;
"""

FILL_ROW_JS = """
for (const [name, value] of Object.entries(arguments[0])) {
  const box = Array.from(document.querySelectorAll(`[placeholder="${name}"]`))
    .find(e => e.getClientRects().length);
  if (!box) return name + ' box not found';
  box.value = value;
  for (const type of ['input', 'change', 'blur'])
    box.dispatchEvent(new Event(type, {bubbles: true}));
}
return 'ok';
"""

LISTED_JS = """
const flat = t => t.replace(/\\s+/g, ' ');
return Array.from(document.querySelectorAll('td'))
  .some(c => flat(c.textContent).includes(flat(arguments[0])));
"""


def product_lines(items):
    """{'PO    Market PO    Article': quantity}; repeated lines are added up."""
    lines = {}
    for i in items:
        name = "    ".join(str(i[k]) for k in ("PO", "Market PO", "Article"))
        lines[name] = lines.get(name, 0) + i["Qty"]
    return lines


FOB_BOX_JS = """
const tag = Array.from(document.querySelectorAll('label')).find(l =>
  l.getClientRects().length && l.innerText.replace('*', '').trim() === 'Product FOB');
for (let p = tag && tag.parentElement; p; p = p.parentElement) {
  const box = p.querySelector('input:not([type=hidden])');
  if (box) return box;
}
return null;
"""


def type_fob(driver, fob):
    """Type like a person (the box reformats pasted values), then read it back."""
    box = driver.execute_script(FOB_BOX_JS)
    if not box:
        raise RuntimeError("Product FOB box not found. Is the product window open?")
    box.click()
    box.send_keys(Keys.CONTROL, "a")
    box.send_keys(Keys.DELETE)
    box.send_keys(fob)
    box.send_keys(Keys.TAB)
    shown = box.get_attribute("value")
    try:
        right = abs(float(shown.replace(",", "")) - float(fob)) < 0.005
    except ValueError:
        right = False
    if not right:
        raise RuntimeError(f"Product FOB shows '{shown}' but should be {fob}. "
                           "Type it by hand in Firefox before adding.")


QTY_BOX_JS = """
return Array.from(document.querySelectorAll('[placeholder="Quantity"]'))
  .find(e => e.getClientRects().length) || null;
"""


def type_quantity(driver, quantity):
    """Type the quantity key by key, then make sure the box kept the same number."""
    box = driver.execute_script(QTY_BOX_JS)
    if not box:
        raise RuntimeError("Quantity box not found.")
    box.click()
    box.send_keys(Keys.CONTROL, "a")
    box.send_keys(Keys.DELETE)
    box.send_keys(str(quantity))
    box.send_keys(Keys.TAB)
    shown = box.get_attribute("value")
    # a comma only groups thousands; a dot would turn 1,857 into 1.857
    if shown.replace(",", "") != str(quantity):
        raise RuntimeError(f"Quantity shows '{shown}' but should be {quantity}.")


def keep_spaces(text):
    """Web tables squeeze repeated spaces; non-breaking spaces stay visible."""
    return re.sub(" {2,}", lambda m: "\u00a0" * len(m[0]), text)


def fill_product_items(driver, fob, rows):
    """Enter Product FOB, add each row with +, then click the window's Add."""
    type_fob(driver, fob)
    settle(driver)
    for name, quantity in rows:
        if driver.execute_script(LISTED_JS, name):
            continue  # already in the table, do not add twice
        result = driver.execute_script(
            FILL_ROW_JS, {"Description": keep_spaces(name)})
        if result != "ok":
            raise RuntimeError(result)
        type_quantity(driver, quantity)
        if not driver.execute_script(CLICK_PLUS_JS):
            raise RuntimeError("+ button not found.")
        try:
            WebDriverWait(driver, 10).until(
                lambda d: d.execute_script(LISTED_JS, name))
        except Exception:
            raise RuntimeError(f"Clicked +, but the line did not appear: {name}")
        settle(driver)
    # only reached when the FOB and every line are in
    click_add(driver)
    try:
        WebDriverWait(driver, 10).until(lambda d: not d.execute_script(FOB_BOX_JS))
    except Exception:
        raise RuntimeError("Clicked Add, but the window is still open. Check Firefox.")
    settle(driver)
