"""``taxonomy_save`` over MCP: a draft is free, a validation asks the user."""

from __future__ import annotations

import json
from pathlib import Path

from mcp import Client

from telcontar.core.home import TctHome
from tests.mcp.conftest import server_params
from tests.mcp.test_approval import Form, accept
from tests.mcp.test_server import _scanned_base

BODY = {"categories": [{"id": "docs", "name": "Documents"}]}


async def test_a_draft_needs_no_form_and_a_validation_needs_an_accepted_one(
    daemon_home: TctHome, tmp_path: Path
) -> None:
    base = await _scanned_base(daemon_home, tmp_path)
    async with Client(server_params(daemon_home, cwd=base)) as client:  # no form at all
        saved = await client.call_tool("taxonomy_save", {"taxonomy": BODY})
        assert not saved.is_error and saved.structured_content["status"] == "draft"
        refused = await client.call_tool("taxonomy_save", {"status": "validated"})
        assert refused.is_error and refused.structured_content["code"] == "approval_required"

    form = Form(accept())
    async with Client(server_params(daemon_home, cwd=base), elicitation_callback=form) as client:
        done = await client.call_tool("taxonomy_save", {"status": "validated", "reason": "ok"})
        assert not done.is_error and done.structured_content["status"] == "validated"
        assert len(form.questions) == 1
        # the form names what is validated, even when the call carries no body
        assert "Documents" in form.questions[0].message
        read = await client.read_resource("tct://kb/taxonomy")
        assert json.loads(read.contents[0].text)["version"] == 1
