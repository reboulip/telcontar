"""Tier-0 benchmark (AH11): quality and speed of the local entity/PII and classification models.

``uv run --extra local python -m benchmarks.run tier0 [--corpus sirh] [--size S] [--docs 30]``

Ported from the POC-3 spike (folder ``spikes/local-inference``, now only at the tag ``g0-spikes``) onto the product API (``telcontar.core.inference``), so it
measures what a user gets. Decisions, repeated in the report header:

* Entity match is exact on ``(kind, normalised value)`` per document. Two gold sets, as in POC-3:
  entities (person, organisation, date) against the ``mentions`` of the ground truth, and PII
  (person, email, phone, iban) against its ``pii`` list. One gold set for all kinds would count
  every date and organisation as a false positive.
* Micro and macro F1 (macro = mean over the kinds with gold), ECE with 10 bins over span scores,
  95 % bootstrap interval over documents (500 rounds, seed 7). Thresholds are the manifest ones
  (fitted on S); run ``--size M`` for the held-out check.
* Speed: sequential calls on fixed ~1,000-token inputs after one warm-up, at 2 threads. Peak RSS is
  of this one process with both models loaded (the sum, not one model alone).
* Floor: entities and PII must reach ``FLOOR_DOCS_PER_S``; the run exits 1 below it. Classification
  is opt-in and has no floor: its accuracy is reported (G0 amendment).

The report goes to ``benchmarks/reports/tier0-<date>.md`` (gitignored). The real run is slow and
needs the weights (``tct models pull``): never run it next to the test suite.
"""

from __future__ import annotations

import argparse
import hashlib
import io
import random
import sys
import time
import unicodedata
from collections import Counter
from datetime import date
from typing import Any

from benchmarks.corpusgen.cache import REPO_ROOT, ensure_corpus, load_ground_truth

REPORTS = REPO_ROOT / "benchmarks" / "reports"
FLOOR_DOCS_PER_S = 0.2
INPUT_TOKENS = 1000
BOOTSTRAP_ROUNDS = 500
CLASSIFY_TASK = "document_type"
GROUPS = {
    "mentions": ("Entities", ("person", "organisation", "date")),
    "pii": ("PII", ("person", "email", "phone", "iban")),
}

Doc = dict[str, Any]
"""``text``, ``mentions`` and ``pii`` (sets of ``(kind, value)``), ``label`` (the type)."""


# -- metrics ----------------------------------------------------------------------------------


def norm(kind: str, value: str) -> str:
    flat = unicodedata.normalize("NFC", value).casefold()
    if kind in ("iban", "phone"):
        return "".join(c for c in flat if c.isalnum() or c == "+")
    return " ".join(flat.split()).strip(" .,;:()[]\"'«»")  # a span often ends on the full stop


def _f1(tp: int, predicted: int, gold: int) -> float:
    precision = tp / predicted if predicted else 0.0
    recall = tp / gold if gold else 0.0
    return 2 * precision * recall / (precision + recall) if precision + recall else 0.0


def counts(gold: set[tuple[str, str]], found: set[tuple[str, str]], kinds: set[str]) -> Counter:
    """Per kind: true positives, predictions and gold of one document, as ``kind/tp`` keys."""
    out: Counter = Counter()
    for kind in kinds:
        g = {v for k, v in gold if k == kind}
        p = {v for k, v in found if k == kind}
        out[f"{kind}/tp"] += len(g & p)
        out[f"{kind}/pred"] += len(p)
        out[f"{kind}/gold"] += len(g)
    return out


def scores(per_doc: list[Counter], kinds: set[str]) -> dict[str, float]:
    total: Counter = Counter()
    for row in per_doc:
        total.update(row)
    by_kind = {k: _f1(total[f"{k}/tp"], total[f"{k}/pred"], total[f"{k}/gold"]) for k in kinds}
    present = [k for k in kinds if total[f"{k}/gold"]]
    tp, pred, gold = (sum(total[f"{k}/{x}"] for k in kinds) for x in ("tp", "pred", "gold"))
    return {
        "micro_f1": _f1(tp, pred, gold),
        "macro_f1": sum(by_kind[k] for k in present) / len(present) if present else 0.0,
        **{f"f1:{k}": v for k, v in sorted(by_kind.items())},
    }


def bootstrap(
    per_doc: list[Counter], kinds: set[str], rounds: int = BOOTSTRAP_ROUNDS, seed: int = 7
) -> tuple[float, float]:
    """95 % interval of micro F1 over documents."""
    rng = random.Random(seed)
    values = sorted(
        scores([per_doc[rng.randrange(len(per_doc))] for _ in per_doc], kinds)["micro_f1"]
        for _ in range(rounds)
    )
    return values[int(0.025 * rounds)], values[min(int(0.975 * rounds), rounds - 1)]


