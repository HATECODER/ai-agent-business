"""Upload checks for inventory CSV previews, chosen by BIZPILOT_IMPORT_MODE.

- ``off``: no previews (the default).
- ``validated``: strict content checks only (ADR 0012). The file is parsed as UTF-8
  text and never stored, executed or opened in a spreadsheet by BizPilot, so the risks
  are disguised binaries, oversized input and formula cells, which these checks and
  ``validate_inventory_csv`` reject.
- ``clamav``: the same checks, then the private ClamAV scan (ADR 0011).

The old ``BIZPILOT_IMPORT_PREVIEW_ENABLED=true`` still means ``clamav``.
"""

from __future__ import annotations

import os
import re
from collections.abc import Callable

from backend.app.inventory_import import ImportRejected, MalwareScanner

IMPORT_MODES = ("off", "validated", "clamav")
MAX_LINE_BYTES = 4096

# Leading bytes of formats that must never arrive as a "CSV".
_BINARY_SIGNATURES: tuple[tuple[bytes, str], ...] = (
    (b"PK\x03\x04", "a ZIP or Office file (xlsx, docx)"),
    (b"PK\x05\x06", "a ZIP file"),
    (b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1", "an old Office file (xls, doc)"),
    (b"%PDF", "a PDF"),
    (b"MZ", "a Windows program"),
    (b"\x7fELF", "a program"),
    (b"\x1f\x8b", "a compressed file"),
    (b"Rar!", "a compressed file"),
    (b"7z\xbc\xaf\x27\x1c", "a compressed file"),
    (b"{\\rtf", "a rich-text document"),
)
_MARKUP_STARTS = (b"<", b"{", b"[")
# Control characters other than tab, line feed and carriage return.
_CONTROL_BYTES = re.compile(rb"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]")


def check_csv_content(content: bytes) -> None:
    """Reject anything that is not plain text shaped like a CSV, before parsing."""
    head = content[:16]
    for signature, kind in _BINARY_SIGNATURES:
        if head.startswith(signature):
            raise ImportRejected("not_csv", f"This file looks like {kind}, not a CSV. Save it as CSV (UTF-8).")
    if b"\x00" in content:
        raise ImportRejected("invalid_encoding", "The CSV must be plain UTF-8 text.")
    start = content.removeprefix(b"\xef\xbb\xbf").lstrip()
    if start.startswith(_MARKUP_STARTS):
        raise ImportRejected("not_csv", "This file looks like HTML, XML or JSON, not a CSV.")
    if _CONTROL_BYTES.search(content):
        raise ImportRejected("invalid_encoding", "The CSV contains control characters.")
    if any(len(line) > MAX_LINE_BYTES for line in content.splitlines()):
        raise ImportRejected("line_too_long", f"Each CSV line must be under {MAX_LINE_BYTES} bytes.")


def import_mode_from_environment() -> str:
    mode = os.getenv("BIZPILOT_IMPORT_MODE", "").strip().lower()
    if not mode:
        legacy = os.getenv("BIZPILOT_IMPORT_PREVIEW_ENABLED", "false").strip().lower()
        if legacy not in {"true", "false"}:
            raise ValueError("Import preview enablement must be true or false.")
        return "clamav" if legacy == "true" else "off"
    if mode not in IMPORT_MODES:
        raise ValueError("BIZPILOT_IMPORT_MODE must be off, validated or clamav.")
    return mode


def _with_policy(scanner: MalwareScanner | None) -> MalwareScanner:
    def check(content: bytes) -> None:
        check_csv_content(content)
        if scanner is not None:
            scanner(content)
    return check


def import_checker_from_environment(
    clamd_factory: Callable[[], MalwareScanner] | None = None,
) -> MalwareScanner | None:
    """The upload check for the configured mode, or None when previews are off."""
    mode = import_mode_from_environment()
    if mode == "off":
        return None
    if mode == "validated":
        return _with_policy(None)
    if clamd_factory is None:
        from backend.app.malware_scanner import clamd_scanner_from_settings
        clamd_factory = clamd_scanner_from_settings
    return _with_policy(clamd_factory())
