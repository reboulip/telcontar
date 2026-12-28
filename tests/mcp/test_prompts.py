"""Prompts, skills and the language of the server (AG5)."""

from __future__ import annotations

import re
from pathlib import Path

import pytest
from mcp import Client

from telcontar.core.home import TctHome
from telcontar.core.profiles import load_profile
from telcontar.core.profiles.loader import builtin_ids
from telcontar.core.profiles.model import THRESHOLDS
from telcontar.core.safety import DELIMITER_NOTICE
from telcontar.core.userconfig import update_user_config
from telcontar.mcp import prompts
from telcontar.mcp.run import LANGUAGES, resolve_language
from telcontar.mcp.strings import INSTRUCTIONS
from tests.mcp.conftest import in_memory, server_params
from tests.mcp.test_server import TOOLS, _scanned_base

IDS = {"discover", "ask", "taxonomy", "ventilate", "bundles", "capitalise", "check", "profile"}


def test_the_eight_prompts_are_written_in_three_languages() -> None:
    assert set(prompts.PROMPTS) == IDS
    for prompt_id, definition in prompts.PROMPTS.items():
        assert re.fullmatch(r"[a-z]+", prompt_id) and definition.skill.startswith("tct-")
        assert set(definition.text) == set(LANGUAGES)
        for text in definition.text.values():
            assert text.title and text.description
    assert prompts.ENABLED == {
        "check",
        "discover",
        "ask",
        "taxonomy",
        "ventilate",
        "capitalise",
        "bundles",
        "profile",
    }  # the others wait for their skill


@pytest.mark.parametrize("lang", LANGUAGES)
def test_the_check_prompt_names_only_tools_that_exist(lang: str) -> None:
    text = prompts.prompt_text("check", lang, "STATUS", "extra")
    named = set(re.findall(r"\b(?:kb|doc|plan|job|note)_[a-z_]+\b", text))
    assert named and named <= TOOLS, named - TOOLS
    assert "STATUS" in text and "extra" in text and "tct-check" in text


@pytest.mark.parametrize("lang", LANGUAGES)
def test_the_ask_prompt_names_only_tools_that_exist_and_carries_the_question(lang: str) -> None:
    text = prompts.prompt_text("ask", lang, "STATUS", "extra", "SHEET", "Who decided?")
    tools = set(re.findall(r"\b(?:kb|doc|graph)_[a-z_]+\b", text))
    assert {"graph_query", "doc_text"} <= tools <= TOOLS, tools - TOOLS
    assert "Who decided?" in text and "SHEET" in text and "tct-dialogue" in text


@pytest.mark.parametrize("lang", LANGUAGES)
def test_the_discover_prompt_names_only_tools_that_exist_and_cuts_the_sheet(lang: str) -> None:
    text = prompts.prompt_text("discover", lang, "STATUS", "extra", "S" * 5000)
    named = set(re.findall(r"\b(?:kb|doc|plan|job|note|discovery)_[a-z_]+\b", text))
    named -= {"doc_id", "doc_ids"}  # fields, not tools
    assert {"discovery_sample", "discovery_save", "doc_text"} <= named <= TOOLS, named - TOOLS
    assert "tct-discover" in text and "[cut]" in text and "S" * 4001 not in text


SKILLS = Path(prompts.__file__).parents[1] / "plugin/skills"
NOT_TOOLS = {  # parameters, error codes, resources and fields a skill names in backticks
    "plan_id", "plan_not_approved", "approval_required", "job_running", "budget_exceeded",
    "egress_blocked", "doc_id", "job_id", "worklist_id", "confirm_token", "next_cursor", "bundle_id", "run_id", "bundle_duplicate",
}  # fmt: skip


