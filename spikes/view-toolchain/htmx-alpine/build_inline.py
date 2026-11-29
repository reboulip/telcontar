"""Assemble the no-build variant into one HTML file. Standard library only: no Node.

Vendored libraries are downloaded from the npm registry into ../.cache/vendor (not committed)
and refused when their sha256 differs from vendor.json.
"""

import hashlib
import io
import json
import re
import tarfile
import urllib.request
from pathlib import Path

HERE = Path(__file__).resolve().parent
SHARED = HERE.parent / "shared"
CACHE = HERE.parent / ".cache" / "vendor"
OUT = HERE / "dist" / "index.html"


def vendored(name: str, spec: dict[str, str]) -> str:
    path = CACHE / f"{name}.js"
    if not path.exists():
        with urllib.request.urlopen(spec["tarball"], timeout=60) as response:
            data = response.read()
        with tarfile.open(fileobj=io.BytesIO(data), mode="r:gz") as archive:
            member = archive.extractfile(spec["member"])
            assert member is not None, spec["member"]
            CACHE.mkdir(parents=True, exist_ok=True)
            path.write_bytes(member.read())
    content = path.read_bytes()
    digest = hashlib.sha256(content).hexdigest()
    if digest != spec["sha256"]:
        raise SystemExit(f"{name}: sha256 {digest} does not match vendor.json")
    return content.decode("utf-8")


def as_global(source: str) -> str:
    """Turn the SDK's final `export{...}` into one global, inside its own scope."""
    match = re.search(r"export\s*\{([^}]*)\};?\s*$", source)
    assert match, "no trailing export statement"
    app = re.search(r"([\w$]+) as App(?![\w$])", match.group(1))
    assert app, "App is not exported"
    body = source[: match.start()]
    return f'(()=>{{"use strict";{body};window.TctExtApps={{App:{app.group(1)}}};}})();'


def classic(path: Path) -> str:
    source = path.read_text(encoding="utf-8")
    assert not re.search(r"^import ", source, re.M), f"{path.name} must not import"
    return re.sub(r"^export ", "", source, flags=re.M)


def script(source: str) -> str:
    return "<script>\n" + source.replace("</script", "<\\/script") + "\n</script>"


def main() -> None:
    specs = json.loads((HERE / "vendor.json").read_text(encoding="utf-8"))
    libs = {name: vendored(name, spec) for name, spec in specs.items()}
    own = "".join(
        classic(path) for path in (SHARED / "adapter.js", SHARED / "tree.js", HERE / "view.js")
    )
    scripts = [
        script(libs["htmx"]),
        script(as_global(libs["ext-apps"])),
        script(f'(() => {{\n"use strict";\n{own}}})();'),
        script(libs["alpine-csp"]),  # last: it starts as soon as it is evaluated
    ]
    page = (HERE / "index.html").read_text(encoding="utf-8")
    page = page.replace("/*inline:css*/", (SHARED / "view.css").read_text(encoding="utf-8"))
    page = page.replace("<!--inline:scripts-->", "\n".join(scripts))
    OUT.parent.mkdir(exist_ok=True)
    OUT.write_text(page, encoding="utf-8", newline="\n")
    print(f"{OUT} {OUT.stat().st_size} bytes")


if __name__ == "__main__":
    main()
