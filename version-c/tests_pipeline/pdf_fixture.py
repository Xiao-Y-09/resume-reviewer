"""Build a minimal, genuinely valid text PDF — no extra dependency.

Used to exercise the real pypdf extraction path (and to drive a browser
walkthrough) without needing a real resume on disk. The content is whatever
the caller passes in; nothing here fabricates resume data on its own.
"""

from __future__ import annotations

from pathlib import Path

_FONT_SIZE = 11
_LEADING = 15
_TOP = 760
_LEFT = 50


def _escape(text: str) -> str:
    return text.replace("\\", r"\\").replace("(", r"\(").replace(")", r"\)")


def build_text_pdf(lines: list[str]) -> bytes:
    """A one-page PDF whose extracted text is `lines`, one per row."""
    drawn = "\n".join(f"({_escape(line)}) Tj T*" for line in lines)
    content = (
        f"BT /F1 {_FONT_SIZE} Tf {_LEFT} {_TOP} Td {_LEADING} TL\n{drawn}\nET"
    ).encode("latin-1", errors="replace")

    objects = [
        b"<< /Type /Catalog /Pages 2 0 R >>",
        b"<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
        b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] "
        b"/Resources << /Font << /F1 4 0 R >> >> /Contents 5 0 R >>",
        b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>",
        b"<< /Length " + str(len(content)).encode() + b" >>\nstream\n" + content + b"\nendstream",
    ]

    out = bytearray(b"%PDF-1.4\n")
    offsets: list[int] = []
    for number, body in enumerate(objects, start=1):
        offsets.append(len(out))
        out += f"{number} 0 obj\n".encode() + body + b"\nendobj\n"

    xref_at = len(out)
    count = len(objects) + 1
    out += f"xref\n0 {count}\n".encode()
    out += b"0000000000 65535 f \n"
    for offset in offsets:
        out += f"{offset:010d} 00000 n \n".encode()

    out += f"trailer\n<< /Size {count} /Root 1 0 R >>\nstartxref\n{xref_at}\n%%EOF\n".encode()
    return bytes(out)


def write_text_pdf(path: str | Path, lines: list[str]) -> Path:
    target = Path(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_bytes(build_text_pdf(lines))
    return target


__all__ = ["build_text_pdf", "write_text_pdf"]
