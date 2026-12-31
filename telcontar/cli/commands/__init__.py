"""One module per ``tct`` command: ``discover()`` imports them all, ``module_of()`` names just one."""

from __future__ import annotations

import importlib
import pkgutil

ELSEWHERE = {"uninstall": "install"}  # every other command lives in the module of its own name


def discover() -> list[str]:
    """Import every command module. Idempotent."""
    names = []
    for module in pkgutil.iter_modules(__path__):
        importlib.import_module(f"{__name__}.{module.name}")
        names.append(module.name)
    return sorted(names)


def module_of(command: str) -> str | None:
    """The module that holds this command, or None when no module has its name."""
    name = ELSEWHERE.get(command, command.replace("-", "_"))
    return name if any(module.name == name for module in pkgutil.iter_modules(__path__)) else None
