"""``tct contradictions``: list them, and resolve one at a terminal, never with a flag that skips
the question."""

from __future__ import annotations

import asyncio
import json
from pathlib import Path
from typing import Any

import pytest
from click.testing import Result
from typer.testing import CliRunner

from telcontar.cli.commands import plan as plan_cli
from telcontar.cli.main import app
from tests.support.graph import require_engine
from tests.support.scan import build_tree

runner = CliRunner()
FRAGMENT = "sha256:" + "ab" * 32 + "#page=1"


def tct(*args: str, code: int = 0, input: str | None = None) -> Result:
    result = runner.invoke(app, list(args), input=input)
    assert result.exit_code == code, result.output
    return result


def as_json(*args: str, code: int = 0, input: str | None = None) -> Any:
    out = tct(*args, "--json", code=code, input=input).stdout
    return json.loads(out[out.index("{") :])


@pytest.fixture
def base(tmp_path: Path) -> tuple[Path, str, str, str]:
    require_engine("relate")
    root = tmp_path / "base"
    build_tree(root, 2)
    tct("init", str(root))
    tct("scan", "--kb", str(root))
    from telcontar.cli.app import make_client

    async def go() -> tuple[str, str, str]:
        async with make_client() as client:
            kb = (await client.open_kb(str(root)))["kb_id"]
            client.engine.resolve_kb(kb).records.upsert(  # type: ignore[attr-defined]
                "fragment", FRAGMENT, {"seq": 1, "locator": "page=1"}
            )
            unit = {"type": "decision", "fragment": FRAGMENT, "source": "fulltext",
                    "producer": "m", "confidence": 0.9}  # fmt: skip
            made = await client.call(
                "ku.upsert",
                {
                    "kb": kb,
                    "units": [{**unit, "statement": "Use A."}, {**unit, "statement": "Use B."}],
                },
            )
            a, b = (u["id"] for u in made["units"])
            declared = await client.call(
                "ku.upsert",
                {"kb": kb, "contradictions": [{"ku_a": a, "ku_b": b, "why": "Exclusive.",
                                               "confidence": 0.7, "producer": "m"}]},
            )  # fmt: skip
            return a, b, declared["contradictions"][0]["id"]

    a, b, cid = asyncio.run(go())
    return root, a, b, cid


def test_the_list_shows_both_statements(base: tuple[Path, str, str, str]) -> None:
    root, a, b, cid = base
    listed = as_json("contradictions", "--kb", str(root))
    assert listed["count"] == 1 and listed["items"][0]["id"] == cid
    assert {k["statement"] for k in listed["items"][0]["kus"]} == {"Use A.", "Use B."}
    assert "Use A." in tct("contradictions", "--kb", str(root)).stdout


def test_resolving_refuses_without_a_terminal(base: tuple[Path, str, str, str]) -> None:
    root, a, _, cid = base
    out = as_json("contradictions", "resolve", cid, "--winner", a, "--kb", str(root), code=3)
    assert out["error"]["data"]["reason"] == "person_needed"
    for flag in ("--yes", "-y", "--force"):
        tct("contradictions", "resolve", cid, flag, "--kb", str(root), code=2)


def test_a_person_resolves_after_answering_the_question(
    base: tuple[Path, str, str, str], monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(plan_cli, "interactive", lambda: True)
    root, a, b, cid = base
    args = ("contradictions", "resolve", cid, "--winner", a, "--justification", "A is newer.")
    declined = tct(*args, "--kb", str(root), code=3, input="n\n")
    assert "not resolved" in declined.stderr
    assert as_json("contradictions", "--kb", str(root))["count"] == 1
    both = tct(*args, "--keep-both", "--kb", str(root), code=2)  # exactly one of the two
    assert "exactly one" in both.output
    done = as_json(*args, "--kb", str(root), input="y\n")
    assert done["outcome"] == "winner" and done["winner"] == a
    assert as_json("contradictions", "--kb", str(root))["count"] == 0
    shown = as_json("contradictions", "--all", "--kb", str(root))
    assert shown["items"][0]["resolution"]["justification"] == "A is newer."
    assert {k["validity"] for k in shown["items"][0]["kus"]} == {"in_force", "replaced"}


def test_the_list_keeps_what_does_not_change_which_document_to_read(
    base: tuple[Path, str, str, str],
) -> None:
    root, _, _, cid = base
    [item] = as_json("contradictions", "--kb", str(root))["items"]
    assert item["id"] == cid and not item["matters"]  # both units come from one text
    listed = tct("contradictions", "--kb", str(root)).stdout
    assert cid in listed and "changes which document to read" not in listed
