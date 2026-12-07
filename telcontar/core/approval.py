"""When does a plan need a person's approval? (ADR-30, D-03)

The mode comes from the user's ``config.toml`` (``[approval] mode``, default ``always``). A base can
ask for more with ``approval_mode`` in its ``kb.toml``, never for less: a base shared with a
colleague cannot switch the protection off. No environment variable and no tool argument is read.

- ``always``: every plan needs approval.
- ``destructive_only``: only a plan that moves, renames, archives, trashes or quarantines does.
  A plan that only makes folders, writes a new note under `.tct/notes/` or sets a category runs
  without approval.
- ``never``: no plan needs approval, for any caller (an explicit choice of the user).
- ``policy``: reserved for Phase 35. Until then it behaves as ``always``.
"""

from __future__ import annotations

from typing import Any

from telcontar.core.plans.model import NOTES_PREFIX, Plan
from telcontar.core.repository.base import KnowledgeBase
from telcontar.core.userconfig import UserConfig

STRICTNESS = {"always": 2, "policy": 2, "destructive_only": 1, "never": 0}
DESTRUCTIVE_OPS = frozenset({"move", "rename", "archive", "trash", "quarantine"})


def effective_mode(config: UserConfig, kb: KnowledgeBase) -> str:
    """The mode that applies to ``kb``: the stricter of the user's and the base's. Unknown values
    in ``kb.toml`` count as ``always`` (fail closed)."""
    user = "always" if config.approval.mode == "policy" else config.approval.mode
    asked = kb.settings.approval_mode
    if asked is None:
        return user
    asked = "always" if asked == "policy" else asked
    if asked not in STRICTNESS:
        return "always"
    return asked if STRICTNESS[asked] > STRICTNESS[user] else user


def _risky(op: Any) -> bool:
    """A file a plan writes outside ``.tct/notes/`` can be a hook or a task file: ask."""
    if op.op == "write_file":
        return not op.path.replace("\\", "/").startswith(NOTES_PREFIX)
    return bool(op.op in DESTRUCTIVE_OPS)


def needs_approval(mode: str, plan: Plan) -> bool:
    if mode == "never":
        return False
    if mode == "destructive_only":
        return any(_risky(op) for op in plan.ops)
    return True
