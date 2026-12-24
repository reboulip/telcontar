"""When does a plan need a person's approval? (ADR-30, D-03)

The mode comes from the user's ``config.toml`` (``[approval] mode``, default ``policy``), never less
strict than the machine policy's (``core/machinepolicy.py``, applied when the file is read). A base can
ask for more with ``approval_mode`` in its ``kb.toml``, never for less: a base shared with a
colleague cannot switch the protection off. No environment variable and no tool argument is read.

- ``always``: every plan needs approval.
- ``destructive_only``: only a plan that moves, renames, archives, trashes or quarantines does.
  A plan that only makes folders, writes a new note under `.tct/notes/` or sets a category runs
  without approval.
- ``never``: no plan needs approval, for any caller (an explicit choice of the user).
- ``policy``: a plan runs without approval when every operation conforms to the policy the user
  approved (``core/conformance.py``). Without an approved policy, every plan needs approval.

In every mode except ``always``, a plan made only of the user's own decisions (validated bundle
roles, capitalisation choices) needs no other approval (ADR-40). Nor does a plan made only of renames
that follow the convention they approved, unless the machine policy sets a stricter mode (ADR-44).
"""

from __future__ import annotations

from typing import Any

from telcontar.core.conformance import Conformance
from telcontar.core.plans.model import NOTES_PREFIX, Plan
from telcontar.core.repository.base import KnowledgeBase
from telcontar.core.userconfig import STRICTNESS, UserConfig

DESTRUCTIVE_OPS = frozenset({"move", "rename", "archive", "trash", "quarantine"})


def effective_mode(config: UserConfig, kb: KnowledgeBase) -> str:
    """The mode that applies to ``kb``: the stricter of the user's and the base's. Unknown values
    in ``kb.toml`` count as ``always`` (fail closed)."""
    user = config.approval.mode
    asked = kb.settings.approval_mode
    if asked is None:
        return user
    if asked not in STRICTNESS:
        return "always"
    return asked if STRICTNESS[asked] > STRICTNESS[user] else user


def _risky(op: Any) -> bool:
    """A file a plan writes outside ``.tct/notes/`` can be a hook or a task file: ask."""
    if op.op == "write_file":
        return not op.path.replace("\\", "/").startswith(NOTES_PREFIX)
    return bool(op.op in DESTRUCTIVE_OPS)


def needs_approval(
    mode: str, plan: Plan, conformance: Conformance | None = None, *, decided: bool = False
) -> bool:
    """``decided``: every operation carries out a decision the user already took
    (``core/decided.py``), which runs without another approval in every mode except ``always``."""
    if decided and mode != "always":
        return False
    if mode == "policy":
        return conformance is None or not conformance.conforming
    if mode == "never":
        return False
    if mode == "destructive_only":
        return any(_risky(op) for op in plan.ops)
    return True
