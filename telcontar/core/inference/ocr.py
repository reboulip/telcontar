"""The text of a page image: PP-OCRv5 on ``onnxruntime``, with ``numpy`` and Pillow only (ADR-45).

A detector finds the lines of text, a recogniser reads each one. The image preparation and the
thresholds are those of the published models; the box code is ours, because the usual libraries
need OpenCV, shapely and pyclipper, and pyclipper has no Windows ARM64 build.

It runs in the reader process (``extraction/process.py``): the pixels are hostile input too.

shortcut: a page on its side, several columns side by side, handwriting: read badly or in the wrong
order. Add an orientation model and a layout step if users meet such scans.
"""

from __future__ import annotations

import functools
import math
from typing import Any, NamedTuple

import numpy as np
from PIL import Image

PAGE_SIDE = 2400
"""The long side of the page image, in pixels: about 200 dots per inch for A4."""
DETECT_SIDE = 1600
"""The long side the detector sees, in pixels."""
LINE_HEIGHT = 48
MAX_LINE = 3200
BATCH = 6
MIN_SKEW = 0.3
"""Degrees: a page that leans more is straightened first."""

_MEAN = np.array([0.485, 0.456, 0.406], dtype=np.float32)
_STD = np.array([0.229, 0.224, 0.225], dtype=np.float32)


class Blob(NamedTuple):
    """One connected region of the detector's map, in its pixels (``x1`` and ``y1`` excluded)."""

    x0: int
    y0: int
    x1: int
    y1: int
    slope: float


def blobs(mask: Any) -> list[Blob]:
    """The connected regions of a boolean map: its horizontal runs, joined from row to row."""
    edges = np.diff(np.pad(mask.astype(np.int8), ((0, 0), (1, 1))), axis=1)
    rows, starts = np.nonzero(edges == 1)
    ends = np.nonzero(edges == -1)[1]
    parent = list(range(len(rows)))

    def root(i: int) -> int:
        while parent[i] != i:
            parent[i] = parent[parent[i]]
            i = parent[i]
        return i

    runs = list(zip(rows.tolist(), starts.tolist(), ends.tolist(), strict=True))
    above = 0  # the first run that can still touch the current one
    for i, (y, x0, x1) in enumerate(runs):
        while runs[above][0] < y - 1 or (runs[above][0] == y - 1 and runs[above][2] < x0):
            above += 1
        j = above
        while j < i and runs[j][0] == y - 1 and runs[j][1] <= x1:
            parent[root(i)] = root(j)
            j += 1
    regions: dict[int, list[int]] = {}
    for i in range(len(runs)):
        regions.setdefault(root(i), []).append(i)
    found = []
    for members in regions.values():
        y, x0, x1 = rows[members], starts[members], ends[members]
        weight, middle = x1 - x0, (x0 + x1 - 1) / 2
        dx = middle - np.average(middle, weights=weight)
        spread = float((weight * (dx**2 + (weight**2 - 1) / 12)).sum())
        slope = float((weight * dx * (y - np.average(y, weights=weight))).sum()) / (spread or 1.0)
        found.append(Blob(int(x0.min()), int(y.min()), int(x1.max()), int(y.max()) + 1, slope))
    return found


def in_lines(items: list[tuple[float, float, float, str]]) -> str:
    """``(x0, y0, y1, text)`` pieces in reading order: those on the same line are joined."""
    lines: list[tuple[float, float, list[tuple[float, str]]]] = []
    for x0, y0, y1, text in sorted(items, key=lambda item: item[1] + item[2]):
        if lines:
            top, bottom, pieces = lines[-1]
            if min(bottom, y1) - max(top, y0) > 0.5 * min(bottom - top, y1 - y0):
                pieces.append((x0, text))
                continue
        lines.append((y0, y1, [(x0, text)]))
    return "\n".join(" ".join(text for _, text in sorted(pieces)) for _, _, pieces in lines)


