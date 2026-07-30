"""Build version 2 Honest Notes packages from PDF files."""

import hashlib
import io
import json
import zipfile


FORMAT_NAME = "honest-notes"
FORMAT_VERSION = 2
DOCUMENT_PATH = "document.pdf"
MANIFEST_PATH = "manifest.json"
PDF_HEADER_SCAN_BYTES = 1024


class InvalidPdfError(ValueError):
    """Raised when source bytes do not contain a PDF header."""


def validate_pdf(pdf_bytes: bytes) -> None:
    """Reject Drive error pages and other non-PDF downloads."""
    if not isinstance(pdf_bytes, bytes):
        raise InvalidPdfError("PDF content must be bytes")
    if b"%PDF-" not in pdf_bytes[:PDF_HEADER_SCAN_BYTES]:
        raise InvalidPdfError("Downloaded file does not contain a PDF header")


def make_honest_file(pdf_bytes: bytes, owner_name: str, title: str) -> bytes:
    """Return a .honest ZIP container containing a manifest and PDF."""
    validate_pdf(pdf_bytes)

    manifest = {
        "format": FORMAT_NAME,
        "version": FORMAT_VERSION,
        "owner": owner_name,
        "title": title,
        "contentType": "application/pdf",
        "document": DOCUMENT_PATH,
        "sha256": hashlib.sha256(pdf_bytes).hexdigest(),
    }
    manifest_bytes = json.dumps(
        manifest,
        ensure_ascii=False,
        indent=2,
    ).encode("utf-8")

    output = io.BytesIO()
    with zipfile.ZipFile(output, mode="w", compression=zipfile.ZIP_STORED) as archive:
        archive.writestr(MANIFEST_PATH, manifest_bytes)
        archive.writestr(DOCUMENT_PATH, pdf_bytes)
    return output.getvalue()
