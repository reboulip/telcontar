"""The views say the engine's sentences in the user's language: the patterns still know them."""

import ast
import json
import re
from collections.abc import Iterator
from pathlib import Path

from pydantic_ai.exceptions import (
    ModelAuthenticationError,
    ModelConnectionError,
    ModelNotFoundError,
)

from telcontar.core.errors import ErrorCode
from telcontar.core.home import TctHome
from telcontar.core.inference.manifest import load_manifest
from telcontar.install.setup import discovery_estimate, model_facts

ROOT = Path(__file__).parents[2]
SHARED = ROOT / "views" / "shared"
ANSWERS = (ModelAuthenticationError, ModelNotFoundError, ModelConnectionError)
BUILT = [  # sentences put together from several pieces, or from a value of the settings
    "a first discovery reads about 1 of its 1 documents: about 1 tokens, about 1 USD at your price",
    "egress mode: allowed",
    "egress mode: local_only",
    *(f"provider 1 did not answer: {error.__name__}" for error in ANSWERS),
    "config.toml is invalid: approval.mode: 1",
    "gliner: PROBLEM 1",
    "0.92 to 0.94",
    "0.71 and 0.43",
]


def patterns() -> dict[str, re.Pattern[str]]:
    source = (SHARED / "phrases.js").read_text("utf-8")
    found = re.findall(r"^  (\w+):\s+/(\^.+\$)/,$", source, re.M)
    assert len(found) == source.count("$/,")
    return {key: re.compile(re.sub(r"\(\?<(?![=!])", "(?P<", text)) for key, text in found}


def sentences() -> Iterator[str]:
    """Every string of the package, each value it takes replaced by 1."""
    for path in (ROOT / "telcontar").rglob("*.py"):
        for node in ast.walk(ast.parse(path.read_text("utf-8"))):
            if isinstance(node, ast.JoinedStr):
                yield "".join(
                    str(getattr(part, "value", 1)) if isinstance(part, ast.Constant) else "1"
                    for part in node.values
                )
            elif isinstance(node, ast.Constant) and isinstance(node.value, str):
                yield node.value


def test_every_phrase_is_still_a_sentence_of_the_engine(tmp_path: Path) -> None:
    said = [
        text for one in sentences() for text in (one, f"1: {one}", one.replace("(1)", "(1 in 1)"))
    ]
    said += [*model_facts(TctHome(tmp_path))[0], *BUILT]
    said += [entry.quality or "" for entry in load_manifest().values()]
    assert [key for key, known in patterns().items() if not any(map(known.match, said))] == []


def test_the_setup_sentences_are_all_known(tmp_path: Path) -> None:
    lines = [*model_facts(TctHome(tmp_path))[0], discovery_estimate(120, None)]
    known = patterns().values()
    assert [line for line in lines if not any(p.match(line) for p in known)] == []


def test_every_error_code_has_its_words() -> None:
    words = json.loads((SHARED / "strings" / "common.en.json").read_text("utf-8"))
    assert [code for code in ErrorCode if f"error_{code}" not in words] == []
