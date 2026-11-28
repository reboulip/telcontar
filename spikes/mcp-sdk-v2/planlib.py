"""Pure plan logic: derived paths, summary, checks and before/after trees. No file access."""

from collections import Counter
from pathlib import PurePosixPath
from typing import Any

# Minimum confidence per op type (specs/safety-policy.md, policy thresholds).
THRESHOLDS = {"move": 0.8, "rename": 0.7}
MAX_PATH = 260


def new_path(op: dict[str, Any]) -> str | None:
    """Return the path an op produces, or None when the file leaves the visible tree."""
    path = PurePosixPath(op["path"])
    if op["op"] == "move":
        return str(PurePosixPath(op["dest_dir"]) / path.name)
    if op["op"] == "rename":
        return str(path.with_name(op["new_name"]))
    return None


def _tree(root: str, files: list[str]) -> dict[str, Any]:
    nested: dict[str, Any] = {}
    for file in sorted(files):
        node = nested
        for part in PurePosixPath(file).parts[:-1]:
            node = node.setdefault(part, {})
        node[PurePosixPath(file).name] = None

    def build(name: str, content: dict[str, Any] | None) -> dict[str, Any]:
        if content is None:
            return {"name": name, "type": "file"}
        return {"name": name, "type": "dir", "children": [build(k, v) for k, v in content.items()]}

    return build(root, nested)


def tree_files(node: dict[str, Any], prefix: str = "") -> list[str]:
    """Flatten a tree node (the root name is not part of the paths)."""
    files: list[str] = []
    for child in node.get("children", []):
        path = f"{prefix}{child['name']}"
        if child["type"] == "file":
            files.append(path)
        else:
            files += tree_files(child, f"{path}/")
    return files


def derive(kb: str, files: list[str], ops: list[dict[str, Any]], flagged: list[str]) -> dict:
    """Compute new_path, summary, checks and trees from the file list and the ops."""
    for op in ops:
        op["new_path"] = new_path(op)
    after = set(files)
    collisions: list[str] = []
    for op in ops:
        after.discard(op["path"])
        if op["new_path"]:
            if op["new_path"] in after:
                collisions.append(op["new_path"])
            after.add(op["new_path"])

    def dirs(paths: set[str]) -> set[str]:
        return {str(d) for p in paths for d in PurePosixPath(p).parents if str(d) != "."}

    return {
        "summary": {
            "ops": len(ops),
            "by_op": dict(sorted(Counter(op["op"] for op in ops).items())),
            "deviations": sum(op["conformance"].startswith("deviation:") for op in ops),
            "below_threshold": sum(op["conformance"] == "below_threshold" for op in ops),
        },
        "ops": ops,
        "checks": {
            "collisions": sorted(set(collisions)),
            "long_paths": sorted(p for p in after if len(p) > MAX_PATH),
            "emptied_dirs": sorted(dirs(set(files)) - dirs(after)),
            "flagged_docs": sorted(op["doc_id"] for op in ops if op["doc_id"] in flagged),
        },
        "tree": {"before": _tree(kb, files), "after": _tree(kb, sorted(after))},
    }
