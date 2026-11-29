"""Build the frozen password-protected files once.

``uv run python -m benchmarks.corpusgen.make_protected``

Encryption draws random salts, so the output is not reproducible; the files are committed under
``assets/protected/`` and the generator copies them as they are. Run this again only to replace
them (``--force``). The password is not secret.
"""

from __future__ import annotations

import io
import sys

from msoffcrypto.format.ooxml import OOXMLFile
from reportlab.lib.pdfencrypt import StandardEncryption
from reportlab.pdfgen.canvas import Canvas

from benchmarks.corpusgen.model import DocSpec, Unit
from benchmarks.corpusgen.phenomena import ASSETS
from benchmarks.corpusgen.writers import WRITERS

PASSWORD = "corpus-password"
FILES = ("a1.docx", "a2.pdf", "a3.xlsx", "a4.pptx", "a5.docx", "a6.pdf")


def _plain(extension: str, number: int) -> bytes:
    unit = Unit(heading=f"Protected sample {number}", paragraphs=["Locked content. " * 12])
    if extension == "xlsx":
        unit = Unit(sheet="Data", table=[["a", "b"], ["1", str(number)]])
    spec = DocSpec("p", "p", extension, "p", "p", "other", "en", "p", None, "p", [], "useful",
                   "2026-01-01T00:00:00Z", units=[unit])  # fmt: skip
    return WRITERS[extension].write(spec)


def encrypted(extension: str, number: int) -> bytes:
    out = io.BytesIO()
    if extension == "pdf":
        canvas = Canvas(out, encrypt=StandardEncryption(PASSWORD, strength=128))
        canvas.drawString(72, 720, f"Protected sample {number}")
        canvas.save()
    else:
        OOXMLFile(io.BytesIO(_plain(extension, number))).encrypt(PASSWORD, out)
    return out.getvalue()


def main(argv: list[str] | None = None) -> int:
    force = "--force" in (sys.argv[1:] if argv is None else argv)
    ASSETS.mkdir(parents=True, exist_ok=True)
    for number, name in enumerate(FILES, start=1):
        target = ASSETS / name
        if target.exists() and not force:
            continue
        data = encrypted(name.rsplit(".", 1)[1], number)
        target.write_bytes(data)
        print(f"{target}: {len(data)} bytes")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
