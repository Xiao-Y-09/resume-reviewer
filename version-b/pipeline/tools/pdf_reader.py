"""Text extraction from a resume PDF.

Deliberately dumb: it extracts and splits into lines, nothing else. All
structure comes later, and the extracted text is the fidelity ground truth
that parse_resume's bullets are checked against.
"""

from __future__ import annotations

from pathlib import Path

from pypdf import PdfReader

SCANNED_PDF_MESSAGE = "PDF appears to be scanned or empty"


def read_lines(path: str | Path) -> list[str]:
    """Return the PDF's text as non-empty, stripped lines.

    Raises ValueError when no text can be extracted (scanned image PDF)."""
    pdf_path = Path(path)
    if not pdf_path.is_file():
        raise FileNotFoundError(f"resume PDF not found: {pdf_path}")

    reader = PdfReader(str(pdf_path))
    pages: list[str] = []
    for page in reader.pages:
        try:
            pages.append(page.extract_text() or "")
        except Exception:  # noqa: BLE001 - one bad page must not lose the rest
            pages.append("")

    lines = [line.strip() for line in "\n".join(pages).splitlines()]
    lines = [line for line in lines if line]

    if not lines:
        raise ValueError(SCANNED_PDF_MESSAGE)
    return lines


def read_text(path: str | Path) -> str:
    """Full extracted text, one line per row."""
    return "\n".join(read_lines(path))


__all__ = ["SCANNED_PDF_MESSAGE", "read_lines", "read_text"]
