"""Turns label content into a picture for one tag size.

The output is a 3-color image (white, black, red), the same colors e-paper tags show.
Note: Arabic text needs extra work (shaping + right-to-left). Add it later with
the 'arabic-reshaper' and 'python-bidi' packages and an Arabic font.
"""
import hashlib
import io
import json
from dataclasses import asdict, dataclass
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

from . import config
from .tag_models import size_of

WHITE, BLACK, RED = (255, 255, 255), (0, 0, 0), (200, 16, 16)

_FONT_DIRS = [
    Path(__file__).parent / "fonts",
    Path("/usr/share/fonts/truetype/dejavu"),
    Path("C:/Windows/Fonts"),
    Path("/Library/Fonts"),
]
# Inter is bundled in app/fonts so labels look the same on every computer.
_FONT_FILES = {
    "regular": ["Inter-Medium.otf", "DejaVuSans.ttf", "arial.ttf"],
    "bold": ["Inter-Bold.otf", "DejaVuSans-Bold.ttf", "arialbd.ttf"],
    "heavy": ["Inter-ExtraBold.otf", "DejaVuSans-Bold.ttf", "arialbd.ttf"],
}
_cache: dict = {}


def _font(size: int, bold: bool | str = False) -> ImageFont.FreeTypeFont | ImageFont.ImageFont:
    kind = bold if isinstance(bold, str) else ("bold" if bold else "regular")
    key = (kind, size)
    if key not in _cache:
        _cache[key] = None
        for d in _FONT_DIRS:
            for name in _FONT_FILES[kind]:
                p = d / name
                if p.exists() and _cache[key] is None:
                    _cache[key] = ImageFont.truetype(str(p), size)
        if _cache[key] is None:
            _cache[key] = ImageFont.load_default(size)
    return _cache[key]


@dataclass
class LabelContent:
    name: str
    price: float
    promo_price: float | None
    unit: str
    sku: str
    ean: str
    currency: str = config.CURRENCY
    model: str = "2.9"
    template: str = "standard"

    def content_hash(self) -> str:
        return hashlib.sha256(json.dumps(asdict(self), sort_keys=True).encode()).hexdigest()


def _wrap(draw, text: str, font, max_w: int, max_lines: int) -> list[str]:
    words, lines, cur = text.split(), [], ""
    for w in words:
        test = f"{cur} {w}".strip()
        if draw.textlength(test, font=font) <= max_w:
            cur = test
        else:
            if cur:
                lines.append(cur)
            cur = w
    if cur:
        lines.append(cur)
    if len(lines) > max_lines:
        lines = lines[:max_lines]
        while lines[-1] and draw.textlength(lines[-1] + "...", font=font) > max_w:
            lines[-1] = lines[-1][:-1]
        lines[-1] += "..."
    return lines


def _money(v: float) -> str:
    return f"{v:,.2f}"


def render(c: LabelContent) -> Image.Image:
    """Draw the label on two layers (black and red), then join them.

    Each layer is drawn smooth and then cut at 50%. The result has only pure
    white, black and red pixels, like real e-paper, but with clean shapes.
    """
    w, h = size_of(c.model)
    blk = Image.new("L", (w, h), 0)
    red = Image.new("L", (w, h), 0)
    db, dr = ImageDraw.Draw(blk), ImageDraw.Draw(red)
    pad = max(6, round(h * 0.06))
    on_promo = c.promo_price is not None and c.promo_price < c.price
    y = 0

    # 1. Offer band (red, full width) with white text
    if on_promo:
        band_h = max(15, round(h * 0.15))
        dr.rectangle((0, 0, w, band_h), fill=255)
        bf = _font(max(9, round(band_h * 0.58)), "bold")
        dr.text((pad, band_h / 2), "OFFER", font=bf, fill=0, anchor="lm")
        dr.text((w - pad, band_h / 2), f"SAVE {c.currency} {_money(c.price - c.promo_price)}", font=bf, fill=0, anchor="rm")
        y = band_h

    # 2. Product name (up to 2 lines) and unit
    y += round(pad * 0.8)
    name_font = _font(max(10, round(h * 0.11)), "bold")
    for line in _wrap(db, c.name, name_font, w - 2 * pad, 2):
        db.text((pad, y), line, font=name_font, fill=255)
        y += round(name_font.size * 1.18)
    unit_font = _font(max(9, round(h * 0.078)))
    if c.unit:
        db.text((pad, y), c.unit, font=unit_font, fill=255)
        y += round(unit_font.size * 1.2)

    # 3. Footer: thin line, SKU left, barcode right
    foot_font = _font(max(8, round(h * 0.064)))
    foot_y = h - round(pad * 0.7) - foot_font.size
    line_y = foot_y - round(pad * 0.5)
    db.line((pad, line_y, w - pad, line_y), fill=255, width=1)
    db.text((pad, foot_y), f"SKU {c.sku}", font=foot_font, fill=255)
    if c.ean:
        db.text((w - pad, foot_y), c.ean, font=foot_font, fill=255, anchor="ra")

    # 4. Price: big whole part, decimals small and raised, currency under them
    top, base = y + pad * 0.3, line_y - pad * 0.7
    value = c.promo_price if on_promo else c.price
    whole, dec = f"{value:.2f}".split(".")  # no comma: it would hang below the line
    draw = dr if on_promo else db
    was_font = _font(max(9, round(h * 0.085)), "bold")
    old = f"{c.currency} {_money(c.price)}"
    old_w = db.textlength(old, font=was_font) if on_promo else 0
    max_w = w - 2 * pad - (old_w + pad * 1.5 if on_promo else 0)
    size = max(14, round((base - top) / 0.73))
    while True:
        big, small, cur_font = _font(size, "heavy"), _font(max(8, round(size * 0.4)), "heavy"), _font(max(7, round(size * 0.2)), "bold")
        ww = draw.textlength(whole, font=big)
        side = max(draw.textlength(dec, font=small), db.textlength(c.currency, font=cur_font))
        if ww + side + 3 <= max_w or size <= 12:
            break
        size -= 1
    x_end = w - pad - side - 3
    draw.text((x_end, base), whole, font=big, fill=255, anchor="rs")
    cap_top = base - (big.getbbox("0", anchor="ls")[3] - big.getbbox("0", anchor="ls")[1])
    small_cap = small.getbbox("0", anchor="ls")[3] - small.getbbox("0", anchor="ls")[1]
    draw.text((x_end + 3, cap_top + small_cap), dec, font=small, fill=255, anchor="ls")
    db.text((x_end + 3, base), c.currency, font=cur_font, fill=255, anchor="ls")

    # 5. Old price, struck through (offer only)
    if on_promo:
        db.text((pad, base - was_font.size * 1.35), "Was", font=_font(max(8, round(h * 0.07))), fill=255, anchor="ls")
        db.text((pad, base), old, font=was_font, fill=255, anchor="ls")
        ow = db.textlength(old, font=was_font)
        mid = base - was_font.size * 0.36
        db.line((pad - 1, mid, pad + ow + 1, mid), fill=255, width=max(2, was_font.size // 8))

    # Join layers: white base, black where black, red on top.
    cut = lambda v: 255 if v >= 128 else 0  # noqa: E731
    out = Image.new("RGB", (w, h), WHITE)
    out.paste(BLACK, mask=blk.point(cut))
    out.paste(RED, mask=red.point(cut))
    return out


def render_png(c: LabelContent) -> bytes:
    buf = io.BytesIO()
    render(c).save(buf, format="PNG")
    return buf.getvalue()
