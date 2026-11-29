"""One benchmark job per process (one model), resumable, 2 threads.

Raw outputs go to .cache/runs/<job>.jsonl; report.py turns them into results/*.json.
Exit code 3 means "time budget spent, run the same command again".
"""

from __future__ import annotations

import argparse
import json
import sys
import time
import tomllib

import numpy as np

import corpus
from common import CACHE, HERE, THREADS, Files, mem_available_mb, peak_rss_mb

RUNS = CACHE / "runs"


def labels() -> dict:
    return tomllib.loads((HERE / "labels.toml").read_text(encoding="utf-8"))


def label_set(name: str, target: str, variant: str):
    table = labels()[name][target]
    if variant == "native":
        table = table.get("native", table.get("short"))
    else:
        table = table[variant]
    keys = list(table)
    if variant == "desc":
        return keys, [table[k][0] for k in keys], [table[k][1] for k in keys]
    return keys, [table[k] for k in keys], None


def guard(key: str) -> None:
    need = Files(key).size_mb() * 1.2 + 250
    if mem_available_mb() < need:
        raise SystemExit(f"RAM guard: {mem_available_mb():.0f} MB free, {key} wants {need:.0f}")


class Run:
    """Append-only results with resume and a wall-clock budget."""

    def __init__(self, job: str, budget: float) -> None:
        RUNS.mkdir(parents=True, exist_ok=True)
        self.path = RUNS / f"{job}.jsonl"
        self.meta = RUNS / f"{job}.meta.json"
        self.done: set[str] = set()
        if self.path.exists():
            for line in self.path.read_text(encoding="utf-8").splitlines():
                self.done.add(json.loads(line)["id"])
        self.deadline = time.monotonic() + budget
        self.fh = self.path.open("a", encoding="utf-8")

    def expired(self) -> bool:
        return time.monotonic() > self.deadline

    def add(self, record: dict) -> None:
        self.fh.write(json.dumps(record, ensure_ascii=False) + "\n")
        self.fh.flush()

    def finish(self, info: dict, complete: bool) -> None:
        old = json.loads(self.meta.read_text()) if self.meta.exists() else {}
        info["peak_rss_mb"] = max(peak_rss_mb(), old.get("peak_rss_mb", 0))
        info["complete"] = complete
        self.meta.write_text(json.dumps(info, indent=1))
        if not complete:
            sys.exit(3)


def classify(args) -> None:
    from gliner_onnx import load_classifier

    job = (
        f"classify.{args.target}.{args.model}.{args.corpus}-{args.size}"
        f".{args.variant}.{args.tokens}"
    )
    run = Run(job, args.budget)
    docs = corpus.sample(args.corpus, args.size, args.n)
    todo = [d for d in docs if d["path"] not in run.done]
    if todo:
        guard(args.model)
        text = corpus.texts(args.corpus, args.size, docs)
        keys, names, descriptions = label_set(args.corpus, args.target, args.variant)
        model = load_classifier(args.model)
        task = "document_type" if args.target == "type" else "category"
        for d in todo:
            if run.expired():
                break
            start = time.perf_counter()
            logits = model.classify(text[d["path"]], task, names, descriptions, args.tokens)
            gold = d["type"] if args.target == "type" else d["category"].split("/")[0]
            run.add(
                {
                    "id": d["path"],
                    "gold": gold,
                    "language": d["language"],
                    "keys": keys,
                    "logits": [round(v, 4) for v in logits],
                    "s": round(time.perf_counter() - start, 4),
                }
            )
            run.done.add(d["path"])
    run.finish({"model": args.model, "threads": THREADS}, all(d["path"] in run.done for d in docs))


def entities(args) -> None:
    from gliner_onnx import Gliner2

    job = f"entities.{args.model}.{args.corpus}-{args.size}.{args.tokens}"
    run = Run(job, args.budget)
    docs = corpus.sample(args.corpus, args.size, args.n)
    todo = [d for d in docs if d["path"] not in run.done]
    if todo:
        guard(args.model)
        text = corpus.texts(args.corpus, args.size, docs)
        names = list(labels()["entities"])
        model = Gliner2(args.model)
        for d in todo:
            if run.expired():
                break
            start = time.perf_counter()
            found = model.entities(text[d["path"]], names, args.tokens)
            run.add({"id": d["path"], "found": found, "s": round(time.perf_counter() - start, 4)})
            run.done.add(d["path"])
    run.finish({"model": args.model, "threads": THREADS}, all(d["path"] in run.done for d in docs))


