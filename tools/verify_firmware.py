#!/usr/bin/env python3
"""Inspect an ExpressLRS unified firmware image.

Prints the appended hardware config (product name, Lua name, build options, layout keys)
plus the image hashes. Accepts both the raw image and the gzip-compressed ``.bin`` that
ESP-based web updaters expect.

Usage:
    python tools/verify_firmware.py out/firmware.bin

Exit codes:
    0  target config present
    1  bare image / unreadable config
    2  usage or file error
"""

from __future__ import annotations

import gzip
import hashlib
import json
import struct
import sys
from pathlib import Path

PRODUCT_LEN = 128
LUA_LEN = 16
DEFINES_LEN = 512
LAYOUT_LEN = 2048
BLOB_LEN = PRODUCT_LEN + LUA_LEN + DEFINES_LEN + LAYOUT_LEN


def safe_print(text: str) -> None:
    """Print without blowing up on non-UTF8 Windows console codepages."""
    encoding = sys.stdout.encoding or "utf-8"
    sys.stdout.write(text.encode(encoding, "replace").decode(encoding) + "\n")


def load_image(path: Path) -> tuple[bytes, bool]:
    data = path.read_bytes()
    if data[:2] == b"\x1f\x8b":
        return gzip.decompress(data), True
    return data, False


def image_end(data: bytes) -> int:
    """Where the appended config blob starts.

    Mirrors ExpressLRS' own ``findFirmwareEnd()``: an ESP8266/ESP8285 image repeats its
    header at 0x1000 and carries a *different* segment count there, so the count has to be
    re-read from that second header. Getting this wrong silently misaligns the blob and
    produces garbage product names.
    """
    if not data or data[0] != 0xE9:
        raise ValueError("not an ESP firmware image (bad magic)")

    segments = data[1]
    if segments == 2:  # ESP8266 / ESP8285
        header = data[0x1000:0x1008]
        if len(header) < 8:
            raise ValueError("truncated image")
        segments = header[1]
        pos = 0x1008
        is_8285 = True
    else:
        pos = 24
        is_8285 = False

    for _ in range(segments):
        if pos + 8 > len(data):
            raise ValueError("segment table runs past end of image")
        (_, size) = struct.unpack("<II", data[pos:pos + 8])
        pos += 8 + size

    pos = (pos + 16) & ~15
    if not is_8285:
        pos += 32
    return pos


def field_text(chunk: bytes) -> str:
    return chunk.split(b"\x00", 1)[0].decode("utf-8", "replace")


def looks_printable(text: str) -> bool:
    return bool(text) and all(" " <= ch <= "~" for ch in text)


def locate_blob(data: bytes) -> tuple[int, str, str, str, str]:
    """Find the config blob, tolerating a few bytes of alignment drift."""
    base = image_end(data)
    candidates = [base]
    for delta in (16, -16, 32, -32, 24, 8):
        candidates.append(base + delta)

    for offset in candidates:
        if offset < 0 or offset + BLOB_LEN > len(data):
            continue
        blob = data[offset:]
        product = field_text(blob[:PRODUCT_LEN])
        lua = field_text(blob[PRODUCT_LEN:PRODUCT_LEN + LUA_LEN])
        if looks_printable(product) and looks_printable(lua) and product != "Unified":
            defines = field_text(blob[PRODUCT_LEN + LUA_LEN:
                                      PRODUCT_LEN + LUA_LEN + DEFINES_LEN])
            layout = field_text(blob[PRODUCT_LEN + LUA_LEN + DEFINES_LEN:
                                     PRODUCT_LEN + LUA_LEN + DEFINES_LEN + LAYOUT_LEN])
            return offset, product, lua, defines, layout
    # Nothing matched: fall back to the raw numbers for diagnostics.
    blob = data[base:]
    return base, field_text(blob[:PRODUCT_LEN]), field_text(blob[PRODUCT_LEN:PRODUCT_LEN + LUA_LEN]), "", ""


def main() -> int:
    if len(sys.argv) != 2:
        safe_print(__doc__ or "")
        return 2

    path = Path(sys.argv[1])
    if not path.exists():
        safe_print(f"not found: {path}")
        return 2

    raw, compressed = load_image(path)
    digest = hashlib.sha256(path.read_bytes()).hexdigest()

    safe_print(f"file        : {path}")
    safe_print(f"compressed  : {compressed} (gzip magic {'present' if compressed else 'absent'})")
    safe_print(f"size on disk: {path.stat().st_size} bytes")
    safe_print(f"image size  : {len(raw)} bytes")
    safe_print(f"sha256      : {digest}")

    if len(raw) < BLOB_LEN:
        safe_print("\nimage too small — no room for an appended config blob")
        return 1

    offset, product, lua, defines, layout = locate_blob(raw)
    safe_print(f"blob offset : {offset} (0x{offset:X})")
    safe_print(f"product name: {product!r}")
    safe_print(f"lua name    : {lua!r}")

    try:
        options = json.loads(defines)
        safe_print("build options:")
        for key, value in options.items():
            safe_print(f"  {key:24s} = {value}")
    except (json.JSONDecodeError, TypeError):
        safe_print(f"build options (raw): {defines[:120]!r}")

    try:
        layout_data = json.loads(layout)
        safe_print(f"layout keys : {len(layout_data)} fields")
        for key in ("serial_rx", "serial_tx", "radio_miso", "radio_mosi"):
            if key in layout_data:
                safe_print(f"  {key:12s} = {layout_data[key]}")
    except (json.JSONDecodeError, TypeError):
        safe_print("layout      : could not parse as JSON")

    ok = looks_printable(product) and looks_printable(lua) and product != "Unified"
    safe_print("")
    safe_print(f"verdict     : {'OK - target config present' if ok else 'SUSPECT - product empty/Unified'}")
    return 0 if ok else 1


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except ValueError as error:
        safe_print(f"ERROR: {error}")
        raise SystemExit(1)
