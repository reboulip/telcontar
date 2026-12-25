"""The readers: the bytes of one file in, its plain text (or its PDF properties) out.

These functions parse files that nobody checked, some of them with C and C++ libraries (``lxml``,
PDFium), so they run in the reader process (``process.py``), never in the daemon. Their libraries are
imported on first use: this module itself is light, and only ``read`` and ``pdf_info`` are called.

The text is Markdown where the fragmenter needs a mark (``fragments.py``): ``#`` headings (Word,
HTML, slide titles), ``<!-- Slide number: N -->``, ``## <sheet>`` and ``| a | b |`` rows, one form feed
after each PDF page. Paragraphs are separated by a blank line, so a long section can be cut.
"""

from __future__ import annotations

import io
import json
import posixpath
import re
import zipfile
from collections.abc import Iterator
from email import policy
from email.parser import BytesParser
from typing import Any, BinaryIO

ENCRYPTED = "encrypted"
CORRUPT = "corrupt"
UNSUPPORTED = "unsupported"
NO_PAGE = "no_page"

IMAGE_SUFFIXES = frozenset({".jpg", ".jpeg", ".png", ".tif", ".tiff"})
"""The images ``page_image`` opens."""
SHOWN_SIDE = 1568
"""Pixels: models that see make a larger image smaller."""
SHOWN_BYTES = 700_000
"""Claude Desktop refuses a tool result over 1 MB, and base 64 adds a third."""
NO_TEXT_SUFFIXES = IMAGE_SUFFIXES | {".mp3", ".m4a", ".mp4", ".wav"}
"""Images, sound and video: known formats that hold no text. An empty text, not a failure."""


class ExtractionFailed(Exception):
    """The text of a file cannot be extracted. ``reason`` is one of the constants of ``text.py``."""

    def __init__(self, reason: str) -> None:
        super().__init__(reason)
        self.reason = reason


def read(stream: BinaryIO, suffix: str) -> str:
    """The text of the file in ``stream``. Raise ``ExtractionFailed`` for a known reason; any other
    exception means that the file does not parse."""
    if suffix in NO_TEXT_SUFFIXES:
        return ""
    reader = _READERS.get(suffix) or _READERS.get(_sniff(stream), _plain)
    stream.seek(0)
    return reader(stream)


def _sniff(stream: BinaryIO) -> str:
    """The format of a file whose suffix says nothing (``.docm``, ``.xlsm``, no suffix at all)."""
    head = stream.read(5)
    if head == b"%PDF-":
        return ".pdf"
    if not head.startswith(b"PK\x03\x04"):
        return ""
    with zipfile.ZipFile(stream) as archive:
        names = set(archive.namelist())
    for name, suffix in (
        ("word/document.xml", ".docx"),
        ("ppt/presentation.xml", ".pptx"),
        ("xl/workbook.xml", ".xlsx"),
    ):
        if name in names:
            return suffix
    raise ExtractionFailed(UNSUPPORTED)


def _plain(stream: BinaryIO) -> str:
    """Any other text file (JSON, XML, a log, source code): UTF-8, UTF-16 with a mark, or Windows."""
    data = stream.read()
    if data.startswith((b"\xff\xfe", b"\xfe\xff")):
        return data.decode("utf-16")
    if re.search(rb"[\x00-\x08\x0e-\x1a\x1c-\x1f]", data):
        raise ExtractionFailed(UNSUPPORTED)
    try:
        return data.decode("utf-8-sig")
    except UnicodeDecodeError:
        return data.decode("cp1252", errors="replace")


# -- Office Open XML -------------------------------------------------------------------------------

_W = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"
_A = "{http://schemas.openxmlformats.org/drawingml/2006/main}"
_P = "{http://schemas.openxmlformats.org/presentationml/2006/main}"
_C = "{http://schemas.openxmlformats.org/drawingml/2006/chart}"
_R = "{http://schemas.openxmlformats.org/officeDocument/2006/relationships}"
_MC = "{http://schemas.openxmlformats.org/markup-compatibility/2006}"


def _xml(data: bytes) -> Any:
    from lxml import etree

    return etree.fromstring(data, etree.XMLParser(resolve_entities=False, no_network=True))