@pytest.mark.parametrize("folder", sorted(p.name for p in SKILLS.iterdir() if p.is_dir()))
def test_every_skill_is_a_file_that_names_only_tools_that_exist(folder: str) -> None:
    text = (SKILLS / folder / "SKILL.md").read_text(encoding="utf-8")
    front = text.split("---")[1]
    assert f"name: {folder}" in front and "description:" in front
    named = set(
        re.findall(
            r"`((?:kb|doc|plan|job|note|graph|ku|discovery|taxonomy|placement|policy|capitalise|bundle|contradiction|profile)_[a-z_]+|analyze|search)`",
            text,
        )
    )
    named -= NOT_TOOLS
    assert named and named <= TOOLS, named - TOOLS
    if folder == "tct-check":
        assert "tct duplicates --json" in text and "confirm_token" in text


def test_the_analysis_skill_quotes_the_untrusted_content_notice_and_its_tools() -> None:
    text = (SKILLS / "tct-analyse-document/SKILL.md").read_text(encoding="utf-8")
    flat = " ".join(text.split())
    assert " ".join(DELIMITER_NOTICE.split()) in flat
    assert {"analyze", "doc_text", "doc_set_metadata", "job_status"} <= set(
        re.findall(r"`([a-z_]+)`", text)
    )
    assert "tct://kb/profile" in text and "human" in text
    assert {"graph_query", "graph_upsert", "ku_upsert"} <= set(re.findall(r"`([a-z_]+)`", text))


