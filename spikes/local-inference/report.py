"""Turn the raw runs of .cache/runs into results/*.json and print Markdown tables.

Temperature and thresholds are fitted on S (dev) and applied unchanged to M (held-out).
All numbers are synthetic (ADR-22).
"""

from __future__ import annotations

import json
import re
import unicodedata
from collections import defaultdict

import numpy as np

import corpus
import metrics
from bench import RUNS, labels, pair_pool
from common import HERE
from gliner_onnx import flat_spans

RESULTS = HERE / "results"


def read(job: str) -> list[dict]:
    path = RUNS / f"{job}.jsonl"
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines()]


def meta(job: str) -> dict:
    path = RUNS / f"{job}.meta.json"
    return json.loads(path.read_text()) if path.exists() else {}


def jobs(prefix: str) -> list[str]:
    paths = RUNS.glob(f"{prefix}.*.jsonl")
    return sorted(p.name[: -len(".jsonl")] for p in paths if p.stat().st_size)


def dump(name: str, value) -> None:
    RESULTS.mkdir(exist_ok=True)
    text = json.dumps(value, indent=1, ensure_ascii=False)
    (RESULTS / f"{name}.json").write_text(text + "\n", encoding="utf-8")


# --- classification -------------------------------------------------------------------


def _arrays(rows: list[dict]):
    keys = rows[0]["keys"]
    logits = np.array([r["logits"] for r in rows])
    gold = np.array([keys.index(r["gold"]) for r in rows])
    return keys, logits, gold


def _f1(rows: list[dict]) -> dict:
    pairs = [(r["gold"], r["keys"][int(np.argmax(r["logits"]))]) for r in rows]
    low, high = metrics.bootstrap(pairs, metrics.macro_f1)
    return {
        "n": len(pairs),
        "macro_f1": round(metrics.macro_f1(pairs), 3),
        "ci95": [round(low, 3), round(high, 3)],
        "accuracy": round(metrics.accuracy(pairs), 3),
    }


def classification() -> list[dict]:
    out = []
    for job in jobs("classify"):
        _, target, model, where, variant, tokens = job.split(".")
        name, size = where.rsplit("-", 1)
        rows = read(job)
        keys, logits, gold = _arrays(rows)
        entry = {
            "target": target,
            "model": model,
            "corpus": name,
            "size": size,
            "variant": variant,
            "tokens": int(tokens),
            **_f1(rows),
            "complete": meta(job).get("complete"),
            "peak_rss_mb": meta(job).get("peak_rss_mb"),
            "mean_s": round(float(np.mean([r["s"] for r in rows])), 3),
        }
        probability = metrics.softmax(logits)
        correct = (probability.argmax(1) == gold).astype(float)
        entry["ece_raw"] = round(metrics.ece(probability.max(1), correct), 3)
        dev = job.replace(f"-{size}.", "-S.")
        if (RUNS / f"{dev}.jsonl").exists():
            _, dev_logits, dev_gold = _arrays(read(dev))
            temperature = metrics.fit_temperature(dev_logits, dev_gold)
            scaled = metrics.softmax(logits, temperature)
            entry["temperature"] = round(temperature, 2)
            entry["ece_scaled"] = round(metrics.ece(scaled.max(1), correct), 3)
            entry["temperature_fitted_on"] = "same set" if size == "S" else "S"
        entry["by_language"] = {
            lang: _f1([r for r in rows if r["language"] == lang])
            for lang in sorted({r["language"] for r in rows})
        }
        if size == "M":
            confusion: dict = defaultdict(int)
            for r in rows:
                predicted = r["keys"][int(np.argmax(r["logits"]))]
                if predicted != r["gold"]:
                    confusion[f"{r['gold']}->{predicted}"] += 1
            entry["top_confusions"] = dict(sorted(confusion.items(), key=lambda kv: -kv[1])[:5])
        out.append(entry)
    return out


# --- entities and PII -----------------------------------------------------------------

