"""The plan model: operations, lifecycle, approval transition and the plan file."""

from __future__ import annotations

from pathlib import Path

import pytest
from pydantic import ValidationError

from telcontar.core.errors import ErrorCode, TctError
from telcontar.core.plans.model import OPS, Plan, PlanState, PlanStore
from telcontar.core.repository.layout import Layout

PLAN_ID = "01M96N8W0YR1XRKQZTJPX9A535"


def new_plan() -> Plan:
    return Plan(plan_id=PLAN_ID, title="t", created_at="a", created_by="cli", updated_at="a")


def add(plan: Plan, *ops: dict) -> None:
    plan.edit(OPS.validate_python(list(ops)), at="b")


def test_every_op_kind_parses_by_its_discriminator() -> None:
    ops = OPS.validate_python(
        [
            {"op": "move", "doc": "D1", "dest_dir": "a"},
            {"op": "rename", "path": "a/b.txt", "new_name": "c.txt"},
            {"op": "mkdir", "path": "x"},
            {"op": "trash", "doc": "D1", "reason": "duplicate"},
            {"op": "quarantine", "doc": "D1", "reason": "odd"},
            {"op": "archive", "doc": "D1", "dest": "Archive"},
            {"op": "write_file", "path": "n.md", "content": "hi"},
            {"op": "set_category", "doc": "D1", "category": "Invoices"},
        ]
    )
    assert [op.op for op in ops] == [
        "move", "rename", "mkdir", "trash", "quarantine", "archive", "write_file", "set_category"
    ]  # fmt: skip


@pytest.mark.parametrize(
    "bad",
    [
        {"op": "move", "dest_dir": "a"},  # no reference
        {"op": "move", "doc": "D", "path": "p", "dest_dir": "a"},  # two references
        {"op": "delete", "doc": "D"},  # no such op
        {"op": "move", "doc": "D", "dest_dir": "a", "extra": 1},  # unknown field
        {"op": "move", "doc": "D", "dest_dir": "a", "on_collision": "overwrite"},
        {"op": "write_file", "path": "n", "content": "x" * (1024 * 1024 + 1)},
        {"op": "write_file", "path": "n", "content": "x", "mode": "overwrite"},
    ],
)
def test_a_bad_op_is_refused(bad: dict) -> None:
    with pytest.raises(ValidationError):
        OPS.validate_python([bad])


def test_adding_ops_resets_the_preview_and_the_approval() -> None:
    plan = new_plan()
    add(plan, {"op": "mkdir", "path": "x"})
    plan.mark_previewed(at="c")
    token = plan.confirm_token
    assert plan.state is PlanState.previewed and token
    plan.mark_previewed(at="d")
    assert plan.confirm_token == token  # the same revision keeps its token
    plan.approve(token, by="cli", via="cli", at="e")
    assert plan.state is PlanState.approved and plan.approval["by"] == "cli"
    add(plan, {"op": "mkdir", "path": "y"})
    assert plan.state is PlanState.draft and plan.confirm_token is None and plan.approval is None
    assert plan.revision == 3


def test_a_token_alone_never_approves_an_unpreviewed_plan() -> None:
    plan = new_plan()
    add(plan, {"op": "mkdir", "path": "x"})
    with pytest.raises(TctError) as caught:
        plan.approve("anything", by="cli", via="cli", at="c")
    assert caught.value.code == ErrorCode.plan_not_approved
    assert caught.value.data["reason"] == "not_previewed"


def test_a_stale_or_wrong_token_is_refused_and_approval_is_idempotent() -> None:
    plan = new_plan()
    add(plan, {"op": "mkdir", "path": "x"})
    plan.mark_previewed(at="c")
    with pytest.raises(TctError) as caught:
        plan.approve("wrong", by="cli", via="cli", at="d")
    assert caught.value.data["reason"] == "stale_preview" and plan.state is PlanState.previewed
    plan.approve(plan.confirm_token, by="cli", via="cli", at="d")
    plan.approve(plan.confirm_token, by="other", via="cli", at="e")  # no second approval
    assert plan.approval["by"] == "cli"


def test_an_applied_plan_cannot_change() -> None:
    plan = new_plan()
    plan.state = PlanState.applied
    with pytest.raises(TctError) as caught:
        add(plan, {"op": "mkdir", "path": "x"})
    assert caught.value.code == ErrorCode.plan_already_applied


def test_a_plan_is_limited_to_ten_thousand_ops() -> None:
    plan = new_plan()
    chunk = [{"op": "mkdir", "path": f"d{i}"} for i in range(1000)]
    for _ in range(10):
        add(plan, *chunk)
    with pytest.raises(TctError) as caught:
        add(plan, {"op": "mkdir", "path": "one-more"})
    assert caught.value.code == ErrorCode.invalid_argument


def test_the_store_round_trips_and_validates_the_id(tmp_path: Path) -> None:
    store = PlanStore(Layout(tmp_path))
    plan = new_plan()
    add(plan, {"op": "trash", "doc": "D1", "reason": "x"})
    store.save(plan)
    assert (tmp_path / ".tct/plans" / f"{PLAN_ID}.json").is_file()
    assert store.get(PLAN_ID.lower()) == plan
    for bad in ("../x", "not-a-ulid", "01M96N8W0YR1XRKQZTJPX9A536"):
        with pytest.raises(TctError) as caught:
            store.get(bad)
        assert caught.value.code == ErrorCode.plan_not_found


def test_a_newer_plan_file_is_not_supported_and_a_broken_one_is_invalid(tmp_path: Path) -> None:
    store = PlanStore(Layout(tmp_path))
    path = store.path(PLAN_ID)
    path.parent.mkdir(parents=True)
    path.write_text('{"v": 2, "future": true}')
    with pytest.raises(TctError) as newer:
        store.get(PLAN_ID)
    assert newer.value.code == ErrorCode.not_supported
    path.write_text("{not json")
    with pytest.raises(TctError) as broken:
        store.get(PLAN_ID)
    assert broken.value.code == ErrorCode.kb_invalid
