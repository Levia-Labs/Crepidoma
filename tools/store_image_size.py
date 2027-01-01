"""Read the pixel size of a PNG or JPEG from its header.

Usage: from store_image_size import image_size
"""

import struct
from pathlib import Path

PNG = b"\x89PNG\r\n\x1a\n"
JPEG = b"\xff\xd8"
# JPEG start-of-frame markers carry the size; C4, C8 and CC are tables, not frames (ITU T.81).
FRAMES = frozenset(range(0xC0, 0xD0)) - {0xC4, 0xC8, 0xCC}
BARE = frozenset(range(0xD0, 0xD8)) | {0x01}


def jpeg_size(handle) -> tuple[int, int]:
    handle.seek(len(JPEG))
    while handle.read(1) == b"\xff":
        marker = handle.read(1)
        while marker == b"\xff":
            marker = handle.read(1)
        if not marker or marker[0] in (0xD9, 0xDA):
            break
        if marker[0] in BARE:
            continue
        head = handle.read(2)
        if len(head) < 2 or int.from_bytes(head) < 2:
            break
        if marker[0] in FRAMES:
            frame = handle.read(5)
            if len(frame) < 5:
                break
            height, width = struct.unpack(">xHH", frame)
            return width, height
        handle.seek(int.from_bytes(head) - 2, 1)
    raise ValueError("JPEG without a frame header")


def image_size(path: Path) -> tuple[int, int]:
    """(width, height); ValueError when the file is not a readable PNG or JPEG."""
    with path.open("rb") as handle:
        head = handle.read(24)
        if head.startswith(PNG) and len(head) == 24 and head[12:16] == b"IHDR":
            return struct.unpack(">II", head[16:24])
        if head.startswith(JPEG):
            return jpeg_size(handle)
    raise ValueError("not a PNG or JPEG image")
