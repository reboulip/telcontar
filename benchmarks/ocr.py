"""Text recognition benchmark (ADR-45): scanned pages made from the text PDFs of the corpora.

``uv run --extra local python -m benchmarks.run ocr [--pages 20]`` (needs the model: ``tct models pull``)

One page in two is clean; the other leans up to 1.5 degrees and has blur, grey paper, noise and a
strong JPEG compression. The truth is the text layer of the page. Exit code 1 above 2 % of wrong
characters on a language. ``exact`` counts the amounts, dates, e-mails and IBANs read without a mistake.

Limit: synthetic pages. Real scans have stamps, handwriting and worse paper.
"""

from __future__ import annotations

import argparse
import io
import platform
import random
import re
import statistics
import sys
import time
from collections import defaultdict
from datetime import date

import numpy as np
import pypdfium2
from PIL import Image, ImageFilter
from rapidfuzz.distance import Levenshtein

from benchmarks.corpusgen.cache import REPO_ROOT, ensure_corpus, load_ground_truth
from telcontar.core.extraction import process, scans
from telcontar.core.home import TctHome
from telcontar.core.userconfig import UserConfig

LIMIT = 0.02
EXACT = re.compile(r"\S+@\S+\w|FR\d{2}[\d ]{10,}\d|\d{1,2}[/.]\d{1,2}[/.]\d{4}|\d[\d .]*\d(?= ?€)")


def scanned(rng: random.Random, noise: np.random.Generator, page: Image.Image) -> Image.Image:
    page = page.rotate(
        rng.uniform(-1.5, 1.5), Image.Resampling.BICUBIC, expand=True, fillcolor=255
    ).filter(ImageFilter.GaussianBlur(0.8))
    values = np.asarray(page, dtype=float) * 0.85 + 25
    values += noise.normal(0, 12, values.shape)
    return Image.fromarray(values.clip(0, 255).astype("uint8"))


def pages(count: int) -> list[tuple[str, bytes, str]]:
    """``count`` pages per language: its kind (``fr-clean``, ...), the JPEG, the true text."""
    found = defaultdict(list)
    for corpus in ("sirh", "labo", "household"):
        root = ensure_corpus(corpus, "S")
        for doc in load_ground_truth(root)["documents"]:
            if doc["format"] != "pdf" or doc["expected_failure"]:
                continue
            pdf = pypdfium2.PdfDocument(root / "tree" / doc["path"])
            for page in pdf:
                text = page.get_textpage().get_text_range().replace("\ufffe", "-")
                if len(text) > 300:
                    found[doc["language"]].append((page, text))
    rng, noise, made = random.Random(7), np.random.default_rng(7), []
    for language in ("fr", "en", "de"):
        rng.shuffle(found[language])
        for n, (page, text) in enumerate(found[language][:count]):
            image, poor = page.render(scale=200 / 72).to_pil().convert("L"), n % 2
            out = io.BytesIO()
            (scanned(rng, noise, image) if poor else image).save(
                out, "JPEG", quality=60 if poor else 85
            )
            made.append((f"{language}-{'poor' if poor else 'clean'}", out.getvalue(), text))
    return made


def main(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(prog="benchmarks.run ocr", description=__doc__)
    parser.add_argument("--pages", type=int, default=4, help="pages per language")
    args = parser.parse_args(argv)
    model = scans.model_files(TctHome.from_env(), UserConfig())
    if model is None:
        print("the model is not installed: run `tct models pull ppocrv5-latin`")
        return 1
    wrong: dict[str, list[int]] = defaultdict(lambda: [0, 0])
    seconds, exact, values = [], 0, 0
    for kind, data, text in pages(args.pages):
        started = time.perf_counter()
        got = process.read_scan(io.BytesIO(data), ".jpg", 1, model, 600)[0]
        seconds.append(time.perf_counter() - started)
        got, text = " ".join(got.split()), " ".join(text.split())
        wrong[kind][0] += Levenshtein.distance(got, text)
        wrong[kind][1] += len(text)
        wanted = [found.replace(" ", "") for found in EXACT.findall(text)]
        exact += sum(value in got.replace(" ", "") for value in wanted)
        values += len(wanted)
    rates = {kind: bad / total for kind, (bad, total) in sorted(wrong.items())}
    report = "\n".join(
        [
            f"# Text recognition benchmark — {date.today().isoformat()}", "",
            f"{len(seconds)} pages, {platform.system()} {platform.machine()}. Per page: median "
            f"{statistics.median(seconds):.1f} s, max {max(seconds):.1f} s.", "",
            "| Pages | Wrong characters |", "|---|---|",
            *[f"| {kind} | {rate:.2%} |" for kind, rate in rates.items()], "",
            f"Amounts, dates, e-mails and IBANs read exactly: {exact} of {values}.", "",
        ]
    )  # fmt: skip
    path = REPO_ROOT / "benchmarks" / "reports" / f"ocr-{date.today().isoformat()}.md"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(report, encoding="utf-8")
    print(f"{report}\nreport: {path}")
    return 0 if max(rates.values()) <= LIMIT else 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