def _part(archive: zipfile.ZipFile, name: str, *dropped: str) -> Any:
    """One XML part, without the ``dropped`` elements and the copies kept for old Office versions."""
    from lxml import etree

    root = _xml(archive.read(name))
    etree.strip_elements(root, f"{_MC}Fallback", *dropped, with_tail=False)
    return root


def _relations(archive: zipfile.ZipFile, part: str) -> dict[str, tuple[str, str]]:
    """``{relation id: (kind, part name)}`` of one part."""
    folder, name = posixpath.split(part)
    rels = f"{folder}/_rels/{name}.rels"
    if rels not in archive.namelist():
        return {}
    return {
        r.get("Id"): (
            r.get("Type", "").rpartition("/")[2],
            posixpath.normpath(posixpath.join("/", folder, r.get("Target", ""))).lstrip("/"),
        )
        for r in _xml(archive.read(rels))
        if r.get("TargetMode") != "External"
    }


def _table(rows: list[list[str]]) -> str:
    """Markdown rows, with a rule under the first one."""
    lines = ["| " + " | ".join(" ".join(cell.split()) for cell in row) + " |" for row in rows]
    if rows:
        lines.insert(1, "|" + " --- |" * max(1, len(rows[0])))
    return "\n".join(lines)


def _docx(stream: BinaryIO) -> str:
    with zipfile.ZipFile(stream) as archive:
        names = archive.namelist()
        levels: dict[str, int] = {}
        if "word/styles.xml" in names:
            for style in _xml(archive.read("word/styles.xml")).iter(f"{_W}style"):
                name = style.find(f"{_W}name")
                found = re.fullmatch(
                    r"heading ([1-6])", "" if name is None else name.get(f"{_W}val", "").lower()
                )
                if found:
                    levels[style.get(f"{_W}styleId", "")] = int(found[1])
        blocks: list[str] = []
        for part in ("word/document.xml", "word/footnotes.xml", "word/endnotes.xml"):
            if part in names or part == "word/document.xml":
                root = _part(archive, part, f"{_W}del", f"{_W}moveFrom")
                blocks += _word_blocks(root, levels)
    return "\n\n".join(blocks)


def _word_blocks(parent: Any, levels: dict[str, int]) -> Iterator[str]:
    """The paragraphs and tables below ``parent``, through content controls and tracked changes."""
    for element in parent.iterchildren(f"{_W}*"):
        if element.tag == f"{_W}p":
            text = _word_text(element)
            style = element.find(f"{_W}pPr/{_W}pStyle")
            level = levels.get(style.get(f"{_W}val"), 0) if style is not None else 0
            if text:
                bullet = "* " if element.find(f"{_W}pPr/{_W}numPr") is not None else ""
                yield "#" * level + " " + " ".join(text.split()) if level else bullet + text
        elif element.tag == f"{_W}tbl":
            wrapped = f"{_W}sdt/{_W}sdtContent/"
            yield _table(
                [
                    [
                        " ".join(_word_text(p) for p in cell.iter(f"{_W}p"))
                        for cell in (*row.findall(f"{_W}tc"), *row.findall(f"{wrapped}{_W}tc"))
                    ]
                    for row in (*element.findall(f"{_W}tr"), *element.findall(f"{wrapped}{_W}tr"))
                ]
            )
        else:
            yield from _word_blocks(element, levels)


def _word_text(paragraph: Any) -> str:
    """The text of a paragraph; a text box anchored in it follows on lines of its own."""
    marks = {"tab": "\t", "br": "\n", "cr": "\n", "p": "\n", "noBreakHyphen": "-"}
    parts = []
    for element in paragraph.iterdescendants(f"{_W}t", *(f"{_W}{name}" for name in marks)):
        name = element.tag.rpartition("}")[2]
        # ``w:tab`` is also the definition of a tab stop, inside ``w:tabs``
        if name == "t":
            parts.append(element.text or "")
        elif element.getparent().tag != f"{_W}tabs":
            parts.append(marks[name])
    return "".join(parts).strip()


