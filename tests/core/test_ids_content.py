"""Content ids and shards (AD3): the identity of a file's bytes and where a record is stored."""

from __future__ import annotations

import hashlib
import io

import pytest

from telcontar.core.errors import ErrorCode, TctError
from telcontar.core.ids import content_id_from_hex, hash_stream, is_content_id, shard_of

EMPTY_SHA256 = "e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855"


def test_the_hash_of_nothing_is_the_known_vector() -> None:
    assert hash_stream(io.BytesIO(b"")) == EMPTY_SHA256


def test_hash_stream_reads_big_streams_in_blocks() -> None:
    payload = b"abc" * 2_000_000
    assert hash_stream(io.BytesIO(payload)) == hashlib.sha256(payload).hexdigest()


def test_content_id_from_hex_adds_the_prefix_and_lower_cases() -> None:
    assert content_id_from_hex(EMPTY_SHA256.upper()) == f"sha256:{EMPTY_SHA256}"
    assert is_content_id(content_id_from_hex(EMPTY_SHA256))


@pytest.mark.parametrize(
    "digest", ["", "abc", "g" * 64, EMPTY_SHA256 + "0", f"sha256:{EMPTY_SHA256}"]
)
def test_content_id_from_hex_refuses_anything_else(digest: str) -> None:
    with pytest.raises(TctError) as caught:
        content_id_from_hex(digest)
    assert caught.value.code == ErrorCode.invalid_argument


@pytest.mark.parametrize(
    "value",
    [
        f"sha256:{EMPTY_SHA256}",
        "sha256:" + "0" * 64,
    ],
)
def test_a_content_id_has_the_prefix_and_64_lower_case_hex_digits(value: str) -> None:
    assert is_content_id(value)


@pytest.mark.parametrize(
    "value",
    [EMPTY_SHA256, f"sha256:{EMPTY_SHA256.upper()}", "sha256:abc", "sha1:" + "0" * 40, "", None, 5],
)
def test_is_content_id_rejects(value: object) -> None:
    assert not is_content_id(value)


def test_shard_is_two_hex_digits_and_stable() -> None:
    assert shard_of("x") == hashlib.sha256(b"x").hexdigest()[:2]
    assert shard_of("x") == shard_of("x")
    assert len(shard_of("anything")) == 2 and int(shard_of("anything"), 16) < 256


def test_shards_spread_ids_over_many_files() -> None:
    shards = {shard_of(f"01JDXXXXXXXXXXXXXXXXXXXX{n:02d}") for n in range(400)}
    assert len(shards) > 150  # not all ULIDs of one minute land in one file