ENTITY_KINDS = ("person", "organisation", "date")
PII_KINDS = ("person", "email", "phone", "iban")
ALL_KINDS = ("person", "organisation", "date", "email", "phone", "iban")


def norm(kind: str, value: str) -> str:
    value = unicodedata.normalize("NFC", value).casefold()
    if kind in ("phone", "iban"):
        return re.sub(r"[^0-9a-z+]", "", value)
    return " ".join(value.split()).strip(" .,;:()[]\"'«»")


def gold_sets(doc: dict, field: str) -> set[tuple[str, str]]:
    if field == "mentions":
        return {(m["kind"], norm(m["kind"], m["surface"])) for m in doc["mentions"]}
    return {(p["kind"], norm(p["kind"], p["value"])) for p in doc["pii"]}


def predicted_set(record: dict, thresholds: dict[str, float]) -> set[tuple[str, str]]:
    kinds = list(labels()["entities"].values())
    groups: dict = defaultdict(list)
    for q, score, window, a, b, surface in record["found"]:
        if score >= thresholds[kinds[q]]:
            groups[(q, window)].append((score, a, b, surface))
    out = set()
    for (q, _), items in groups.items():
        for item in flat_spans(items):
            value = norm(kinds[q], item[3])
            if value:
                out.add((kinds[q], value))
    return out


def _counts(rows, kinds, lenient=False):
    """rows = [(gold set, predicted set)] -> {kind: [tp_pred, predicted, tp_gold, gold]}."""
    table = {k: [0, 0, 0, 0] for k in kinds}
    for gold, predicted in rows:
        for kind in kinds:
            g = {v for k, v in gold if k == kind}
            p = {v for k, v in predicted if k == kind}
            if lenient:
                hit_p = sum(any(x in y or y in x for y in g) for x in p)
                hit_g = sum(any(x in y or y in x for x in p) for y in g)
            else:
                hit_p = hit_g = len(g & p)
            row = table[kind]
            row[0] += hit_p
            row[1] += len(p)
            row[2] += hit_g
            row[3] += len(g)
    return table


def _score(table: dict) -> dict:
    def one(row):
        precision = row[0] / row[1] if row[1] else 0.0
        recall = row[2] / row[3] if row[3] else 0.0
        f1 = 2 * precision * recall / (precision + recall) if precision + recall else 0.0
        return {"p": round(precision, 3), "r": round(recall, 3), "f1": round(f1, 3), "gold": row[3]}

    total = [sum(row[i] for row in table.values()) for i in range(4)]
    return {"micro": one(total), **{k: one(v) for k, v in table.items()}}


REGEX = {
    "email": re.compile(r"[\w.+-]+@[\w-]+(?:\.[\w-]+)+"),
    "iban": re.compile(r"\b[A-Z]{2}\d{2}(?:[ ]?[A-Z0-9]{4}){2,7}(?:[ ]?[A-Z0-9]{1,3})?\b"),
    "phone": re.compile(r"(?<![\w/])(?:\+\d{1,3}|0)(?:[ .()-]{0,2}\d){8,12}(?!\w)"),
}


def regex_set(text: str) -> set[tuple[str, str]]:
    return {(kind, norm(kind, m.group())) for kind, rx in REGEX.items() for m in rx.finditer(text)}


