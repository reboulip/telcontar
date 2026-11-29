"""Download the pinned model files into .cache/hf and verify their SHA-256.

Only huggingface.co, no token, no mirror. Files without a recorded hash (small git blobs)
are hashed after download and the hash is printed in .cache/hf/hashes.json.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import shutil
import tomllib
import urllib.request
from pathlib import Path

HERE = Path(__file__).resolve().parent
CACHE = HERE / ".cache" / "hf"


def load_models() -> dict[str, dict]:
    data = tomllib.loads((HERE / "models.toml").read_text(encoding="utf-8"))
    return {m["key"]: m for m in data["model"]}


def model_path(model: dict, rel: str) -> Path:
    return CACHE / model["repo"].replace("/", "--") / model["revision"][:12] / rel


def sha256_of(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as fh:
        while chunk := fh.read(1 << 20):
            h.update(chunk)
    return h.hexdigest()


def fetch_file(model: dict, entry: dict, hashes: dict) -> None:
    target = model_path(model, entry["path"])
    if target.exists() and target.stat().st_size == entry["size"]:
        return
    target.parent.mkdir(parents=True, exist_ok=True)
    free = shutil.disk_usage(target.parent).free
    if free < entry["size"] + 2_000_000_000:
        raise SystemExit(f"not enough disk for {entry['path']} ({free / 1e9:.1f} GB free)")
    url = f"https://huggingface.co/{model['repo']}/resolve/{model['revision']}/{entry['path']}"
    part = target.with_name(target.name + ".part")
    request = urllib.request.Request(url, headers={"User-Agent": "poc-client"})
    with urllib.request.urlopen(request, timeout=120) as response, part.open("wb") as fh:
        shutil.copyfileobj(response, fh, 1 << 20)
    digest = sha256_of(part)
    if entry["sha256"] and digest != entry["sha256"]:
        part.unlink()
        raise SystemExit(f"hash mismatch for {model['repo']}/{entry['path']}")
    part.replace(target)
    hashes[f"{model['repo']}/{entry['path']}"] = digest


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("keys", nargs="*", help="model keys (default: all)")
    parser.add_argument("--delete", action="store_true", help="delete the files of these keys")
    args = parser.parse_args()
    models = load_models()
    CACHE.mkdir(parents=True, exist_ok=True)
    record = CACHE / "hashes.json"
    hashes = json.loads(record.read_text()) if record.exists() else {}
    for key in args.keys or list(models):
        model = models[key]
        for entry in model["files"]:
            if args.delete:
                if entry["path"] != "tokenizer.json":
                    model_path(model, entry["path"]).unlink(missing_ok=True)
                continue
            fetch_file(model, entry, hashes)
        print(("deleted " if args.delete else "ready ") + key, flush=True)
    record.write_text(json.dumps(hashes, indent=2) + "\n")


if __name__ == "__main__":
    main()
