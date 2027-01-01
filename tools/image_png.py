"""Decode 8-bit RGB and RGBA non-interlaced PNG files with the standard library only.

Usage: from image_png import decode
"""

import struct
import zlib

SIGNATURE = b"\x89PNG\r\n\x1a\n"  # fixed by the PNG specification
CHANNELS = {2: 3, 6: 4}  # PNG colour type to bytes per pixel at 8 bits
MAX_PIXELS = 64_000_000  # upper bound, to fail before memory runs out


def chunks(data: bytes) -> list[tuple[bytes, bytes]]:
    found, at = [], len(SIGNATURE)
    while at + 8 <= len(data):
        length, tag = struct.unpack(">I4s", data[at : at + 8])
        found.append((tag, data[at + 8 : at + 8 + length]))
        at += 12 + length
        if tag == b"IEND":
            break
    return found


def unfilter(raw: bytes, width: int, height: int, bpp: int) -> list[bytearray]:
    """Undo the five scanline filters."""
    stride = width * bpp
    rows: list[bytearray] = []
    previous = bytearray(stride)
    for line in range(height):
        at = line * (stride + 1)
        kind = raw[at]
        row = bytearray(raw[at + 1 : at + 1 + stride])
        if kind == 1:
            for i in range(bpp, stride):
                row[i] = (row[i] + row[i - bpp]) & 255
        elif kind == 2:
            for i in range(stride):
                row[i] = (row[i] + previous[i]) & 255
        elif kind == 3:
            for i in range(stride):
                left = row[i - bpp] if i >= bpp else 0
                row[i] = (row[i] + ((left + previous[i]) >> 1)) & 255
        elif kind == 4:
            for i in range(stride):
                a = row[i - bpp] if i >= bpp else 0
                b = previous[i]
                c = previous[i - bpp] if i >= bpp else 0
                pa, pb, pc = abs(b - c), abs(a - c), abs(a + b - 2 * c)
                predicted = a if pa <= pb and pa <= pc else (b if pb <= pc else c)
                row[i] = (row[i] + predicted) & 255
        elif kind:
            raise ValueError(f"unknown scanline filter {kind}")
        rows.append(row)
        previous = row
    return rows


def decode(data: bytes) -> tuple[int, int, int, list[bytearray]]:
    """Width, height, bytes per pixel and the unfiltered rows; ValueError on anything else."""
    if not data.startswith(SIGNATURE):
        raise ValueError("not a PNG file")
    parts = chunks(data)
    head = next((body for tag, body in parts if tag == b"IHDR"), b"")
    if len(head) < 13:
        raise ValueError("PNG has no IHDR")
    width, height, depth, kind, _, _, interlace = struct.unpack(">IIBBBBB", head[:13])
    if interlace:
        raise ValueError("interlaced PNG is not supported")
    if depth != 8:
        raise ValueError(f"{depth}-bit PNG is not supported, only 8-bit")
    if kind not in CHANNELS:
        raise ValueError(f"PNG colour type {kind} is not supported, only RGB (2) and RGBA (6)")
    if not 0 < width * height <= MAX_PIXELS:
        raise ValueError(f"PNG size {width}x{height} is not supported")
    bpp = CHANNELS[kind]
    wanted = height * (1 + width * bpp)
    try:
        packed = b"".join(body for tag, body in parts if tag == b"IDAT")
        raw = zlib.decompressobj().decompress(packed, wanted)
    except zlib.error as error:
        raise ValueError(f"corrupt image data: {error}") from error
    if len(raw) < wanted:
        raise ValueError("truncated image data")
    return width, height, bpp, unfilter(raw, width, height, bpp)