def ece(points: list[tuple[float, bool]], bins: int = 10) -> float:
    """Expected calibration error of ``(confidence, correct)`` points."""
    total = 0.0
    for b in range(bins):
        inside = [(c, ok) for c, ok in points if min(int(c * bins), bins - 1) == b]
        if inside:
            confidence = sum(c for c, _ in inside) / len(inside)
            accuracy = sum(ok for _, ok in inside) / len(inside)
            total += len(inside) / len(points) * abs(accuracy - confidence)
    return total


# -- measures ---------------------------------------------------------------------------------


def peak_rss_mb() -> float:
    if sys.platform == "win32":
        import ctypes
        from ctypes import wintypes

        class Counters(ctypes.Structure):
            _fields_ = [("cb", wintypes.DWORD), ("PageFaultCount", wintypes.DWORD)] + [
                (n, ctypes.c_size_t)
                for n in ("PeakWorkingSetSize", "WorkingSetSize", "QuotaPeakPagedPoolUsage",
                          "QuotaPagedPoolUsage", "QuotaPeakNonPagedPoolUsage",
                          "QuotaNonPagedPoolUsage", "PagefileUsage", "PeakPagefileUsage")
            ]  # fmt: skip

        info = Counters()
        info.cb = ctypes.sizeof(info)
        process = ctypes.windll.kernel32.GetCurrentProcess()  # type: ignore[attr-defined]
        ctypes.windll.psapi.GetProcessMemoryInfo(process, ctypes.byref(info), info.cb)  # type: ignore[attr-defined]
        return round(info.PeakWorkingSetSize / 2**20, 1)
    import resource

    return round(resource.getrusage(resource.RUSAGE_SELF).ru_maxrss / 1024, 1)


def quality(extractor: Any, docs: list[Doc], kinds: set[str]) -> dict[str, dict[str, Any]]:
    """The scores of each group of ``GROUPS`` that the model's ``kinds`` cover; one extraction."""
    spans = [extractor.extract(doc["text"]) for doc in docs]
    out = {}
    for gold_field, (_, group) in GROUPS.items():
        wanted = kinds & set(group)
        per_doc: list[Counter] = []
        points: list[tuple[float, bool]] = []
        for doc, found in zip(docs, spans, strict=True):
            gold = doc[gold_field]
            values = [(s.kind, norm(s.kind, s.text), s.score) for s in found if s.kind in wanted]
            per_doc.append(counts(gold, {(k, v) for k, v, _ in values}, wanted))
            points += [(score, (k, v) in gold) for k, v, score in values]
        result: dict[str, Any] = scores(per_doc, wanted)
        result["recall"] = {
            k: sum(d[f"{k}/tp"] for d in per_doc) / total
            for k in sorted(wanted)
            if (total := sum(d[f"{k}/gold"] for d in per_doc))
        }
        result["ci95"] = bootstrap(per_doc, wanted) if per_doc else (0.0, 0.0)
        result["ece"] = ece(points) if points else 0.0
        result["documents"] = len(docs)
        out[gold_field] = result
    return out


def classification(model: Any, docs: list[Doc]) -> dict[str, Any]:
    labels = sorted({d["label"] for d in docs})
    right = 0
    for doc in docs:
        logits = model.classify(doc["text"], CLASSIFY_TASK, labels)
        right += labels[max(range(len(labels)), key=lambda i: logits[i])] == doc["label"]
    return {
        "documents": len(docs),
        "labels": len(labels),
        "accuracy": right / len(docs) if docs else 0.0,
    }


def fixed_inputs(
    encoder: Any, docs: list[Doc], count: int, tokens: int = INPUT_TOKENS
) -> list[str]:
    """``count`` texts of about ``tokens`` sub-tokens of this model's tokenizer, from the corpus."""
    out = []
    for i in range(count):
        words: list[str] = []
        used, k = 0, i
        while used < tokens:
            for word in docs[k % len(docs)]["text"].split():
                used += len(encoder.ids(word))
                words.append(word)
                if used >= tokens:
                    break
            k += 1
        out.append(" ".join(words))
    return out


