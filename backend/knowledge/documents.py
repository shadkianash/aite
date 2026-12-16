"""Text extraction for agent knowledge uploads.

Only text is extracted; uploaded documents are treated as untrusted data. PDF
support uses pypdf and never executes macros or embedded content.
"""

from __future__ import annotations

import io
import re
from pathlib import Path

from pypdf import PdfReader

from backend.core.files import FileValidationError, sanitize_filename
from backend.parsers import detector

DOCUMENT_EXTENSIONS = frozenset({".md", ".txt", ".html", ".htm", ".json", ".csv", ".xml", ".pdf"})
_HTML_TEXT = re.compile(r"(?is)<(script|style|noscript)\b.*?</\1>")
_HTML_TAGS = re.compile(r"(?s)<[^>]+>")
_SPACES = re.compile(r"\s+")


class DocumentExtractionError(ValueError):
    """The uploaded document cannot be converted to indexable text."""


def validate_document_name(name: str) -> str:
    safe = sanitize_filename(name)
    extension = Path(safe).suffix.lower()
    if extension not in DOCUMENT_EXTENSIONS:
        allowed = ", ".join(sorted(DOCUMENT_EXTENSIONS))
        raise FileValidationError(
            f"Extensión no permitida para documentación: {safe}. Formatos: {allowed}.",
            status_code=415,
        )
    return safe


def _decode(data: bytes) -> str:
    encoding = detector.detect_encoding(data[:65536])
    return detector.decode_bytes(data, encoding)


def _html_text(raw: str) -> str:
    text = _HTML_TEXT.sub(" ", raw)
    text = _HTML_TAGS.sub(" ", text)
    return _SPACES.sub(" ", text).strip()


def extract_text(filename: str, data: bytes) -> str:
    suffix = Path(filename).suffix.lower()
    if suffix == ".pdf":
        try:
            reader = PdfReader(io.BytesIO(data))
            if reader.is_encrypted:
                raise DocumentExtractionError(
                    "El PDF está cifrado; subí una versión sin contraseña."
                )
            text = "\n\n".join(page.extract_text() or "" for page in reader.pages)
        except DocumentExtractionError:
            raise
        except Exception as exc:  # noqa: BLE001 - pypdf raises varied errors
            raise DocumentExtractionError("No se pudo extraer texto del PDF.") from exc
    else:
        text = _decode(data)
        if suffix in {".html", ".htm"}:
            text = _html_text(text)
    text = text.replace("\x00", "").strip()
    if not text:
        raise DocumentExtractionError("El documento no contiene texto extraíble.")
    return text
