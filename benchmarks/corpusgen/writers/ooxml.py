"""Make an OOXML package deterministic and give it exactly the properties of the spec.

The libraries stamp the current time into ``docProps`` and into every zip entry. This module
rewrites ``core.xml``, ``app.xml`` and ``custom.xml`` and repacks the zip with sorted entries
and a fixed timestamp.
"""

from __future__ import annotations

import io
import re
import zipfile
from xml.sax.saxutils import escape, quoteattr

from benchmarks.corpusgen.model import Metadata

_EPOCH = (1980, 1, 1, 0, 0, 0)
_HEADER = '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\n'
_REL = "http://schemas.openxmlformats.org/officeDocument/2006/relationships/"
_CUSTOM_TYPE = "application/vnd.openxmlformats-officedocument.custom-properties+xml"
_CUSTOM_FMTID = "{D5CDD505-2E9C-101B-9397-08002B2CF9AE}"


def _element(tag: str, value: str | None, attrs: str = "") -> str:
    return "" if value is None else f"<{tag}{attrs}>{escape(value)}</{tag}>"


def _core(meta: Metadata) -> str:
    w3c = ' xsi:type="dcterms:W3CDTF"'
    return (
        _HEADER + "<cp:coreProperties "
        'xmlns:cp="http://schemas.openxmlformats.org/package/2006/metadata/core-properties" '
        'xmlns:dc="http://purl.org/dc/elements/1.1/" xmlns:dcterms="http://purl.org/dc/terms/" '
        'xmlns:xsi="http://www.w3.org/2001/XMLSchema-instance">'
        + _element("dc:title", meta.title)
        + _element("dc:creator", meta.author)
        + _element("cp:lastModifiedBy", meta.last_modified_by)
        + _element("dcterms:created", meta.created, w3c)
        + _element("dcterms:modified", meta.modified, w3c)
        + "</cp:coreProperties>"
    )


def _app(meta: Metadata) -> str:
    return (
        _HEADER + "<Properties "
        'xmlns="http://schemas.openxmlformats.org/officeDocument/2006/extended-properties">'
        + _element("Application", meta.application)
        + _element("Company", meta.company)
        + "</Properties>"
    )


def _custom(values: dict[str, str]) -> str:
    properties = "".join(
        f'<property fmtid="{_CUSTOM_FMTID}" pid="{pid}" name={quoteattr(name)}>'
        f"<vt:lpwstr>{escape(value)}</vt:lpwstr></property>"
        for pid, (name, value) in enumerate(sorted(values.items()), start=2)
    )
    return (
        _HEADER + "<Properties "
        'xmlns="http://schemas.openxmlformats.org/officeDocument/2006/custom-properties" '
        'xmlns:vt="http://schemas.openxmlformats.org/officeDocument/2006/docPropsVTypes">'
        + properties
        + "</Properties>"
    )


def finalize(data: bytes, meta: Metadata) -> bytes:
    """Rewrite the document properties and repack ``data`` reproducibly."""
    with zipfile.ZipFile(io.BytesIO(data)) as source:
        parts = {info.filename: source.read(info) for info in source.infolist()}
    parts["docProps/core.xml"] = _core(meta).encode()
    parts["docProps/app.xml"] = _app(meta).encode()
    if meta.custom:
        parts["docProps/custom.xml"] = _custom(meta.custom).encode()
        types = parts["[Content_Types].xml"].decode()
        override = f'<Override PartName="/docProps/custom.xml" ContentType="{_CUSTOM_TYPE}"/>'
        parts["[Content_Types].xml"] = types.replace("</Types>", override + "</Types>").encode()
        rels = parts["_rels/.rels"].decode()
        number = 1 + max(int(n) for n in re.findall(r'Id="rId(\d+)"', rels))
        relation = (
            f'<Relationship Id="rId{number}" Type="{_REL}custom-properties" '
            'Target="docProps/custom.xml"/>'
        )
        parts["_rels/.rels"] = rels.replace(
            "</Relationships>", relation + "</Relationships>"
        ).encode()

    out = io.BytesIO()
    with zipfile.ZipFile(out, "w") as target:
        for name in sorted(parts, key=lambda n: (n != "[Content_Types].xml", n)):
            info = zipfile.ZipInfo(name, date_time=_EPOCH)
            info.compress_type = zipfile.ZIP_DEFLATED
            info.create_system = 0
            info.external_attr = 0
            target.writestr(info, parts[name], compresslevel=6)
    return out.getvalue()