def pair_pool(name: str, size: str, count: int):
    """Documents with unique content and the near-duplicate / version groups among them."""
    import hashlib

    truth = corpus.truth(name, size)
    by_path = {d["path"]: d for d in corpus.extractable(name, size)}
    canonical: dict[str, str] = {}
    for path in sorted(by_path):
        canonical.setdefault(by_path[path]["content_id"], path)
    alias = {p: canonical[d["content_id"]] for p, d in by_path.items()}
    parent: dict[str, str] = {}

    def find(x: str) -> str:
        while parent.setdefault(x, x) != x:
            parent[x] = parent[parent[x]]
            x = parent[x]
        return x

    for r in truth["relations"]:
        if r["kind"] in ("near_duplicate_of", "version_of", "supersedes"):
            a, b = alias.get(r["from"]), alias.get(r["to"])
            if a and b and a != b:
                parent[find(a)] = find(b)
    groups: dict[str, list[str]] = {}
    for path in list(parent):
        groups.setdefault(find(path), []).append(path)

    def order(path: str) -> str:
        return hashlib.sha256(("poc3:" + path).encode()).hexdigest()

    pool = sorted(canonical.values(), key=order)
    if count and count < len(pool):
        chosen: list[str] = []
        for members in sorted(groups.values(), key=lambda g: order(min(g))):
            if len(chosen) + len(members) <= count // 3:
                chosen += members
        grouped = {p for g in groups.values() for p in g}
        chosen += [p for p in pool if p not in grouped][: count - len(chosen)]
        pool = sorted(chosen, key=order)
    index = {p: i for i, p in enumerate(pool)}
    positives: dict[int, set[int]] = {}
    for members in groups.values():
        ids = {index[p] for p in members if p in index}
        for i in ids:
            if len(ids) > 1:
                positives[i] = ids - {i}
    return [by_path[p] for p in pool], positives


def embed(args) -> None:
    from embed import Embedder

    job = f"embed.{args.model}.{args.corpus}-{args.size}.{args.tokens}"
    run = Run(job, args.budget)
    docs, _ = pair_pool(args.corpus, args.size, args.n)
    todo = [d for d in docs if d["path"] not in run.done]
    if todo:
        guard(args.model)
        text = corpus.texts(args.corpus, args.size, docs)
        model = Embedder(args.model)
        for d in todo:
            if run.expired():
                break
            start = time.perf_counter()
            vector = model(text[d["path"]], args.tokens)
            run.add(
                {
                    "id": d["path"],
                    "v": [round(float(x), 5) for x in vector],
                    "s": round(time.perf_counter() - start, 4),
                }
            )
            run.done.add(d["path"])
    run.finish({"model": args.model, "threads": THREADS}, all(d["path"] in run.done for d in docs))


def first_stage(args, docs) -> np.ndarray:
    if args.first in ("minhash5", "rapidfuzz"):
        from embed import baseline_scores

        text = corpus.texts(args.corpus, args.size, docs)
        return baseline_scores([text[d["path"]] for d in docs])[args.first]
    rows = {}
    path = RUNS / f"embed.{args.first}.{args.corpus}-{args.size}.512.jsonl"
    for line in path.read_text(encoding="utf-8").splitlines():
        record = json.loads(line)
        rows[record["id"]] = record["v"]
    matrix = np.array([rows[d["path"]] for d in docs], dtype=np.float32)
    return matrix @ matrix.T


def rerank(args) -> None:
    from embed import Reranker

    job = f"rerank.{args.model}.{args.corpus}-{args.size}.{args.first}.{args.tokens}"
    run = Run(job, args.budget)
    docs, positives = pair_pool(args.corpus, args.size, args.n)
    text = corpus.texts(args.corpus, args.size, docs)
    scores = first_stage(args, docs)
    queries = sorted(positives)[: args.queries or None]
    todo = [q for q in queries if docs[q]["path"] not in run.done]
    if todo:
        guard(args.model)
        model = Reranker(args.model)
        for q in todo:
            if run.expired():
                break
            row = scores[q].astype(float).copy()
            row[q] = -np.inf
            top = [int(i) for i in np.argsort(-row, kind="stable")[: args.depth]]
            start = time.perf_counter()
            values = [model(text[docs[q]["path"]], text[docs[i]["path"]], args.tokens) for i in top]
            run.add(
                {
                    "id": docs[q]["path"],
                    "q": q,
                    "top": top,
                    "scores": [round(v, 4) for v in values],
                    "s": round(time.perf_counter() - start, 4),
                }
            )
            run.done.add(docs[q]["path"])
    run.finish(
        {"model": args.model, "threads": THREADS, "depth": args.depth},
        all(docs[q]["path"] in run.done for q in queries),
    )


