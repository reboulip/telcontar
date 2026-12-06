"""``uv run python -m benchmarks.run status``: run one benchmark and write its report."""

from __future__ import annotations

import argparse
import sys


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="benchmarks.run", description=__doc__)
    parser.add_argument("name", choices=["status"])  # scan, graph, ... join as their phases land
    args = parser.parse_args(argv)
    from benchmarks import status  # imported late: it needs the test support helpers

    return {"status": status.main}[args.name]()


if __name__ == "__main__":
    sys.exit(main())
