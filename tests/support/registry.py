"""An in-memory Windows registry: what ``telcontar.core.winregistry.make_registry`` gives in tests
off Windows (the autouse fixture in ``tests/conftest.py`` installs one per test). Key names are
case-sensitive here; the real registry ignores case."""

from __future__ import annotations

from telcontar.core.winregistry import Hive, Value


class MemoryRegistry:
    def __init__(self) -> None:
        self.keys: dict[tuple[str, str], dict[str, Value]] = {}
        self.stamps: dict[tuple[str, str], int] = {}
        self.clock = 0

    def _under(self, hive: Hive, path: str) -> list[tuple[str, str]]:
        return [k for k in self.keys if k[0] == hive and (k[1] + "\\").startswith(path + "\\")]

    def get(self, hive: Hive, path: str, name: str) -> Value | None:
        return self.keys.get((hive, path), {}).get(name)

    def last_write(self, hive: Hive, path: str) -> int | None:
        return self.stamps.get((hive, path)) if (hive, path) in self.keys else None

    def set(self, hive: Hive, path: str, name: str, value: Value) -> None:
        self.clock += 1
        self.stamps[(hive, path)] = self.clock
        self.keys.setdefault((hive, path), {})[name] = value

    def subkeys(self, hive: Hive, path: str) -> list[str]:
        cut = len(path) + 1
        return sorted({p[cut:].split("\\")[0] for _, p in self._under(hive, path) if p != path})

    def values(self, hive: Hive, path: str) -> dict[str, Value]:
        return dict(self.keys.get((hive, path), {}))

    def delete_tree(self, hive: Hive, path: str) -> None:
        self.clock += 1
        for key in self._under(hive, path):
            del self.keys[key]
            self.stamps.pop(key, None)
