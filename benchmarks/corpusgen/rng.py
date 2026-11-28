"""Seeded random streams that do not depend on the interpreter's hash seed."""

from __future__ import annotations

import hashlib
import random


def rng_for(seed: int, corpus: str, key: str) -> random.Random:
    """One independent stream per (seed, corpus, key).

    Streams are independent, so adding a document or a phenomenon never shifts the others.
    """
    digest = hashlib.sha256(f"{seed}:{corpus}:{key}".encode()).digest()
    return random.Random(int.from_bytes(digest[:16], "big"))
