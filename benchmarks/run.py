"""``uv run python -m benchmarks.run status|tier0|ocr|graph|dialogue|ventilation|capitalisation|bundles|compare|profile``: run one benchmark, write its report."""

from __future__ import annotations

import argparse
import sys


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="benchmarks.run", description=__doc__)
    parser.add_argument(
        "name",
        choices=[
            "status",
            "tier0",
            "ocr",
            "graph",
            "dialogue",
            "ventilation",
            "capitalisation",
            "bundles",
            "compare",
            "profile",
        ],
    )
    parser.add_argument("rest", nargs=argparse.REMAINDER, help="options of the benchmark")
    args = parser.parse_args(argv)
    if args.name == "tier0":
        from benchmarks import tier0  # imported late: it needs the `local` extra

        return tier0.main(args.rest)
    if args.name == "ocr":
        from benchmarks import ocr  # imported late: it needs the `local` extra

        return ocr.main(args.rest)
    if args.name == "graph":
        from benchmarks import graph

        return graph.main(args.rest)
    if args.name == "dialogue":
        from benchmarks import dialogue

        return dialogue.main(args.rest)
    if args.name == "ventilation":
        from benchmarks import ventilation

        return ventilation.main(args.rest)
    if args.name == "capitalisation":
        from benchmarks import capitalisation

        return capitalisation.main(args.rest)
    if args.name == "bundles":
        from benchmarks import bundles

        return bundles.main(args.rest)
    if args.name == "compare":
        from benchmarks import compare

        return compare.main(args.rest)
    if args.name == "profile":
        from benchmarks import profile

        return profile.main(args.rest)
    from benchmarks import status  # imported late: it needs the test support helpers

    return status.main()


if __name__ == "__main__":
    sys.exit(main())