def _pptx(stream: BinaryIO) -> str:
    slides = []
    with zipfile.ZipFile(stream) as archive:
        deck = "ppt/presentation.xml"
        parts = _relations(archive, deck)
        for number, slide in enumerate(_xml(archive.read(deck)).iter(f"{_P}sldId"), start=1):
            part = parts[slide.get(f"{_R}id")][1]
            relations = _relations(archive, part)
            shapes = list(_shapes(archive, _part(archive, part), relations))
            # the title first: it may be anywhere in the drawing order
            blocks = [t for is_title, t in shapes if is_title]
            blocks += [t for is_title, t in shapes if not is_title]
            for kind, target in relations.values():
                if kind == "notesSlide":
                    notes = [
                        _drawn_text(shape)
                        for shape in _xml(archive.read(target)).iter(f"{_P}sp")
                        if _placeholder(shape) == "body"
                    ]
                    blocks += ["### Notes:\n" + "\n".join(notes)] if any(notes) else []
            slides.append("\n\n".join([f"<!-- Slide number: {number} -->", *blocks]))
    return "\n\n".join(slides)


def _placeholder(shape: Any) -> str | None:
    found = shape.find(f"{_P}nvSpPr/{_P}nvPr/{_P}ph")
    return None if found is None else found.get("type", "body")


def _drawn_text(element: Any) -> str:
    """The text of a shape or a table cell, one line per paragraph."""
    lines = []
    for paragraph in element.iter(f"{_A}p"):
        runs = paragraph.iter(f"{_A}t", f"{_A}br")
        lines.append("".join((r.text or "") if r.tag == f"{_A}t" else "\n" for r in runs))
    return "\n".join(lines).strip()


def _shapes(
    archive: zipfile.ZipFile, slide: Any, relations: dict[str, tuple[str, str]]
) -> Iterator[tuple[bool, str]]:
    """``(is the title, text)`` of each shape of a slide that has text, groups included."""
    for shape in slide.iter(f"{_P}sp", f"{_P}graphicFrame", f"{_P}pic"):
        text, title = "", False
        if shape.tag == f"{_P}sp":
            kind = _placeholder(shape)
            title = kind in ("title", "ctrTitle")
            text = "" if kind == "sldNum" else _drawn_text(shape)
            text = f"# {' '.join(text.split())}" if title and text else text
        elif shape.tag == f"{_P}pic":
            alt = shape.find(f"{_P}nvPicPr/{_P}cNvPr").get("descr", "")
            text = f"![{' '.join(alt.split())}]" if alt.strip() else ""
        else:
            rows = shape.iter(f"{_A}tr")
            text = _table([[_drawn_text(c) for c in row.findall(f"{_A}tc")] for row in rows])
            for chart in shape.iter(f"{_C}chart"):
                target = relations.get(chart.get(f"{_R}id", ""), ("", ""))[1]
                if target in archive.namelist():
                    text = _chart(_xml(archive.read(target)))
        if text:
            yield title, text


def _chart(root: Any) -> str:
    """The title of a chart and its figures: one row per series, the categories as header."""

    def values(parent: Any, name: str) -> list[str]:
        return [
            v.text or "" for found in parent.findall(f"{_C}{name}") for v in found.iter(f"{_C}v")
        ]

    title = "".join(t.text or "" for t in root.iterfind(f"{_C}chart/{_C}title//{_A}t"))
    series = list(root.iter(f"{_C}ser"))
    rows = [["", *values(series[0], "cat")]] if series else []
    rows += [[" ".join(values(s, "tx")), *values(s, "val")] for s in series]
    return "\n\n".join(filter(None, [f"### Chart: {title}" if title else "", _table(rows)]))


# -- spreadsheets ----------------------------------------------------------------------------------


def _sheet(name: str, rows: Iterator[list[str]]) -> str:
    """``## <name>`` and its rows, without the empty cells and rows at the end. An empty row between
    two others stays, so the row numbers of the fragments are those of the sheet."""
    kept: list[list[str]] = []
    empty = 0
    for row in rows:
        while row and not row[-1].strip():
            row.pop()
        if not row:
            empty += 1
            continue
        kept += [[""]] * empty if kept else []
        kept.append(row)
        empty = 0
    return f"## {name}\n{_table(kept)}".strip()


def _xlsx(stream: BinaryIO) -> str:
    import openpyxl

    book = openpyxl.load_workbook(stream, read_only=True, data_only=True)
    sheets = []
    for sheet in book.worksheets:
        sheet.reset_dimensions()  # some writers state a wrong size, and cells would be lost
        rows = (
            ["" if v is None else str(v).removesuffix(" 00:00:00") for v in row]
            for row in sheet.iter_rows(values_only=True)
        )
        sheets.append(_sheet(sheet.title, rows))
    return "\n\n".join(sheets)


