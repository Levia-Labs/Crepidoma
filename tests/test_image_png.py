"""Standard-library PNG decoder, against images encoded here with every scanline filter."""

import contextlib
import random
import struct
import zlib

import image_png
import pytest


def paeth(a, b, c):
    pa, pb, pc = abs(b - c), abs(a - c), abs(a + b - 2 * c)
    return a if pa <= pb and pa <= pc else (b if pb <= pc else c)


def encode(rows, width, channels, filters):
    body, previous = b"", bytes(width * channels)
    for row, kind in zip(rows, filters, strict=True):
        line = bytearray([kind])
        for i, value in enumerate(row):
            a = row[i - channels] if i >= channels else 0
            b = previous[i]
            c = previous[i - channels] if i >= channels else 0
            line.append((value - (0, a, b, (a + b) // 2, paeth(a, b, c))[kind]) & 255)
        body, previous = body + bytes(line), row
    head = struct.pack(">IIBBBBB", width, len(rows), 8, {3: 2, 4: 6}[channels], 0, 0, 0)
    out = image_png.SIGNATURE
    for tag, data in ((b"IHDR", head), (b"IDAT", zlib.compress(body)), (b"IEND", b"")):
        out += struct.pack(">I", len(data)) + tag + data + struct.pack(">I", zlib.crc32(tag + data))
    return out


def test_random_images_round_trip_through_every_filter():
    rng = random.Random(2)  # noqa: S311 - seeded test data
    for _ in range(60):
        width, height, channels = rng.randrange(1, 9), rng.randrange(1, 9), rng.choice((3, 4))
        rows = [bytes(rng.randrange(256) for _ in range(width * channels)) for _ in range(height)]
        filters = [rng.randrange(5) for _ in range(height)]
        got = image_png.decode(encode(rows, width, channels, filters))
        assert got[:3] == (width, height, channels)
        assert [bytes(row) for row in got[3]] == rows


def test_damaged_data_only_raises_value_error():
    good = encode([bytes(12)] * 4, 4, 3, [0, 1, 2, 4])
    rng = random.Random(3)  # noqa: S311 - seeded test data
    for _ in range(400):
        data = bytearray(good[: rng.randrange(len(good) + 1)])
        if data:
            data[rng.randrange(len(data))] = rng.randrange(256)
        with contextlib.suppress(ValueError):
            image_png.decode(bytes(data))


def test_unsupported_formats_are_named():
    with pytest.raises(ValueError, match="not a PNG"):
        image_png.decode(b"GIF89a")
    head = struct.pack(">IIBBBBB", 1, 1, 16, 2, 0, 0, 0)
    data = image_png.SIGNATURE + struct.pack(">I", 13) + b"IHDR" + head + bytes(4)
    with pytest.raises(ValueError, match="16-bit"):
        image_png.decode(data)
