"""Read a Trax invoice workbook (the INV(...) sheets only)."""
import re

import openpyxl

ALIASES = {
    "NETHERLAND": "Netherlands", "THE NETHERLANDS": "Netherlands",
    "UNITED KINGDOM": "UK", "UNITED STATES": "USA",
    "UNITED ARAB EMIRATES": "UAE", "TURKEY": "Türkiye",
}


# Matches INV(...), INV (...), Inv, INVOICE, Invoice (...)
INVOICE_SHEET = re.compile(r"\s*INV(?:OICE)?\.?\s*([(（].*)?$", re.IGNORECASE)
PACKING_SHEET = re.compile(r"\s*(?:PL|PACKING(?:\s*LIST)?)\.?\s*([(（].*)?$", re.IGNORECASE)


def load(file):
    return openpyxl.load_workbook(file, data_only=True)


def invoice_sheets(wb):
    return [n for n in wb.sheetnames if INVOICE_SHEET.match(n)]


def packing_sheet(wb, invoice):
    """The packing list that belongs to an invoice sheet, or None."""
    def suffix(match):
        return "".join((match.group(1) or "").split()).upper()

    wanted = suffix(INVOICE_SHEET.match(invoice))
    for name in wb.sheetnames:
        match = PACKING_SHEET.match(name)
        if match and suffix(match) == wanted:
            return name
    return None


def _text(value):
    return "" if value is None else str(value).strip()


def _number(value):
    try:
        return float(_text(value).replace(",", "").split()[0])
    except (ValueError, IndexError):
        return None


def _rows(ws):
    for row in ws.iter_rows(min_col=1, values_only=True):
        yield [_text(v) for v in row]


def _after(rows, label):
    """First filled cell to the right of a label such as 'TOTAL N.W.:'."""
    for row in rows:
        for i, cell in enumerate(row):
            if cell.upper().startswith(label):
                same_cell = cell[len(label):].lstrip(" .:")
                if same_cell:  # 'TOTAL N.W.:   4.90  KGS.' in one cell
                    return same_cell
                return next((c for c in row[i + 1:] if c), "")
    return ""


def find_columns(rows):
    """Column positions of the item table, taken from its headings if it moved."""
    def find(row, label):
        return next((i for i, c in enumerate(row) if c.upper().startswith(label)), None)

    po_row = next((r for r in rows if find(r, "PO.NO") is not None), None)
    if po_row is None or find(po_row, "PO.NO") == 1:  # the original layout
        return {"text": 1, "market": 2, "article": 5, "qty": 7, "price": 9, "amount": 10}
    cols = {"text": find(po_row, "PO.NO"), "market": find(po_row, "CUSTOMER PO"),
            "article": find(po_row, "ART.NO")}
    for key, label in (("qty", "QUANTITY"), ("price", "PRICE"), ("amount", "AMOUNT")):
        cols[key] = next((find(r, label) for r in rows if find(r, label) is not None), None)
    missing = [k for k, v in cols.items() if v is None]
    if missing:
        raise ValueError(f"Item table headings not found: {', '.join(missing)}")
    return cols


def read_consignee(rows):
    """(name, address) beside and below 'CONSIGNEE :' (one cell or several rows)."""
    for start, row in enumerate(rows):
        label = next((i for i, c in enumerate(row)
                      if c.upper().startswith("CONSIGNEE")), None)
        if label is None:
            continue
        col = next((i for i in range(label + 1, len(row)) if row[i]), None)
        if col is None:
            break
        lines = []
        for n, below in enumerate(rows[start:start + 12]):
            if n and any(below[:col]):  # the next label starts here
                break
            lines += [x.strip() for x in below[col].splitlines() if x.strip()]
        return (lines[0], "\n".join(lines[1:])) if lines else ("", "")
    return "", ""


def read_descriptions(rows):
    """One description per HTS.CODE block: every style, up to the next block or marks."""
    blocks, customer, printed, open_block, headed = [], "", "", False, False
    text = find_columns(rows)["text"]
    for r in rows:
        line = r[text]
        if line.upper().startswith("CUSTOMER NO"):
            customer = line
        elif "HTS.CODE" in line:
            # the customer line only on its first item (or when the customer changes)
            blocks.append([customer, line] if customer != printed else [line])
            printed = customer
            open_block, headed = True, False
        elif line.upper().startswith("SHIPPING MARK"):
            open_block = False  # the footer is not part of the last item
        elif line.upper().startswith("PO.NO"):
            if open_block and not headed:  # column headings, once per block
                blocks[-1].append("    ".join(" ".join(c.split()) for c in r[text:] if c))
                headed = True
        elif (line and open_block and not line.isdigit()
              and not line.upper().startswith(("TOTAL", "GRAND TOTAL"))):
            blocks[-1].append(line)
    return ["\n".join(lines) for lines in blocks]


