"""Read Excel (.xlsx) and CSV files, and make the Excel template."""
import io
from datetime import date, datetime

from openpyxl import Workbook, load_workbook
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.worksheet.datavalidation import DataValidation

from .tag_models import TAG_MODELS

# Other names people use for the same column -> our name.
ALIASES = {
    "label": "label_id", "label_id": "label_id", "label_code": "label_id", "tag": "label_id", "tag_id": "label_id", "esl_id": "label_id",
    "store": "store", "store_code": "store", "store_id": "store", "branch": "store", "site": "store",
    "size": "size", "tag_size": "size", "label_size": "size", "model": "size",
    "sku": "sku", "article": "sku", "article_number": "sku", "item": "sku", "item_code": "sku", "product_code": "sku",
    "ean": "ean", "barcode": "ean", "gtin": "ean",
    "name": "name", "product_name": "name", "description": "name", "item_name": "name",
    "unit": "unit", "uom": "unit", "pack_size": "unit",
    "price": "price", "regular_price": "price", "selling_price": "price",
    "promo_price": "promo_price", "promo": "promo_price", "offer_price": "promo_price", "sale_price": "promo_price",
    "valid_from": "valid_from", "start": "valid_from", "start_date": "valid_from", "price_from": "valid_from",
    "ap": "ap_id", "ap_id": "ap_id", "access_point": "ap_id",
}

TEMPLATE_COLUMNS = ["label_id", "store", "size", "sku", "ean", "name", "unit", "price", "promo_price", "valid_from", "ap_id"]
TEMPLATE_HELP = {
    "label_id": "Code printed on the tag (required)",
    "store": "Store code (required)",
    "size": f"Tag size: {', '.join(TAG_MODELS)} (required)",
    "sku": "Product code (required)",
    "ean": "Barcode",
    "name": "Product name shown on the label (required)",
    "unit": "For example 1 kg, 500 ml",
    "price": "Regular price (required)",
    "promo_price": "Offer price, leave empty if none",
    "valid_from": "When the price starts. Empty = now",
    "ap_id": "Access point (optional)",
}


def _key(header) -> str:
    k = str(header or "").strip().lower().replace(" ", "_").replace("-", "_")
    return ALIASES.get(k, k)


def _cell(v) -> str:
    if v is None:
        return ""
    if isinstance(v, bool):
        return str(v)
    if isinstance(v, float) and v.is_integer():
        return str(int(v))
    if isinstance(v, datetime):
        return v.isoformat(sep=" ", timespec="minutes")
    if isinstance(v, date):
        return v.isoformat()
    return str(v).strip()


def read_xlsx(data: bytes) -> list[tuple[str, list[dict]]]:
    """Every sheet as (name, rows). The first non-empty row is the header."""
    try:
        wb = load_workbook(io.BytesIO(data), read_only=True, data_only=True)
    except Exception as e:  # noqa: BLE001
        raise ValueError(f"Could not open the Excel file: {e}") from e
    out = []
    for ws in wb.worksheets:
        rows = ws.iter_rows(values_only=True)
        header = None
        for r in rows:
            if any(c not in (None, "") for c in r):
                header = [_key(c) for c in r]
                break
        if not header:
            continue
        items = []
        for r in rows:
            if not any(c not in (None, "") for c in r):
                continue
            items.append({h: _cell(v) for h, v in zip(header, r) if h})
        out.append((ws.title, items))
    wb.close()
    return out


def normalize_rows(rows: list[dict]) -> list[dict]:
    return [{_key(k): _cell(v) for k, v in r.items() if k} for r in rows]


def make_template() -> bytes:
    wb = Workbook()
    ws = wb.active
    ws.title = "Labels"
    ws.append(TEMPLATE_COLUMNS)
    samples = [
        ["TAG001", "S001", "2.9", "100001", "6281007012345", "Fresh Full Cream Milk", "1 L", 6.50, None, None, "AP-S001-1"],
        ["TAG002", "S001", "2.9", "100002", "6281007054321", "Basmati Rice Premium Long Grain", "5 kg", 42.00, 35.95, None, "AP-S001-1"],
        ["TAG003", "S001", "4.2", "100003", "6291003001234", "Bottled Drinking Water", "6 x 1.5 L", 9.75, None, None, "AP-S001-1"],
        ["TAG004", "S001", "2.13", "100004", "6281034567890", "Whole Wheat Bread", "600 g", 4.25, None, None, "AP-S001-1"],
        ["TAG005", "S001", "2.13", "100005", "5000159407236", "Milk Chocolate Bar", "90 g", 7.00, None, None, "AP-S001-1"],
    ]
    for r in samples:
        ws.append(r)
    head = PatternFill("solid", fgColor="1F3A5F")
    for c in ws[1]:
        c.font = Font(bold=True, color="FFFFFF")
        c.fill = head
        c.alignment = Alignment(vertical="center")
    widths = {"label_id": 12, "store": 9, "size": 7, "sku": 11, "ean": 16, "name": 34, "unit": 11,
              "price": 9, "promo_price": 12, "valid_from": 18, "ap_id": 12}
    for i, col in enumerate(TEMPLATE_COLUMNS, 1):
        letter = ws.cell(row=1, column=i).column_letter
        ws.column_dimensions[letter].width = widths[col]
        if col in ("sku", "ean", "label_id"):
            for row in range(2, 1001):
                ws.cell(row=row, column=i).number_format = "@"  # text, keeps leading zeros
        if col in ("price", "promo_price"):
            for row in range(2, 1001):
                ws.cell(row=row, column=i).number_format = "0.00"
        if col == "valid_from":
            for row in range(2, 1001):
                ws.cell(row=row, column=i).number_format = "yyyy-mm-dd hh:mm"
    ws.freeze_panes = "A2"
    dv = DataValidation(type="list", formula1='"' + ",".join(TAG_MODELS) + '"', allow_blank=False)
    dv.add(f"C2:C1000")
    ws.add_data_validation(dv)

    help_ws = wb.create_sheet("Help")
    help_ws.append(["Column", "What to put"])
    for c in help_ws[1]:
        c.font = Font(bold=True, color="FFFFFF")
        c.fill = head
    for col in TEMPLATE_COLUMNS:
        help_ws.append([col, TEMPLATE_HELP[col]])
    help_ws.append([])
    help_ws.append(["Note", "One row per label. Upload again any time: only changed labels are updated."])
    help_ws.column_dimensions["A"].width = 14
    help_ws.column_dimensions["B"].width = 70

    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()
