"""``.csv`` as a French spreadsheet exports it: ``;`` separated, UTF-8 with a byte-order mark.

A CSV has one unnamed sheet. Its locator is the fixed ``sheet=csv`` so that no fragment id ever
depends on the file name.
"""

from __future__ import annotations

import csv
import io

from benchmarks.corpusgen.model import DocSpec
from benchmarks.corpusgen.writers.common import table_locators


def locate(spec: DocSpec) -> list[str]:
    return table_locators(["csv"] * len(spec.units), spec.units)


def write(spec: DocSpec) -> bytes:
    buffer = io.StringIO()
    writer = csv.writer(buffer, delimiter=";", lineterminator="\r\n")
    for unit in spec.units:
        writer.writerows(unit.table)
    return buffer.getvalue().encode("utf-8-sig")
