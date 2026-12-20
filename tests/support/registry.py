"""An in-memory Windows registry: what ``telcontar.core.winregistry.make_registry`` gives in tests
off Windows (the autouse fixture in ``tests/conftest.py`` installs one per test). Key names are
case-sensitive here; the real registry ignores case."""

from __future__ import annotations

from telcontar.core.winregistry import Hive, Value


class MemoryRegistry:
    def __init__(self) -> None:
        self.keys: dict[tuple[str, str], dict[str, Value]] = {}

    def _under(self, hive: Hive, path: str) -> list[tuple[str, str]]:
        return [k for k in self.keys if k[0] == hive and (k[1] + "\\").startswith(path + "\\")]

    def get(self, hive: Hive, path: str, name: str) -> Value | None:
        return self.keys.get((hive, path), {}).get(name)

    def set(self, hive: Hive, path: str, name: str, value: Value) -> None:
        self.keys.setdefault((hive, path), {})[name] = value

    def subkeys(self, hive: Hive, path: str) -> list[str]:
        cut = len(path) + 1
        return sorted({p[cut:].split("\\")[0] for _, p in self._under(hive, path) if p != path})

    def values(self, hive: Hive, path: str) -> dict[str, Value]:
        return dict(self.keys.get((hive, path), {}))

    def delete_tree(self, hive: Hive, path: str) -> None:
        for key in self._under(hive, path):
            del self.keys[key]