def entities() -> list[dict]:
    out = []
    thresholds_by_model: dict = {}
    grid = [round(x, 2) for x in np.arange(0.2, 0.96, 0.05)]
    runs = jobs("entities")
    runs.sort(key=lambda j: "-S." not in j)  # S first: it fixes the thresholds
    loaded = {}
    for job in runs:
        _, model, where, tokens = job.split(".")
        name, size = where.rsplit("-", 1)
        docs = {d["path"]: d for d in corpus.extractable(name, size)}
        loaded[job] = (model, name, size, int(tokens), read(job), docs)
    for model_key in {v[0] for v in loaded.values()}:
        dev = [v for v in loaded.values() if v[0] == model_key and v[2] == "S"]
        if not dev:
            continue
        tables: dict = {"mentions": {}, "pii": {}}
        for t in grid:
            every = dict.fromkeys(ALL_KINDS, t)
            predicted = [(v[5][r["id"]], predicted_set(r, every)) for v in dev for r in v[4]]
            for field, kinds in (("mentions", ENTITY_KINDS), ("pii", ("email", "phone", "iban"))):
                rows = [(gold_sets(doc, field), found) for doc, found in predicted]
                tables[field][t] = _score(_counts(rows, kinds))
        best = {}
        for kind in ALL_KINDS:
            field = "mentions" if kind in ENTITY_KINDS else "pii"
            best[kind] = max(grid, key=lambda t: tables[field][t][kind]["f1"])
        thresholds_by_model[model_key] = best
    for job, (model, name, size, tokens, records, docs) in loaded.items():
        info = meta(job)
        base = {
            "model": model,
            "corpus": name,
            "size": size,
            "tokens": tokens,
            "n": len(records),
            "complete": info.get("complete"),
            "peak_rss_mb": info.get("peak_rss_mb"),
            "mean_s": round(float(np.mean([r["s"] for r in records])), 3),
        }
        text = corpus.texts(name, size, [docs[r["id"]] for r in records])
        variants = {"threshold 0.5": dict.fromkeys(ALL_KINDS, 0.5)}
        if model in thresholds_by_model:
            variants["thresholds from S"] = thresholds_by_model[model]
        for label, thresholds in variants.items():
            predicted = [predicted_set(r, thresholds) for r in records]
            mention_rows = [
                (gold_sets(docs[r["id"]], "mentions"), p) for r, p in zip(records, predicted)
            ]
            pii_rows = [(gold_sets(docs[r["id"]], "pii"), p) for r, p in zip(records, predicted)]

            def micro(rows):
                return _score(_counts(rows, ENTITY_KINDS))["micro"]["f1"]

            low, high = metrics.bootstrap(mention_rows, micro, rounds=300)
            languages = {}
            for lang in sorted({docs[r["id"]]["language"] for r in records}):
                rows = [
                    row
                    for r, row in zip(records, mention_rows)
                    if docs[r["id"]]["language"] == lang
                ]
                languages[lang] = {
                    "n": len(rows),
                    "entity": _score(_counts(rows, ENTITY_KINDS))["micro"],
                }
            out.append(
                {
                    **base,
                    "setting": label,
                    "thresholds": thresholds,
                    "entity": _score(_counts(mention_rows, ENTITY_KINDS)),
                    "entity_micro_f1_ci95": [round(low, 3), round(high, 3)],
                    "entity_lenient": _score(_counts(mention_rows, ENTITY_KINDS, True)),
                    "pii": _score(_counts(pii_rows, PII_KINDS)),
                    "by_language": languages,
                }
            )
        rows = [(gold_sets(docs[r["id"]], "pii"), regex_set(text[r["id"]])) for r in records]
        out.append(
            {
                **base,
                "model": "regex",
                "setting": "regex baseline",
                "pii": _score(_counts(rows, ("email", "phone", "iban"))),
            }
        )
    return out


# --- quantisation fidelity ------------------------------------------------------------

FIDELITY = (
    ("gliner25-multi-int4", "gliner25-multi-fp32"),
    ("gliclass-x-i8", "gliclass-x-fp32"),
)


