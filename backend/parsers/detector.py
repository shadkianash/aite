"""Format, encoding and technology detection.

Detection is conservative: when there is no positive evidence the format
falls back to ``log`` and the technology to ``generic``.
"""

from __future__ import annotations

import codecs
import csv
import io
import json
from pathlib import Path

ZIP_MAGIC = b"PK\x03\x04"

_BOMS = (
    (codecs.BOM_UTF8, "utf-8-sig"),
    (codecs.BOM_UTF32_LE, "utf-32"),
    (codecs.BOM_UTF32_BE, "utf-32"),
    (codecs.BOM_UTF16_LE, "utf-16"),
    (codecs.BOM_UTF16_BE, "utf-16"),
)


def detect_encoding(sample: bytes) -> str:
    """Return the most likely encoding of ``sample``."""
    for bom, encoding in _BOMS:
        if sample.startswith(bom):
            return encoding
    try:
        sample.decode("utf-8")
    except UnicodeDecodeError:
        pass
    else:
        return "utf-8"
    try:
        sample.decode("cp1252")
    except UnicodeDecodeError:
        return "latin-1"
    return "cp1252"


def decode_bytes(data: bytes, encoding: str) -> str:
    try:
        return data.decode(encoding)
    except (LookupError, UnicodeDecodeError):
        return data.decode("utf-8", errors="replace")


def detect_format(filename: str, sample: bytes) -> str:
    """Detect the container format of a file from its name and first bytes."""
    extension = Path(filename).suffix.lower()
    if sample.startswith(ZIP_MAGIC):
        return "zip"
    if extension == ".zip":
        return "zip"

    text = decode_bytes(sample, detect_encoding(sample))
    stripped = text.lstrip("\ufeff \t\r\n")

    if stripped.startswith(("{", "[")):
        try:
            json.loads(stripped)
        except json.JSONDecodeError:
            pass
        else:
            return "json"

    if stripped.startswith("<?xml") or stripped.startswith("<"):
        if stripped.startswith("<") and len(stripped) > 3:
            return "xml"

    if extension in {".log", ".txt"}:
        return "log"

    lines = [line for line in text.splitlines() if line.strip()][:5]
    if len(lines) >= 2 and all(_is_json_object(line) for line in lines):
        return "jsonl"
    if _looks_like_csv(lines):
        return "csv"
    return "log"


def _is_json_object(line: str) -> bool:
    try:
        value = json.loads(line)
    except json.JSONDecodeError:
        return False
    return isinstance(value, dict)


def _looks_like_csv(lines: list[str]) -> bool:
    if len(lines) < 2:
        return False
    sample = "\n".join(lines)
    try:
        dialect = csv.Sniffer().sniff(sample, delimiters=",;\t|")
    except csv.Error:
        return False
    rows = list(csv.reader(io.StringIO(sample), dialect))
    widths = {len(row) for row in rows if row}
    return len(widths) == 1 and widths.pop() > 1
