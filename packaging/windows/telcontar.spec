# PyInstaller spec for the Windows release build (also builds on Linux/macOS,
# which is how CI-free smoke tests of the freeze logic are done).
#
#   uv sync --no-default-groups --group build --extra local
#   uv run --no-sync pyinstaller --noconfirm packaging/windows/telcontar.spec
#
# Output: dist/telcontar/ (one-dir). One-dir, not one-file: one-file unpacks itself
# to %TEMP% on every start, which is slower and is what antivirus products and
# application-control policies flag most often.
#
# One console executable, ``tct``: the CLI, ``tct mcp`` for MCP hosts (stdio), ``tct app`` for the
# Start menu. The [local] extra (tier 0) ships; the dev group does not.
import os

from PyInstaller.utils.hooks import (
    collect_all,
    collect_data_files,
    collect_submodules,
    copy_metadata,
)

ROOT = os.path.abspath(os.path.join(SPECPATH, "..", ".."))  # noqa: F821 (PyInstaller global)

datas = collect_data_files("telcontar")  # profiles/*.md, schemas
binaries = []
# ``telcontar.cli.commands.discover()`` and the core command registry import modules by name.
hiddenimports = collect_submodules("telcontar")

# Third-party packages that ship data files, native models, or load plugins by
# name at runtime: static import analysis misses all of that.
collect = [
    "pypdfium2",  # the PDFium library; the readers are imported on first use, in the reader process
    "pypdfium2_raw",
    "xlrd",
    "extract_msg",
    "openpyxl",
    "onnxruntime",
    "keyring",  # backends are discovered by name
    "pydantic_ai",  # the embedded runtime: providers and models are imported by name
    "fastmcp",  # its MCP client, imported by the embedded runtime
    "rfc3987_syntax",  # its .lark grammar: jsonschema loads it when the MCP client checks a result
]
for pkg in collect:
    d, b, h = collect_all(pkg)
    datas += d
    binaries += b
    hiddenimports += h

# importlib.metadata lookups at runtime (version string, keyring entry points; the
# embedded runtime's packages read their own version, and the MCP SDK's, at import).
for dist in (
    "telcontar", "keyring",
    "pydantic-ai-slim", "genai-prices", "fastmcp-slim", "mcp", "openai",
):  # fmt: skip
    datas += copy_metadata(dist)

a = Analysis(  # noqa: F821
    [os.path.join(SPECPATH, "entry.py")],  # noqa: F821
    pathex=[ROOT],
    binaries=binaries,
    datas=datas,
    hiddenimports=hiddenimports,
    # LadybugDB, the fallback graph engine, is not shipped (Relate is the default, D-01).
    excludes=["tkinter", "pytest", "ladybug"],
)
pyz = PYZ(a.pure)  # noqa: F821

tct = EXE(  # noqa: F821
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,
    name="tct",
    console=True,
    icon=os.path.join(SPECPATH, "telcontar.ico"),  # noqa: F821 (Start menu, right-click menu, Apps)
    upx=False,  # UPX-packed binaries are a classic antivirus false-positive trigger
)

coll = COLLECT(  # noqa: F821
    tct,
    a.binaries,
    a.datas,
    upx=False,
    name="telcontar",
)