def fidelity() -> list[dict]:
    """Quantised file against the fp32 file of the same export, on the same documents."""
    out = []
    for quantised, reference in FIDELITY:
        both = []
        for job in jobs("classify"):
            parts = job.split(".")
            other = ".".join([*parts[:2], reference, *parts[3:]])
            if parts[2] != quantised or not (RUNS / f"{other}.jsonl").exists():
                continue
            full = {r["id"]: r for r in read(other)}
            both += [(r, full[r["id"]]) for r in read(job) if r["id"] in full]
        if both:
            same = [int(np.argmax(a["logits"])) == int(np.argmax(b["logits"])) for a, b in both]
            corr = [np.corrcoef(a["logits"], b["logits"])[0, 1] for a, b in both]
            out.append(
                {
                    "task": "classify",
                    "model": quantised,
                    "reference": reference,
                    "n": len(both),
                    "same_top1": round(float(np.mean(same)), 3),
                    "logit_correlation": round(float(np.mean(corr)), 3),
                    "macro_f1": _f1([a for a, _ in both])["macro_f1"],
                    "reference_macro_f1": _f1([b for _, b in both])["macro_f1"],
                }
            )
        rows: dict = {quantised: [], reference: []}
        for job in jobs("entities"):
            _, model, where, tokens = job.split(".")
            other = f"entities.{reference}.{where}.{tokens}"
            if model != quantised or not (RUNS / f"{other}.jsonl").exists():
                continue
            name, size = where.rsplit("-", 1)
            docs = {d["path"]: d for d in corpus.extractable(name, size)}
            full = {r["id"]: r for r in read(other)}
            for record in read(job):
                if record["id"] not in full:
                    continue
                half = dict.fromkeys(ALL_KINDS, 0.5)
                gold = gold_sets(docs[record["id"]], "mentions")
                rows[quantised].append((gold, predicted_set(record, half)))
                rows[reference].append((gold, predicted_set(full[record["id"]], half)))
        if rows[quantised]:
            agreement = [(b[1], a[1]) for a, b in zip(rows[quantised], rows[reference])]
            kinds = ENTITY_KINDS
            out.append(
                {
                    "task": "entities",
                    "model": quantised,
                    "reference": reference,
                    "n": len(rows[quantised]),
                    "agreement_f1": _score(_counts(agreement, kinds))["micro"]["f1"],
                    "entity_f1": _score(_counts(rows[quantised], kinds))["micro"]["f1"],
                    "reference_entity_f1": _score(_counts(rows[reference], kinds))["micro"]["f1"],
                }
            )
    return out


# --- near-duplicate / version pre-sort ------------------------------------------------


def _pair_entry(per_query: list[dict]) -> dict:
    def mean(key):
        return lambda items: float(np.mean([i[key] for i in items]))

    out = {"queries": len(per_query)}
    for key, label in (("recall", "recall_at_10"), ("ap", "map")):
        low, high = metrics.bootstrap(per_query, mean(key))
        out[label] = round(mean(key)(per_query), 3)
        out[label + "_ci95"] = [round(low, 3), round(high, 3)]
    return out


def pairs() -> list[dict]:
    from embed import baseline_scores

    out = []
    sizes: dict = defaultdict(dict)
    for job in jobs("embed"):
        _, model, where, tokens = job.split(".")
        sizes[where][model] = job
    for where, models in sorted(sizes.items()):
        name, size = where.rsplit("-", 1)
        count = 0 if size == "S" else 600
        docs, positives = pair_pool(name, size, count)
        text = corpus.texts(name, size, docs)
        base = {"corpus": name, "size": size, "pool": len(docs)}
        for model, matrix in baseline_scores([text[d["path"]] for d in docs]).items():
            out.append({**base, "model": model, **_pair_entry(metrics.ranking(matrix, positives))})
        for model, job in sorted(models.items()):
            rows = {r["id"]: r for r in read(job)}
            if any(d["path"] not in rows for d in docs):
                continue
            matrix = np.array([rows[d["path"]]["v"] for d in docs], dtype=np.float32)
            info = meta(job)
            out.append(
                {
                    **base,
                    "model": model,
                    **_pair_entry(metrics.ranking(matrix @ matrix.T, positives)),
                    "peak_rss_mb": info.get("peak_rss_mb"),
                    "mean_s": round(float(np.mean([r["s"] for r in rows.values()])), 3),
                }
            )
    for job in jobs("rerank"):
        _, model, where, first, tokens = job.split(".")
        name, size = where.rsplit("-", 1)
        docs, positives = pair_pool(name, size, 0 if size == "S" else 600)
        records = read(job)
        before, after = [], []
        for r in records:
            wanted = positives[r["q"]]
            reranked = [r["top"][i] for i in np.argsort(-np.array(r["scores"]), kind="stable")]
            for order, sink in ((r["top"], before), (reranked, after)):
                ranks = [i + 1 for i, d in enumerate(order) if d in wanted]
                sink.append(
                    {
                        "recall": sum(x <= 10 for x in ranks) / len(wanted),
                        "ap": sum((n + 1) / x for n, x in enumerate(ranks)) / len(wanted),
                    }
                )
        info = meta(job)
        out.append(
            {
                "corpus": name,
                "size": size,
                "model": f"{first}+{model}",
                "rerank": True,
                "first_stage_top20": _pair_entry(before),
                **_pair_entry(after),
                "peak_rss_mb": info.get("peak_rss_mb"),
                "s_per_pair": round(float(np.mean([r["s"] / len(r["top"]) for r in records])), 3),
            }
        )
    return out


