"""One module per ``tct`` command. ``discover()`` imports them all so that they register."""

from __future__ import annotations

import importlib
import pkgutil


def discover() -> list[str]:
    """Import every command module. Idempotent."""
    names = []
    for module in pkgutil.iter_modules(__path__):
        importlib.import_module(f"{__name__}.{module.name}")
        names.append(module.name)
    return sorted(names)