def test_the_language_comes_from_the_option_then_the_base_then_the_user(
    tct_home: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    base = tmp_path / "base"
    (base / ".tct").mkdir(parents=True)
    monkeypatch.chdir(tmp_path)
    assert resolve_language(None, str(base)) == "en"
    update_user_config(TctHome(tct_home), {"language": "de"})
    assert resolve_language(None, str(base)) == "de"
    (base / ".tct/kb.toml").write_text('lang = "fr"\n', encoding="utf-8")
    assert resolve_language(None, str(base)) == "fr"
    assert resolve_language("en", str(base)) == "en"
    (base / ".tct/kb.toml").write_text('lang = "xx"\n', encoding="utf-8")  # unknown: next source
    assert resolve_language(None, str(base)) == "de"


async def test_check_and_discover_are_listed_and_check_embeds_the_status(
    daemon_home: TctHome, tmp_path: Path
) -> None:
    base = await _scanned_base(daemon_home, tmp_path)
    async with Client(in_memory(daemon_home, cwd=base)) as client:
        listed = (await client.list_prompts()).prompts
        assert [p.name for p in listed] == [
            "ask",
            "bundles",
            "capitalise",
            "check",
            "discover",
            "profile",
            "taxonomy",
            "ventilate",
        ]
        assert {p.name: p.title for p in listed}["check"] == "Health check"
        got = await client.get_prompt("check", {"instructions": "be brief"})
        text = got.messages[0].content.text
        assert "kb_duplicates" in text and "4 documents" in text and "be brief" in text
        assert "outside_plan ?" in text  # the health check's counts; "?": not checked
        health = await client.read_resource("tct://kb/check")
        assert '"nonconforming_names"' in health.contents[0].text


async def test_the_server_speaks_the_language_of_the_user_setting(
    daemon_home: TctHome, tmp_path: Path
) -> None:
    update_user_config(daemon_home, {"language": "fr"})
    base = await _scanned_base(daemon_home, tmp_path)
    async with Client(server_params(daemon_home, cwd=base)) as client:
        assert client.instructions == INSTRUCTIONS["fr"]
        listed = (await client.list_prompts()).prompts
        assert {p.title for p in listed} == {
            "Bilan de santé",
            "Découvrir la base",
            "Interroger la base",
            "Construire un plan de classement",
            "Ventiler les nouveaux fichiers",
            "Capitaliser",
            "Constituer des bundles",
            "Préparer un profil",
        }


def test_a_cut_sheet_still_closes_the_untrusted_block_before_the_question() -> None:
    from telcontar.core.safety.delimiter import UNTRUSTED_END, wrap_untrusted

    sheet = wrap_untrusted("word " * 2000)
    text = prompts.prompt_text("ask", "en", None, "", sheet, "Why?")
    assert "[cut]" in text
    assert text.index(UNTRUSTED_END) < text.index("Why?")


async def test_the_taxonomy_prompt_lists_the_folders_as_untrusted_data(
    daemon_home: TctHome, tmp_path: Path
) -> None:
    base = await _scanned_base(daemon_home, tmp_path)
    async with Client(in_memory(daemon_home, cwd=base)) as client:
        got = await client.get_prompt("taxonomy", {})
        text = got.messages[0].content.text
        assert "tct-taxonomy" in text and "placement_suggest" in text
        assert "BEGIN UNTRUSTED DOCUMENT CONTENT" in text and "docs: " in text


@pytest.mark.parametrize("name", ["bundles", "capitalise"])
def test_decided_plans_are_applied_at_once_in_skills_and_prompts(name: str) -> None:
    skill = (SKILLS / f"tct-{name}/SKILL.md").read_text(encoding="utf-8")
    assert "`approval.required` is false" in skill
    for lang, text in prompts.BODY[name].items():
        assert "approval.required" in text and "plan_apply" in text, lang
    assert "_archive/<the folder it is in>" in prompts.BODY["bundles"]["en"]


@pytest.mark.parametrize("lang", LANGUAGES)
def test_the_profile_prompt_names_tools_that_exist_and_leaves_saving_to_the_user(lang: str) -> None:
    text = prompts.prompt_text("profile", lang, "STATUS", "extra", "SHEET")
    tools = set(re.findall(r"\b(?:doc|discovery|profile)_[a-z_]+\b", text))
    assert {"profile_draft", "discovery_sample"} <= tools <= TOOLS, tools - TOOLS
    assert "SHEET" in text and "check.valid" in text and "tct-profile" in text


def tool_first(text: str) -> bool:
    """Most clients show no resource to the model (issue #94): the tool comes before the address."""
    return "tct://" not in text or -1 < text.find("kb_read") < text.find("tct://")


def test_every_text_for_a_model_names_the_tool_before_the_resource() -> None:
    texts = {f"instructions {lang}": text for lang, text in INSTRUCTIONS.items()}
    for name in prompts.ENABLED:
        for lang in LANGUAGES:
            texts[f"{name} {lang}"] = prompts.prompt_text(name, lang, None, "")
    for path in SKILLS.rglob("*.md"):
        texts[str(path)] = path.read_text(encoding="utf-8")
    assert [name for name, text in texts.items() if not tool_first(text)] == []


async def test_the_value_rule_is_asked_in_the_same_order_everywhere(daemon_home: TctHome) -> None:
    """The skill and the tool description (all that Claude Desktop sees) hold one rule, and the
    values they name mean what they say in every shipped profile (BL7)."""
    skill = (SKILLS / "tct-capitalise/SKILL.md").read_text(encoding="utf-8")
    async with Client(in_memory(daemon_home)) as client:
        listed = (await client.list_tools()).tools
    tool = next(t for t in listed if t.name == "capitalise_set")
    steps = ["0.9", "reference", "0.6", "useful", "0.35", "contextual", "0.05", "no_value"]
    for text in (skill[skill.index("1. Would") :], tool.description or ""):
        flat = " ".join(text.split())
        rule = flat[flat.index("Would someone") :]
        assert [rule.index(word) for word in steps] == sorted(rule.index(word) for word in steps)
        assert "In doubt between 2 and 3, archive" in rule and "kb_duplicates" in rule
        assert "a draft replaced since" not in flat
    named = {"reference": 0.9, "useful": 0.6, "contextual": 0.35, "no_value": 0.05}
    for profile in builtin_ids():
        said = load_profile(profile).doc.capitalisation
        floors = {**THRESHOLDS, **(said.dispositions if said else {})}
        for name, value in named.items():
            assert next((n for n in floors if value >= floors[n]), "no_value") == name, profile