def _xls(stream: BinaryIO) -> str:
    import xlrd

    book = xlrd.open_workbook(file_contents=stream.read(), on_demand=True)

    def shown(cell: Any) -> str:
        if cell.ctype == xlrd.XL_CELL_DATE:
            moment = xlrd.xldate_as_datetime(cell.value, book.datemode)
            return str(moment).removesuffix(" 00:00:00")
        if cell.ctype == xlrd.XL_CELL_NUMBER and cell.value.is_integer():
            return str(int(cell.value))
        return "" if cell.ctype == xlrd.XL_CELL_ERROR else str(cell.value)

    return "\n\n".join(
        _sheet(sheet.name, ([shown(cell) for cell in row] for row in sheet.get_rows()))
        for sheet in book.sheets()
    )


# -- PDF -------------------------------------------------------------------------------------------


def _open_pdf(stream: BinaryIO) -> Any:
    import pypdfium2
    from pypdfium2.raw import FPDF_ERR_PASSWORD, FPDF_ERR_SECURITY

    try:
        return pypdfium2.PdfDocument(stream.read())
    except pypdfium2.PdfiumError as exc:
        locked = exc.err_code in (FPDF_ERR_PASSWORD, FPDF_ERR_SECURITY)
        raise ExtractionFailed(ENCRYPTED if locked else CORRUPT) from exc


def _pdf(stream: BinaryIO) -> str:
    """One form feed after each page, empty pages included, so the page numbers of the fragments
    stay absolute. A PDF with no text on any page gives ``""``."""
    with _open_pdf(stream) as document:
        pages = [page.get_textpage().get_text_range() for page in document]
    # PDFium writes U+FFFE for a hyphen at the end of a line
    text = "".join(page.replace("\ufffe", "-") + "\f" for page in pages).replace("\r\n", "\n")
    return text if text.strip() else ""


def page_image(stream: BinaryIO, suffix: str, number: int, side: int) -> tuple[Any, int]:
    """Page ``number`` (from 1) of a PDF or an image file as an RGB image, its long side at most
    ``side`` pixels, and the number of pages of the file."""
    from PIL import Image, ImageOps

    if suffix not in IMAGE_SUFFIXES:
        with _open_pdf(stream) as document:
            pages = len(document)
            if number > pages:
                raise ExtractionFailed(NO_PAGE)
            page = document[number - 1]
            shown = page.render(scale=side / max(page.get_size())).to_pil()
            return shown.convert("RGB"), pages
    with Image.open(stream, formats=("JPEG", "PNG", "TIFF")) as file:
        pages = getattr(file, "n_frames", 1)
        if number > pages:
            raise ExtractionFailed(NO_PAGE)
        file.seek(number - 1)
        image: Image.Image = ImageOps.exif_transpose(file)
        if image.has_transparency_data:  # a transparent page is white paper, not black
            image = image.convert("RGBA")
            image = Image.alpha_composite(Image.new("RGBA", image.size, "white"), image)
        if image.mode.startswith("I;16"):  # Pillow would cut the values over 255: a white page
            image = image.point(lambda value: value * (1 / 256)).convert("L")
        image = image.convert("RGB")  # before: a black and white page is not smoothed otherwise
        image.thumbnail((side, side))
        return image, pages


def page_jpeg(stream: BinaryIO, suffix: str, number: int) -> tuple[bytes, int, int, int]:
    """A page as a JPEG a model can receive, its width, its height and the number of pages."""
    image, pages = page_image(stream, suffix, number, SHOWN_SIDE)
    for quality in (85, 60, 35):
        out = io.BytesIO()
        image.save(out, "JPEG", quality=quality)
        if out.tell() <= SHOWN_BYTES:
            break
    return out.getvalue(), image.width, image.height, pages


def pdf_info(stream: BinaryIO) -> dict[str, str]:
    """The Info dictionary of a PDF, as written (``Title``, ``Author``, ``CreationDate``...)."""
    with _open_pdf(stream) as document:
        return dict(document.get_metadata_dict())


# -- HTML, e-books, notebooks, archives ------------------------------------------------------------

_HTML_MARKS = {
    **{f"h{n}": (f"\n\n{'#' * n} ", "\n\n") for n in range(1, 7)},
    **dict.fromkeys(("p", "div", "section", "article", "table", "ul", "ol", "pre"), ("\n\n",) * 2),
    **dict.fromkeys(("td", "th"), ("| ", " ")),
    "li": ("\n* ", "\n"),
    "tr": ("\n", "|"),
    "br": ("", "\n"),
}


