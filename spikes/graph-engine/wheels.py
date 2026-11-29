"""Do binary wheels exist for Windows x64 and Linux x64, Python 3.12 and 3.13?

``uv pip compile --only-binary :all:`` resolves for a foreign platform without installing.
Wheel sizes come from PyPI; the Windows binaries' import tables show which DLLs they need.
"""

from __future__ import annotations

import hashlib
import io
import json
import struct
import subprocess
import urllib.request
import zipfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
PINS = ("ladybug==0.23.0", "duckdb==2.0.1", "networkx==3.7", "numpy", "scipy")
PLATFORMS = ("x86_64-pc-windows-msvc", "x86_64-manylinux_2_28")
PYTHONS = ("3.12", "3.13")
NATIVE = (".dll", ".pyd", ".so", ".dylib")


def pypi(name: str, version: str) -> list[dict]:
    with urllib.request.urlopen(  # noqa: S310
        f"https://pypi.org/pypi/{name}/{version}/json", timeout=60
    ) as response:
        return json.load(response)["urls"]


def pe_imports(data: bytes) -> list[str]:
    """DLL names of a Windows binary's import table: what must be found before it can load."""
    header = struct.unpack_from("<I", data, 0x3C)[0]
    sections = struct.unpack_from("<H", data, header + 6)[0]
    optional_size = struct.unpack_from("<H", data, header + 20)[0]
    optional = header + 24
    directories = optional + (112 if struct.unpack_from("<H", data, optional)[0] == 0x20B else 96)
    table = [
        struct.unpack_from("<IIII", data, optional + optional_size + 40 * i + 8)
        for i in range(sections)
    ]

    def offset(address: int) -> int:
        for virtual_size, start, raw_size, raw in table:
            if start <= address < start + max(virtual_size, raw_size):
                return raw + address - start
        raise ValueError(f"address {address} is in no section")

    cursor = offset(struct.unpack_from("<I", data, directories + 8)[0])
    names = []
    while name := struct.unpack_from("<I", data, cursor + 12)[0]:
        start = offset(name)
        names.append(data[start : data.index(b"\0", start)].decode())
        cursor += 20
    return [n for n in names if not n.lower().startswith("api-ms-")]


def windows_extensions() -> dict:
    out = {}
    for name in ("fts", "algo", "vector"):
        url = f"https://extension.ladybugdb.com/v0.23.0/win_amd64/{name}/lib{name}.lbug_extension"
        # The server refuses Python's default User-Agent.
        request = urllib.request.Request(url, headers={"User-Agent": "poc-graph-engine"})
        with urllib.request.urlopen(request, timeout=300) as response:  # noqa: S310
            data = response.read()
        out[name] = {
            "bytes": len(data),
            "sha256": hashlib.sha256(data).hexdigest(),
            "load_time_imports": pe_imports(data),
        }
    return out


def main() -> None:
    result: dict = {"resolution": {}, "wheels": {}}
    for platform in PLATFORMS:
        for python in PYTHONS:
            run = subprocess.run(
                [
                    "uv",
                    "pip",
                    "compile",
                    "-",
                    "--only-binary",
                    ":all:",
                    "--no-header",
                    "--no-annotate",
                    "--python-platform",
                    platform,
                    "--python-version",
                    python,
                ],
                input="\n".join(PINS),
                capture_output=True,
                text=True,
                check=False,
            )
            result["resolution"][f"{platform} py{python}"] = (
                run.stdout.split() if run.returncode == 0 else run.stderr[-400:]
            )
    for name, version in (("ladybug", "0.23.0"), ("duckdb", "2.0.1")):
        for item in pypi(name, version):
            file = item["filename"]
            if not any(tag in file for tag in ("cp312", "cp313")) or "arm" in file:
                continue
            if "win_amd64" not in file and not ("manylinux" in file and "x86_64" in file):
                continue
            if "musllinux" in file:
                continue
            entry: dict = {"download_bytes": item["size"], "sha256": item["digests"]["sha256"]}
            if "cp312" in file:
                with urllib.request.urlopen(item["url"], timeout=300) as response:  # noqa: S310
                    archive = zipfile.ZipFile(io.BytesIO(response.read()))
                entry["unpacked_bytes"] = sum(i.file_size for i in archive.infolist())
                if "win_amd64" in file:
                    entry["load_time_imports"] = {
                        i.filename: pe_imports(archive.read(i.filename))
                        for i in archive.infolist()
                        if i.filename.endswith(".pyd")
                    }
                entry["native_files"] = [
                    i.filename for i in archive.infolist() if i.filename.endswith(NATIVE)
                ]
            result["wheels"][file] = entry
    result["ladybug_windows_extensions"] = windows_extensions()
    out = HERE / "results" / "wheels.json"
    out.parent.mkdir(exist_ok=True)
    out.write_text(json.dumps(result, indent=1) + "\n", encoding="utf-8")
    print(json.dumps(result, indent=1))


if __name__ == "__main__":
    main()