def read_invoice(wb, sheet, countries):
    rows = list(_rows(wb[sheet]))
    everything = "\n".join(c for row in rows for c in row if c)

    number = re.search(r"INV\.NO\.\s*(\S+)", everything)
    date = re.search(r"DATE\s*:\s*(.+)", everything)
    col = find_columns(rows)
    t = col["text"]
    route = next((r[t] for r in rows if re.match(r"BY (SEA|AIR|TRUCK|BOAT)", r[t])), "")
    to = re.search(r"\bTO\s+([A-ZÜ ]+?)\s*$", route.upper())
    raw = to.group(1).strip() if to else ""
    country = ALIASES.get(raw) or next((c for c in countries if c.upper() == raw), None)

    items, description, style, goods = [], "", "", -1
    for r in rows:
        if "HTS.CODE" in r[t]:
            description = r[t]
            goods += 1  # same order as read_descriptions
        elif r[t].startswith("STYLE NO."):
            style = r[t].replace("STYLE NO.", "").strip()
        qty, price, amount = (_number(r[col[k]]) for k in ("qty", "price", "amount"))
        if r[t].isdigit() and qty and price is not None:
            hs = re.search(r"HTS\.CODE\s*:\s*(\d+)", description)
            items.append({
                "PO": r[t], "Market PO": r[col["market"]], "Article": r[col["article"]], "Style": style,
                "HS code": hs.group(1) if hs else "",
                "Description": description.split("(")[0].strip(),
                "Qty": int(qty), "Price": price, "Amount": amount, "Goods": goods,
            })

    consignee, address = read_consignee(rows)
    header = {
        "Invoice no": number.group(1) if number else "",
        "Invoice date": date.group(1).strip() if date else "",
        "Consignee": consignee,
        "Consignee address": address,
        "Route": " ".join(route.split()),
        "Country": country,
        "Cartons": _number(_after(rows, "TOTAL PACKED")),
        "Net weight": _number(_after(rows, "TOTAL N.W")),
        "Gross weight": _number(_after(rows, "TOTAL G.W")),
    }

    warnings = [f"{k} not found." for k, v in header.items() if v in ("", None)]
    total = _number(_after(rows, "GRAND TOTAL"))
    if not items:
        warnings.append("No item lines found.")
    elif total is not None and total != sum(i["Qty"] for i in items):
        warnings.append("Item quantities do not add up to the grand total.")
    return {"header": header, "items": items, "warnings": warnings,
            "descriptions": read_descriptions(rows)}


# the only shipping marks that are copied as written (values may follow each label)
STANDARD_MARKS = ("PONO", "QTY", "MADEINCAMBODIA", "GROSSWEIGHT", "NETWEIGHT")


def standard_or_as_per_invoice(marks):
    lines = [re.sub("[^A-Z0-9]", "", x.upper()) for x in marks.splitlines()]
    lines = [x for x in lines if x]
    same = len(lines) == len(STANDARD_MARKS) and all(
        line.startswith(label) for line, label in zip(lines, STANDARD_MARKS))
    return marks if same or not lines else "AS PER INVOICE"


def read_marks(wb, sheet):
    """Lines under 'SHIPPING MARKS:' on the invoice sheet."""
    for name in [sheet]:
        rows = [[_text(v) for v in r] for r in wb[name].iter_rows(values_only=True)]
        for start, row in enumerate(rows):
            col = next((i for i, c in enumerate(row)
                        if c.upper().startswith("SHIPPING MARK")), None)
            if col is None:
                continue
            lines = []
            for below in rows[start + 1:start + 12]:
                cells = []
                for cell in below[col:col + 5]:
                    if cell.upper().startswith("TOTAL"):  # packing totals, not marks
                        break
                    if cell:
                        cells.append(cell)
                line = " ".join(cells)
                if line:
                    lines.append(line)
                if line.upper().startswith("NET"):
                    break
            return "\n".join(lines)  # as written, without the heading
    return ""
