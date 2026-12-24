"""Identifiers: ULIDs, the one source of every id in the core.

A ULID is 26 Crockford base32 characters: a 48-bit millisecond timestamp, then 80 random bits.
Ids from one process are strictly increasing, even inside one millisecond. Identifiers never
contain a path (ADR-19).
"""

from __future__ import annotations

import hashlib
import io
import re
import secrets
import threading
import time
from collections.abc import Callable
from typing import Annotated, BinaryIO, cast

from pydantic import AfterValidator

from telcontar.core.errors import ErrorCode, TctError

_ALPHABET = "0123456789ABCDEFGHJKMNPQRSTVWXYZ"
_ULID_RE = re.compile(r"^[0-7][0-9A-HJKMNP-TV-Z]{25}$")
_RANDOM_BITS = 80
_RANDOM_MAX = (1 << _RANDOM_BITS) - 1
_TIME_MAX = (1 << 48) - 1


def _system_ms() -> int:
    return time.time_ns() // 1_000_000


def _system_entropy(size: int) -> bytes:
    return secrets.token_bytes(size)


class UlidFactory:
    """A thread-safe, monotonic ULID generator with an injectable clock and entropy source."""

    def __init__(
        self,
        now_ms: Callable[[], int] = _system_ms,
        entropy: Callable[[int], bytes] = _system_entropy,
    ) -> None:
        self._now_ms = now_ms
        self._entropy = entropy
        self._lock = threading.Lock()
        self._last_ms = -1
        self._last_random = 0

    def new(self) -> str:
        with self._lock:
            ms = min(self._now_ms(), _TIME_MAX)
            if ms > self._last_ms:
                self._last_ms = ms
                self._last_random = int.from_bytes(self._entropy(10), "big")
            else:
                # Same millisecond, or the clock stepped back: keep the order.
                self._last_random += 1
                if self._last_random > _RANDOM_MAX:
                    self._last_ms += 1
                    self._last_random = 0
            return _encode((self._last_ms << _RANDOM_BITS) | self._last_random)


def _encode(value: int) -> str:
    chars = []
    for _ in range(26):
        chars.append(_ALPHABET[value & 31])
        value >>= 5
    return "".join(reversed(chars))


_default = UlidFactory()


def new_ulid() -> str:
    """A new ULID from the process-wide factory."""
    return _default.new()


def is_ulid(value: object) -> bool:
    """True for a canonical (upper-case, 26 character) ULID."""
    return isinstance(value, str) and _ULID_RE.fullmatch(value) is not None


def normalize_ulid(value: str) -> str:
    """Return the canonical form of a ULID typed in lower case, or raise ``invalid_argument``."""
    canonical = value.strip().upper()
    if not is_ulid(canonical):
        raise TctError(
            ErrorCode.invalid_argument,
            "not a valid identifier",
            "An identifier has 26 characters from 0-9 and A-Z (no I, L, O or U).",
        )
    return canonical


def ulid_timestamp_ms(ulid: str) -> int:
    """The creation time of a ULID, in milliseconds since the Unix epoch."""
    value = 0
    for char in normalize_ulid(ulid):
        value = (value << 5) | _ALPHABET.index(char)
    return value >> _RANDOM_BITS


# -- content ids and shards (AD3) ---------------------------------------------------------------

_CONTENT_ID_RE = re.compile(r"^sha256:[0-9a-f]{64}$")
_HEX_DIGEST_RE = re.compile(r"^[0-9a-f]{64}$")


def is_content_id(value: object) -> bool:
    """True for ``sha256:`` followed by 64 lower-case hex digits: the identity of a file's bytes."""
    return isinstance(value, str) and _CONTENT_ID_RE.fullmatch(value) is not None


def content_id_from_hex(hex_digest: str) -> str:
    """``sha256:<hex>`` from a 64-digit hex digest (any case). Raise ``invalid_argument`` otherwise."""
    digest = hex_digest.strip().lower()
    if not _HEX_DIGEST_RE.fullmatch(digest):
        raise TctError(ErrorCode.invalid_argument, "not a SHA-256 hex digest")
    return f"sha256:{digest}"


def hash_stream(stream: BinaryIO) -> str:
    """The SHA-256 hex digest of everything left in a binary stream (read in blocks)."""
    return hashlib.file_digest(cast(io.BufferedIOBase, stream), "sha256").hexdigest()


def shard_of(shard_key: str) -> str:
    """The two-hex-digit shard of a record: the first two digits of ``sha256(shard_key)``.

    Ids are not hex (a ULID starts with its timestamp), so the shard comes from a hash: it spreads
    records evenly over at most 256 files.
    """
    return hashlib.sha256(shard_key.encode("utf-8")).hexdigest()[:2]


# -- typed identifiers for records (AD4) --------------------------------------------------------


def _check_doc_id(value: str) -> str:
    if not is_ulid(value):
        raise ValueError("not a canonical ULID (26 upper-case characters)")
    return value


def _check_content_id(value: str) -> str:
    if not is_content_id(value):
        raise ValueError("not a content id (sha256: and 64 lower-case hex digits)")
    return value


DocId = Annotated[str, AfterValidator(_check_doc_id)]
"""A document's lineage id: a canonical ULID. Strict: lower case is rejected, not normalised."""

ContentId = Annotated[str, AfterValidator(_check_content_id)]
"""The identity of a file's bytes: ``sha256:`` and 64 lower-case hex digits."""