def speed() -> list[dict]:
    out = []
    for job in jobs("speed"):
        _, kind, model, tokens = job.split(".")
        out.append({"kind": kind, "tokens": int(tokens), **meta(job)})
    for job in jobs("tier0"):
        out.append({"kind": "tier0 all loaded", **meta(job)})
    for row in out:
        row.pop("available_mb_before", None)
    return out


def table(rows: list[dict], columns: list[str]) -> None:
    print("| " + " | ".join(columns) + " |")
    print("|" + "---|" * len(columns))
    for row in rows:
        print("| " + " | ".join(str(row.get(c, "")) for c in columns) + " |")


def main() -> None:
    import argparse

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "sections",
        nargs="*",
        default=["classification", "fidelity", "entities", "pairs", "speed"],
    )
    args = parser.parse_args()
    for section in args.sections:
        rows = {
            "classification": classification,
            "fidelity": fidelity,
            "entities": entities,
            "pairs": pairs,
            "speed": speed,
        }[section]()
        dump(section, rows)
        print(f"\n## {section}\n")
        if section == "classification":
            table(
                rows,
                [
                    "target",
                    "model",
                    "corpus",
                    "size",
                    "variant",
                    "tokens",
                    "n",
                    "macro_f1",
                    "ci95",
                    "accuracy",
                    "ece_raw",
                    "ece_scaled",
                    "temperature",
                    "mean_s",
                ],
            )
        elif section == "fidelity":
            table(
                rows,
                [
                    "task",
                    "model",
                    "n",
                    "same_top1",
                    "logit_correlation",
                    "macro_f1",
                    "reference_macro_f1",
                    "agreement_f1",
                    "entity_f1",
                    "reference_entity_f1",
                ],
            )
        elif section == "entities":
            flat = [
                {
                    **r,
                    "entity_f1": r.get("entity", {}).get("micro", {}).get("f1", ""),
                    "per_kind": {k: r["entity"][k]["f1"] for k in ENTITY_KINDS}
                    if "entity" in r
                    else "",
                    "pii_recall": {k: r["pii"][k]["r"] for k in r["pii"] if k != "micro"},
                    "pii_p": r["pii"]["micro"]["p"],
                }
                for r in rows
            ]
            table(
                flat,
                [
                    "model",
                    "corpus",
                    "size",
                    "n",
                    "setting",
                    "entity_f1",
                    "per_kind",
                    "pii_recall",
                    "pii_p",
                    "mean_s",
                    "peak_rss_mb",
                ],
            )
        elif section == "pairs":
            table(
                rows,
                [
                    "corpus",
                    "size",
                    "model",
                    "pool",
                    "queries",
                    "recall_at_10",
                    "recall_at_10_ci95",
                    "map",
                    "first_stage_top20",
                    "mean_s",
                    "s_per_pair",
                ],
            )
        else:
            table(
                rows,
                [
                    "kind",
                    "model",
                    "models",
                    "tokens",
                    "docs_per_s",
                    "p50_s",
                    "load_s",
                    "peak_rss_mb",
                    "size_mb",
                ],
            )


if __name__ == "__main__":
    main()
