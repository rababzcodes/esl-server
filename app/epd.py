"""Turn a label picture into the e-paper file format the Nordic ESL tags use.

File = 6-byte header + pixels, 1 bit per pixel, bit 1 = white, bit 0 = black.
Header (little endian): scan mode (1 byte), color (1 byte, 1 = black), width (2), height (2).

Scan mode 2 is what the kit's 2.13 inch images use (made with Image2Lcd):
pixels go in bands of 8 rows; for each column one byte holds 8 pixels top to bottom
(top pixel = highest bit). Scan mode 0 (4.2 inch) is plain rows, left to right.
"""
import io
import struct

from PIL import Image, ImageOps

COLOR_BLACK = 1


def to_bw(png: bytes, width: int, height: int, flip_x=False, flip_y=False, invert=False) -> Image.Image:
    """Fit the picture into width x height and make it pure black and white.

    Red becomes black (the kit's screens are black and white only).
    """
    img = Image.open(io.BytesIO(png)).convert("RGB")
    if img.size != (width, height):
        img = ImageOps.pad(img, (width, height), color=(255, 255, 255), method=Image.Resampling.NEAREST)
    gray = img.convert("L")
    bw = gray.point(lambda v: 255 if v >= 160 else 0, "L")
    if flip_x:
        bw = ImageOps.mirror(bw)
    if flip_y:
        bw = ImageOps.flip(bw)
    if invert:
        bw = ImageOps.invert(bw)
    return bw


def encode(bw: Image.Image, scan: int = 2) -> bytes:
    """Black and white picture -> tag file bytes."""
    w, h = bw.size
    px = bw.load()
    white = lambda x, y: 1 if px[x, y] >= 128 else 0  # noqa: E731
    out = bytearray()
    if scan == 2:
        if h % 8:
            raise ValueError("height must be a multiple of 8 for scan mode 2")
        for band in range(h // 8):
            for x in range(w):
                b = 0
                for bit in range(8):
                    b = (b << 1) | white(x, band * 8 + bit)
                out.append(b)
    elif scan == 0:
        if w % 8:
            raise ValueError("width must be a multiple of 8 for scan mode 0")
        for y in range(h):
            for xb in range(0, w, 8):
                b = 0
                for bit in range(8):
                    b = (b << 1) | white(xb + bit, y)
                out.append(b)
    else:
        raise ValueError(f"scan mode {scan} not supported")
    return struct.pack("<BBHH", scan, COLOR_BLACK, w, h) + bytes(out)


def decode(data: bytes) -> Image.Image:
    """Tag file bytes -> picture (to check a file)."""
    scan, _color, w, h = struct.unpack("<BBHH", data[:6])
    body = data[6:]
    img = Image.new("L", (w, h), 255)
    px = img.load()
    i = 0
    if scan == 2:
        for band in range(h // 8):
            for x in range(w):
                b = body[i]; i += 1  # noqa: E702
                for bit in range(8):
                    px[x, band * 8 + bit] = 255 if (b >> (7 - bit)) & 1 else 0
    elif scan == 0:
        for y in range(h):
            for xb in range(0, w, 8):
                b = body[i]; i += 1  # noqa: E702
                for bit in range(8):
                    px[xb + bit, y] = 255 if (b >> (7 - bit)) & 1 else 0
    return img


def png_to_tag_file(png: bytes, display: dict) -> bytes:
    bw = to_bw(png, display["width"], display["height"], display.get("flip_x", False),
               display.get("flip_y", False), display.get("invert", False))
    return encode(bw, display.get("scan", 2))