def fixed_inputs(tokenizer, count: int, length: int) -> list[str]:
    """`count` English/French/German texts of about `length` tokens of this tokenizer."""
    out = []
    for i in range(count):
        name = corpus.CORPORA[i % 3]
        docs = corpus.sample(name, "S", 0)
        text = corpus.texts(name, "S", docs)
        blob, k = "", i
        while len(tokenizer.encode(blob, add_special_tokens=False).ids) < length:
            blob += " " + text[docs[k % len(docs)]["path"]]
            k += 1
        offsets = tokenizer.encode(blob, add_special_tokens=False).offsets
        out.append(blob[: offsets[length - 1][1]])
    return out


def speed(args) -> None:
    """Throughput on inputs of a fixed token length (documents per second, one at a time)."""
    guard(args.model)
    load_start = time.perf_counter()
    kind = args.kind
    if kind in ("classify", "entities"):
        from gliner_onnx import load_classifier

        model = load_classifier(args.model)
    elif kind == "embed":
        from embed import Embedder

        model = Embedder(args.model)
    else:
        from embed import Reranker

        model = Reranker(args.model)
    load = time.perf_counter() - load_start
    tok = model.tok
    inputs = fixed_inputs(tok, args.count + 1, args.tokens)
    keys, names, _ = label_set("sirh", "type", "short")
    entity_names = list(labels()["entities"])

    def once(text: str) -> None:
        if kind == "classify":
            model.classify(text, "document_type", names, None, args.tokens)
        elif kind == "entities":
            model.entities(text, entity_names, 384, max_windows=99)
        elif kind == "embed":
            model(text, args.tokens)
        else:
            model(text, text, args.tokens)

    once(inputs[0])
    times = []
    for text in inputs[1:]:
        start = time.perf_counter()
        once(text)
        times.append(time.perf_counter() - start)
    run = Run(f"speed.{kind}.{args.model}.{args.tokens}", args.budget)
    run.add({"id": str(time.time()), "times": [round(t, 4) for t in times]})
    run.finish(
        {
            "model": args.model,
            "threads": THREADS,
            "load_s": round(load, 2),
            "docs_per_s": round(len(times) / sum(times), 3),
            "p50_s": round(float(np.median(times)), 4),
            "available_mb_before": None,
            "n": len(times),
        },
        True,
    )


def tier0(args) -> None:
    """Peak RAM with the whole chosen set loaded in one process and used once."""
    from embed import Embedder, Reranker
    from gliner_onnx import Gliner2, load_classifier

    for key in args.models:
        guard(key)
    entity_model, classifier_key, embed_key, rerank_key = args.models
    models = [Gliner2(entity_model)]
    classifier = models[0] if classifier_key == entity_model else load_classifier(classifier_key)
    embedder, reranker = Embedder(embed_key), Reranker(rerank_key)
    text = fixed_inputs(embedder.tok, 3, 1000)
    keys, names, _ = label_set("sirh", "type", "short")
    for t in text:
        models[0].entities(t, list(labels()["entities"]), 384)
        classifier.classify(t, "document_type", names, None, 512)
        embedder(t, 512)
        reranker(t, t, 512)
    run = Run("tier0." + "+".join(args.models), args.budget)
    run.add({"id": str(time.time())})
    run.finish(
        {
            "models": args.models,
            "threads": THREADS,
            "size_mb": sum(Files(k).size_mb() for k in set(args.models)),
        },
        True,
    )


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)

    def add(name, func):
        p = sub.add_parser(name)
        p.set_defaults(func=func)
        p.add_argument("--budget", type=float, default=1000)
        return p

    for name, func, tokens in (
        ("classify", classify, 384),
        ("entities", entities, 384),
        ("embed", embed, 512),
        ("rerank", rerank, 512),
    ):
        p = add(name, func)
        p.add_argument("--model", required=True)
        p.add_argument("--corpus", required=True, choices=corpus.CORPORA)
        p.add_argument("--size", default="S", choices=("S", "M"))
        p.add_argument("--n", type=int, default=0, help="sample size, 0 = all")
        p.add_argument("--tokens", type=int, default=tokens)
        if name == "classify":
            p.add_argument("--target", default="type", choices=("type", "category"))
            p.add_argument("--variant", default="short", choices=("short", "desc", "native"))
        if name == "rerank":
            p.add_argument("--first", required=True, help="embedder key, minhash5 or rapidfuzz")
            p.add_argument("--depth", type=int, default=20)
            p.add_argument("--queries", type=int, default=0)
    p = add("speed", speed)
    p.add_argument("--model", required=True)
    p.add_argument("--kind", required=True, choices=("classify", "entities", "embed", "rerank"))
    p.add_argument("--tokens", type=int, default=1000)
    p.add_argument("--count", type=int, default=20)
    p = add("tier0", tier0)
    p.add_argument("models", nargs=4, help="entities classifier embedder reranker")
    args = parser.parse_args()
    args.func(args)


if __name__ == "__main__":
    main()