def _html(stream: BinaryIO) -> str:
    from lxml import etree, html

    data = stream.read()
    if not data.strip():
        return ""
    try:  # without a declared charset, libxml2 would read UTF-8 as Latin-1
        data.decode("utf-8")
        parser = html.HTMLParser(encoding="utf-8")
    except UnicodeDecodeError:
        parser = html.HTMLParser()
    root = html.document_fromstring(data, parser=parser)
    etree.strip_elements(root, "script", "style", "head", etree.Comment, with_tail=False)
    for element in root.iter(etree.Element):
        if not any(parent.tag == "pre" for parent in (element, *element.iterancestors())):
            element.text = re.sub(r"\s+", " ", element.text or "")
        element.tail = re.sub(r"\s+", " ", element.tail or "")
        before, after = _HTML_MARKS.get(element.tag, ("", ""))
        element.text, element.tail = before + (element.text or ""), after + element.tail
    lines = (line.strip() for line in str(root.text_content()).split("\n"))
    return re.sub(r"\n{3,}", "\n\n", "\n".join(lines)).strip()


def _epub(stream: BinaryIO) -> str:
    with zipfile.ZipFile(stream) as archive:
        container = _xml(archive.read("META-INF/container.xml"))
        package = container.find(".//{*}rootfile").get("full-path")
        root = _xml(archive.read(package))
        files = {item.get("id"): item.get("href") for item in root.iter("{*}item")}
        chapters = [files.get(item.get("idref")) for item in root.iter("{*}itemref")]
        paths = [posixpath.join(posixpath.dirname(package), c) for c in chapters if c]
        names = set(archive.namelist())
        texts = [_html(io.BytesIO(archive.read(path))) for path in paths if path in names]
    return "\n\n".join(filter(None, texts))


def _notebook(stream: BinaryIO) -> str:
    cells = json.loads(stream.read()).get("cells", [])
    sources = [("".join(cell.get("source", [])), cell.get("cell_type")) for cell in cells]
    return "\n\n".join(s if kind == "markdown" else f"```\n{s}\n```" for s, kind in sources)


def _zip(stream: BinaryIO) -> str:
    """The text of each file of an archive that has one. An archive in the archive is not opened."""
    texts = []
    with zipfile.ZipFile(stream) as archive:
        for info in archive.infolist():
            suffix = posixpath.splitext(info.filename)[1].lower()
            if info.is_dir() or suffix == ".zip":
                continue
            try:
                text = read(io.BytesIO(archive.read(info)), suffix)
            except ImportError:
                raise
            except Exception:  # one unreadable file does not hide the others
                continue
            if text.strip():
                texts.append(f"## File: {info.filename}\n\n{text}")
    return "\n\n".join(texts)


# -- e-mail ----------------------------------------------------------------------------------------


def _eml(stream: BinaryIO) -> str:
    message = BytesParser(policy=policy.default).parse(stream)
    lines = [
        f"{key}: {message[key]}"
        for key in ("From", "To", "Cc", "Bcc", "Date", "Subject")
        if message[key]
    ]
    body = message.get_body(preferencelist=("plain",))
    return "\n".join(lines) + "\n\n" + (body.get_content() if body is not None else "")


def _msg(stream: BinaryIO) -> str:
    import extract_msg

    msg: Any = extract_msg.openMsg(stream)
    try:
        lines = [f"From: {msg.sender or ''}", f"To: {msg.to or ''}"]
        lines += [
            f"{label}: {value}" for label, value in (("Cc", msg.cc), ("Bcc", msg.bcc)) if value
        ]
        lines += [f"Date: {msg.date or ''}", f"Subject: {msg.subject or ''}"]
        return "\n".join(lines) + "\n\n" + (msg.body or "")
    finally:
        msg.close()


_READERS = {
    ".docx": _docx,
    ".pptx": _pptx,
    ".xlsx": _xlsx,
    ".xls": _xls,
    ".pdf": _pdf,
    ".html": _html,
    ".htm": _html,
    ".epub": _epub,
    ".ipynb": _notebook,
    ".zip": _zip,
    ".eml": _eml,
    ".msg": _msg,
}
