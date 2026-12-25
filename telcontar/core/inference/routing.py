"""Where a task runs, from the user's settings (ADR-14): the machine (``local``) or the runtime.

Routing is global and permanent: it is read from ``config.toml`` and no tool argument changes it.
A task routed ``local`` whose model cannot run here falls back to ``runtime`` with a warning, so a
missing download never stops a job. Stdlib and pydantic only.
"""

from __future__ import annotations

from typing import Literal, get_args

from pydantic import BaseModel

from telcontar.core.home import TctHome
from telcontar.core.inference import store
from telcontar.core.inference.manifest import model_for
from telcontar.core.userconfig import UserConfig

Task = Literal[
    "prequalify", "classify", "entities", "pii", "ocr", "pair_presort", "summarise", "extract_ku"
]
TASKS: tuple[str, ...] = get_args(Task)

NO_MODEL = frozenset({"pair_presort"})
"""Local tasks that need no weights (lexical similarity)."""


class Route(BaseModel):
    task: str
    where: Literal["local", "runtime"]
    model: str | None = None
    """The manifest key to run, when ``where`` is ``local`` and the task has a model."""
    warning: str | None = None
    """Set when the setting said ``local`` and this call falls back to ``runtime``."""


def route(task: Task, config: UserConfig, home: TctHome) -> Route:
    wanted = getattr(config.routing, task)
    if wanted == "runtime":
        return Route(task=task, where="runtime")
    if task in NO_MODEL:
        return Route(task=task, where="local")
    entry = model_for(task)
    if entry is None:
        return Route(
            task=task,
            where="runtime",
            warning=f"no local model exists for {task}: used the runtime",
        )
    if missing := store.extras_missing():
        reason = f"the local extra is not installed (missing: {', '.join(missing)})"
    elif store.missing_files(home, entry):
        reason = f"model {entry.key} is not installed (run `tct models pull`)"
    else:
        return Route(task=task, where="local", model=entry.key)
    return Route(
        task=task, where="runtime", warning=f"{task} routed local, {reason}: used the runtime"
    )