def speed(call: Any, inputs: list[str]) -> dict[str, float]:
    """Sequential calls after one warm-up: documents per second and the median call."""
    call(inputs[0])
    times = []
    for text in inputs[1:]:
        start = time.perf_counter()
        call(text)
        times.append(time.perf_counter() - start)
    return {
        "docs_per_s": round(len(times) / sum(times), 3),
        "p50_s": round(sorted(times)[len(times) // 2], 4),
        "n": len(times),
    }


def run(
    extractor: Any,
    classifier: Any,
    docs: list[Doc],
    kinds: set[str],
    speed_docs: int = 4,
    floor: float = FLOOR_DOCS_PER_S,
) -> dict[str, Any]:
    """Every measure, and ``ok`` (the entity speed floor held)."""
    result: dict[str, Any] = {"quality": quality(extractor, docs, kinds)}
    inputs = fixed_inputs(extractor, docs, speed_docs + 1)
    result["entity_speed"] = speed(extractor.extract, inputs)
    if classifier is not None:
        result["classification"] = classification(classifier, docs)
        result["classify_speed"] = speed(
            lambda text: classifier.classify(text, CLASSIFY_TASK, ["a", "b"], None, INPUT_TOKENS),
            fixed_inputs(classifier, docs, speed_docs + 1),
        )
    result["peak_rss_mb"] = peak_rss_mb()
    result["floor"] = floor
    result["ok"] = result["entity_speed"]["docs_per_s"] >= floor
    return result


def render(result: dict[str, Any], header: str) -> str:
    s = result["entity_speed"]
    lines = [
        f"# Tier-0 benchmark — {date.today().isoformat()}",
        "",
        header,
        "",
        "Match: exact on (kind, normalised value); thresholds from the manifest (fitted on S); "
        f"bootstrap {BOOTSTRAP_ROUNDS} rounds, seed 7; peak RSS is one process with both models.",
        "",
    ]
    for field, (title, _) in GROUPS.items():
        q = result["quality"][field]
        lines += [
            f"## {title}",
            "",
            f"- documents: {q['documents']}",
            f"- micro F1: {q['micro_f1']:.3f} (95 % interval {q['ci95'][0]:.3f}–{q['ci95'][1]:.3f})",
            f"- macro F1: {q['macro_f1']:.3f}",
            f"- ECE (10 bins): {q['ece']:.3f}",
            "",
            "| kind | F1 | recall |",
            "|---|---|---|",
            *[
                f"| {kind} | {q[f'f1:{kind}']:.3f} | {recall:.3f} |"
                for kind, recall in q["recall"].items()
            ],
            "",
        ]
    lines += [
        f"Speed at {INPUT_TOKENS} tokens, 2 threads: {s['docs_per_s']} docs/s "
        f"(median {s['p50_s']} s, n={s['n']}). Floor {result['floor']} docs/s: "
        f"**{'met' if result['ok'] else 'NOT MET'}**.",
        "",
    ]
    if "classification" in result:
        c, cs = result["classification"], result["classify_speed"]
        lines += [
            "## Classification (opt-in, no floor)",
            "",
            f"- accuracy: {c['accuracy']:.3f} over {c['documents']} documents, {c['labels']} labels",
            f"- speed: {cs['docs_per_s']} docs/s (median {cs['p50_s']} s, n={cs['n']})",
            "",
        ]
    lines.append(f"Peak RSS: {result['peak_rss_mb']} MB")
    return "\n".join(lines) + "\n"


# -- corpus and entry point -------------------------------------------------------------------


def load_docs(corpus: str, size: str, count: int, kinds: set[str]) -> list[Doc]:
    """A deterministic sample of the corpus: product extraction, gold from the ground truth."""
    from telcontar.core.extraction.text import ExtractionFailed, extract

    root = ensure_corpus(corpus, size)
    truth = load_ground_truth(root)
    candidates = [d for d in truth["documents"] if d["has_text"] and not d["expected_failure"]]
    candidates.sort(key=lambda d: hashlib.sha256(("tier0:" + d["path"]).encode()).hexdigest())
    docs: list[Doc] = []
    for entry in candidates:
        if len(docs) >= count:
            break
        data = (root / "tree" / entry["path"]).read_bytes()
        try:
            text = extract(io.BytesIO(data), entry["path"])
        except ExtractionFailed:
            continue
        gold = {
            field: {
                (x["kind"], norm(x["kind"], x[key])) for x in entry[field] if x["kind"] in kinds
            }
            for field, key in (("mentions", "surface"), ("pii", "value"))
        }
        docs.append({"text": text, "label": entry["generic_type"], **gold})
    return docs


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="benchmarks.run tier0", description=__doc__)
    parser.add_argument("--corpus", default="sirh", choices=["sirh", "household", "labo"])
    parser.add_argument("--size", default="S", choices=["S", "M"])
    parser.add_argument("--docs", type=int, default=30)
    parser.add_argument("--speed-docs", type=int, default=4)
    parser.add_argument("--no-classify", action="store_true")
    args = parser.parse_args(argv)
    from telcontar.core.errors import TctError
    from telcontar.core.home import TctHome
    from telcontar.core.inference import gliner, manifest

    home = TctHome.from_env()
    entities, decide = manifest.model_for("entities"), manifest.model_for("classify")
    assert entities and decide, "the manifest serves entities and classify"
    try:
        extractor = gliner.entity_extractor(home, entities.key)
        classifier = None if args.no_classify else gliner.classifier(home, decide.key)
    except TctError as error:
        print(f"{error.message} {error.hint or ''}".strip(), file=sys.stderr)
        return 1
    kinds = set(entities.labels.values())
    docs = load_docs(args.corpus, args.size, args.docs, kinds)
    result = run(extractor, classifier, docs, kinds, args.speed_docs)
    header = f"Corpus {args.corpus}-{args.size}, model {entities.key}, {len(docs)} documents."
    REPORTS.mkdir(parents=True, exist_ok=True)
    path = REPORTS / f"tier0-{date.today().isoformat()}.md"
    path.write_text(render(result, header), encoding="utf-8")
    print(f"report: {path}")
    return 0 if result["ok"] else 1
