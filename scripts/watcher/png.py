"""Turn raw BGRX pixels into a PNG using only the standard library."""

import struct
import zlib


def _chunk(kind, data):
    return struct.pack(">I", len(data)) + kind + data + struct.pack(">I", zlib.crc32(kind + data))


def encode(raw, width, height, level=4):
    """Encode tightly packed BGRX bytes (4 per pixel, no row padding)."""
    rgb = bytearray(width * height * 3)
    rgb[0::3] = raw[2::4]
    rgb[1::3] = raw[1::4]
    rgb[2::3] = raw[0::4]
    row = width * 3
    view = memoryview(rgb)
    lines = b"".join(b"\0" + view[y * row:(y + 1) * row] for y in range(height))
    return (
        b"\x89PNG\r\n\x1a\n"
        + _chunk(b"IHDR", struct.pack(">IIBBBBB", width, height, 8, 2, 0, 0, 0))
        + _chunk(b"IDAT", zlib.compress(lines, level))
        + _chunk(b"IEND", b"")
    )


def crop(raw, width, box):
    """Cut (x, y, w, h) out of tightly packed 4-byte pixels."""
    x, y, w, h = box
    stride = width * 4
    return b"".join(raw[r * stride + x * 4:r * stride + (x + w) * 4] for r in range(y, y + h))