class PageReader:
    def __init__(self, detector: Any, recogniser: Any, characters: list[str]) -> None:
        self.detector = detector
        self.recogniser = recogniser
        self.characters = ["", *characters, " "]  # the first class of the model is "nothing"

    def read(self, page: Image.Image) -> str:
        """The text of an RGB page, one line per line."""
        found, scale = self._detect(page)
        wide = [b.slope for b in found if b.x1 - b.x0 > 8 * (b.y1 - b.y0) / (1 + 8 * abs(b.slope))]
        angle = math.degrees(math.atan(float(np.median(wide)))) if wide else 0.0
        if abs(angle) > MIN_SKEW:
            page = page.rotate(angle, Image.Resampling.BICUBIC, expand=True, fillcolor="white")
            found, scale = self._detect(page)
        boxes = []
        for blob in found:
            width, height = blob.x1 - blob.x0, blob.y1 - blob.y0
            grow = 1.5 * width * height / (2 * (width + height))  # the map shows a shrunk line
            box = (
                max(0, round((blob.x0 - grow) * scale)),
                max(0, round((blob.y0 - grow) * scale)),
                min(page.width, round((blob.x1 + grow) * scale)),
                min(page.height, round((blob.y1 + grow) * scale)),
            )
            if box[2] - box[0] > 3 and box[3] - box[1] > 3:
                boxes.append(box)
        boxes.sort(key=lambda b: (b[2] - b[0]) / (b[3] - b[1]))  # lines of one length together
        items: list[tuple[float, float, float, str]] = []
        for i in range(0, len(boxes), BATCH):
            batch = boxes[i : i + BATCH]
            texts = self._recognise([page.crop(box) for box in batch])
            items += [(b[0], b[1], b[3], t) for b, t in zip(batch, texts, strict=True) if t.strip()]
        return in_lines(items)

    def _detect(self, page: Image.Image) -> tuple[list[Blob], float]:
        """The lines found, and the size of one pixel of the map in pixels of ``page``."""
        ratio = min(1.0, DETECT_SIDE / max(page.size))
        width, height = (max(1, round(side * ratio)) for side in page.size)
        small = np.asarray(page.resize((width, height), Image.Resampling.BILINEAR))
        # The network wants multiples of 32: white is added at the right and at the bottom.
        canvas = np.full((-(-height // 32) * 32, -(-width // 32) * 32, 3), 255, dtype=np.float32)
        canvas[:height, :width] = small[:, :, ::-1]  # the models learned on BGR
        values = ((canvas / 255 - _MEAN) / _STD).transpose(2, 0, 1)[None]
        name = self.detector.get_inputs()[0].name
        chances = self.detector.run(None, {name: values})[0][0, 0]
        found = [
            b
            for b in blobs(chances > 0.3)
            if min(b.x1 - b.x0, b.y1 - b.y0) >= 3 and chances[b.y0 : b.y1, b.x0 : b.x1].max() > 0.6
        ]
        return found, 1 / ratio

    def _recognise(self, crops: list[Image.Image]) -> list[str]:
        widths = [min(MAX_LINE, max(1, math.ceil(LINE_HEIGHT * c.width / c.height))) for c in crops]
        batch = np.zeros((len(crops), 3, LINE_HEIGHT, max(320, *widths)), dtype=np.float32)
        for row, crop, width in zip(batch, crops, widths, strict=True):
            line = np.asarray(crop.resize((width, LINE_HEIGHT), Image.Resampling.BILINEAR))
            row[:, :, :width] = line[:, :, ::-1].transpose(2, 0, 1) / 127.5 - 1
        name = self.recogniser.get_inputs()[0].name
        chances = self.recogniser.run(None, {name: batch})[0]
        texts = []
        for best, sure in zip(chances.argmax(axis=2), chances.max(axis=2), strict=True):
            kept = (best != 0) & (np.diff(best, prepend=0) != 0)  # a repeated class is one letter
            good = kept.any() and sure[kept].mean() > 0.5
            texts.append("".join(self.characters[c] for c in best[kept]) if good else "")
        return texts


@functools.lru_cache(maxsize=1)
def page_reader(detector: str, recogniser: str, characters: str) -> PageReader:
    """The reader over the three files of the model, loaded once."""
    import yaml

    from telcontar.core.inference.gliner import _session  # pyright: ignore[reportPrivateUsage]

    sessions = _session(detector), _session(recogniser)
    with open(characters, encoding="utf-8") as stream:
        listed = yaml.safe_load(stream)["PostProcess"]["character_dict"]
    return PageReader(*sessions, [str(c) for c in listed])
