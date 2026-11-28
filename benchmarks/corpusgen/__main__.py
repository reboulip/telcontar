"""``uv run python -m benchmarks.corpusgen --corpus sirh --size M``."""

from __future__ import annotations

import argparse
import time
from pathlib import Path

from benchmarks.corpusgen.cache import FIXTURES_DIR, ensure_corpus, load_ground_truth
from benchmarks.corpusgen.corpora import CORPORA


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="benchmarks.corpusgen", description=__doc__)
    parser.add_argument("--corpus", required=True, choices=sorted(CORPORA))
    parser.add_argument("--size", default="S", choices=["S", "M", "L"])
    parser.add_argument("--seed", type=int, default=42)
    parser.add_argument("--out", type=Path, help="write to <out>/<corpus>-<size>/")
    parser.add_argument("--force", action="store_true", help="rebuild even if up to date")
    parser.add_argument("--jobs", type=int, default=1, help="rendering processes")
    parser.add_argument(
        "--update-fixtures", action="store_true", help="rewrite the committed S corpus"
    )
    parser.add_argument(
        "--manifest-only", action="store_true", help="ground truth only, no files (no real hashes)"
    )
    args = parser.parse_args(argv)
    if args.size not in CORPORA[args.corpus].sizes:
        parser.error(f"{args.corpus} has sizes {', '.join(CORPORA[args.corpus].sizes)}")
    if args.update_fixtures and (args.size != "S" or args.out or args.manifest_only):
        parser.error("--update-fixtures rewrites an S corpus in place")

    started = time.monotonic()
    path = ensure_corpus(
        args.corpus,
        args.size,
        args.seed,
        root=FIXTURES_DIR if args.update_fixtures else args.out,
        force=args.force or args.update_fixtures,
        jobs=args.jobs,
        manifest_only=args.manifest_only,
    )
    documents = load_ground_truth(path)["documents"]
    megabytes = sum(d["size_bytes"] for d in documents) / 1e6
    print(
        f"{path}: {len(documents)} documents, {megabytes:.1f} MB, "
        f"{time.monotonic() - started:.1f} s"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
