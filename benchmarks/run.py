"""``uv run python -m benchmarks.run status|tier0``: run one benchmark and write its report."""

from __future__ import annotations

import argparse
import sys


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="benchmarks.run", description=__doc__)
    parser.add_argument("name", choices=["status", "tier0"])  # scan, graph, ... join later
    parser.add_argument("rest", nargs=argparse.REMAINDER, help="options of the benchmark")
    args = parser.parse_args(argv)
    if args.name == "tier0":
        from benchmarks import tier0  # imported late: it needs the `local` extra

        return tier0.main(args.rest)
    from benchmarks import status  # imported late: it needs the test support helpers

    return status.main()


if __name__ == "__main__":
    sys.exit(main())
