"""How much does Pydantic AI add to an install of telcontar?

Builds throwaway venvs under ``.cache/weight/``, one at a time, and sums the installed file
sizes in ``site-packages`` (no bytecode). Two baselines:

- ``core``: what a 2.x core needs anyway (MCP SDK 2.3.0, Pydantic, Typer, Rich, keyring...);
- ``current``: today's runtime dependencies of the root ``pyproject.toml`` (read only), with the
  1.x ``mcp<2`` pin replaced by ``mcp==2.3.0``.

Also resolves (without installing) the spike's dependencies for Windows and Linux, 3.12 and 3.13.
"""

import json
import shutil
import subprocess
import sys
import tomllib
from importlib.metadata import distributions
from pathlib import Path

HERE = Path(__file__).resolve().parent
CACHE = HERE / ".cache" / "weight"
ROOT_PYPROJECT = HERE.parents[1] / "pyproject.toml"
MB = 1_000_000

CORE = [
    "mcp==2.3.0",
    "pydantic",
    "pydantic-settings",
    "python-dotenv",
    "rich",
    "typer",
    "keyring",
]
AI = ["pydantic-ai-slim[openai,mcp]"]
SKILLS = ["pydantic-ai-skills"]


def run(*args: str) -> str:
    done = subprocess.run(args, capture_output=True, text=True, cwd=HERE)
    if done.returncode:
        raise RuntimeError(f"{' '.join(args)}\n{done.stderr[-2000:]}")
    return done.stdout


def current_dependencies() -> list[str]:
    project = tomllib.loads(ROOT_PYPROJECT.read_text(encoding="utf-8"))["project"]
    return [
        "mcp==2.3.0" if d.startswith("mcp>") else d.split("#")[0].strip()
        for d in project["dependencies"]
    ]


def constraints() -> Path:
    """Pin every shared package to the spike's lock, so that runs agree."""
    CACHE.mkdir(parents=True, exist_ok=True)
    path = CACHE / "constraints.txt"
    run(
        "uv",
        "export",
        "--frozen",
        "--no-hashes",
        "--no-emit-project",
        "--all-extras",
        "--all-groups",
        "--output-file",
        str(path),
    )
    return path


def size_of(files: list[Path]) -> int:
    return sum(
        f.stat().st_size for f in files if f.is_file() and not f.is_symlink() and f.suffix != ".pyc"
    )


def install(name: str, requirements: list[str], pins: Path) -> dict:
    venv = CACHE / name
    shutil.rmtree(venv, ignore_errors=True)
    run("uv", "venv", "--python", f"{sys.version_info.major}.{sys.version_info.minor}", str(venv))
    python = venv / ("Scripts/python.exe" if sys.platform == "win32" else "bin/python")
    run("uv", "pip", "install", "--python", str(python), "--constraint", str(pins), *requirements)
    site = next(venv.glob("lib/python*/site-packages"), venv / "Lib" / "site-packages")
    packages = {}
    for dist in distributions(path=[str(site)]):
        files = [Path(str(dist.locate_file(f))) for f in dist.files or []]
        packages[dist.metadata["Name"].lower()] = {
            "version": dist.version,
            "bytes": size_of([f for f in files if f.is_relative_to(site)]),
        }
    result = {"total_bytes": size_of(list(site.rglob("*"))), "packages": packages}
    shutil.rmtree(venv)
    print(f"{name:22} {result['total_bytes'] / MB:8.1f} MB  {len(packages)} packages", flush=True)
    return result


def delta(base: dict, more: dict) -> dict:
    added = {n: p for n, p in more["packages"].items() if n not in base["packages"]}
    top = sorted(added.items(), key=lambda item: -item[1]["bytes"])
    total = more["total_bytes"] - base["total_bytes"]
    return {
        "added_mb": round(total / MB, 1),
        "added_mib": round(total / 2**20, 1),
        "added_packages": len(added),
        "largest": {n: round(p["bytes"] / MB, 2) for n, p in top[:10]},
        "all_added": sorted(f"{n}=={p['version']}" for n, p in added.items()),
    }


def resolutions() -> dict[str, str]:
    out = {}
    requirements = CACHE / "spike-requirements.in"
    requirements.write_text(
        "\n".join([*AI, *SKILLS, "mcp==2.3.0", "keyring"]) + "\n", encoding="utf-8"
    )
    for platform in ("x86_64-pc-windows-msvc", "x86_64-unknown-linux-gnu"):
        for python in ("3.12", "3.13"):
            try:
                run(
                    "uv",
                    "pip",
                    "compile",
                    str(requirements),
                    "--python-platform",
                    platform,
                    "--python-version",
                    python,
                    "--only-binary",
                    ":all:",
                    "--no-header",
                    "--output-file",
                    str(CACHE / f"resolved-{platform}-{python}.txt"),
                )
                out[f"{platform} py{python}"] = "resolves, wheels only"
            except RuntimeError as exc:
                out[f"{platform} py{python}"] = str(exc)[-500:]
    return out


def main() -> None:
    pins = constraints()
    report: dict = {"python": sys.version.split()[0], "platform": sys.platform}
    for label, base_requirements in (("core", CORE), ("current", current_dependencies())):
        base = install(label, base_requirements, pins)
        ai = install(f"{label}+ai", [*base_requirements, *AI], pins)
        skills = install(f"{label}+ai+skills", [*base_requirements, *AI, *SKILLS], pins)
        report[label] = {
            "base_mb": round(base["total_bytes"] / MB, 1),
            "pydantic_ai": delta(base, ai),
            "pydantic_ai_and_skills": delta(base, skills),
        }
    report["resolution"] = resolutions()
    (HERE / ".cache" / "weight.json").write_text(
        json.dumps(report, indent=2) + "\n", encoding="utf-8"
    )
    for label in ("core", "current"):
        for key in ("pydantic_ai", "pydantic_ai_and_skills"):
            d = report[label][key]
            print(
                f"{label}: {key} adds {d['added_mb']} MB ({d['added_mib']} MiB), "
                f"{d['added_packages']} packages; largest {d['largest']}"
            )
    print(json.dumps(report["resolution"], indent=1))


if __name__ == "__main__":
    main()
