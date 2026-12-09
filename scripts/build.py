"""Check and stage an independent, runnable folder from the source tree."""
from __future__ import annotations

import hashlib
import json
import shutil
import subprocess
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
PARTS = ("intake", "lineage", "release", "ledger", "service", "web", "samples")


def check(file):
    if file.suffix == ".py":
        compile(file.read_bytes(), file.relative_to(ROOT).as_posix(), "exec")
    if file.suffix in (".js", ".mjs"):
        subprocess.run(["node", "--check", str(file)], check=True)


def main():
    out = ROOT / "dist"
    app = out / "artifact-origin"
    files = {}
    for part in PARTS:
        for file in sorted((ROOT / part).rglob("*")):
            if not file.is_file() or "__pycache__" in file.parts:
                continue
            check(file)
            files[file.relative_to(ROOT)] = file.read_bytes()
    # Syntax-check JS strictly as ESM, including on Node versions without autodetection.
    files[Path("package.json")] = (ROOT / "package.json").read_bytes()
    installed_manifest = {}
    for relative, data in files.items():
        target = app / relative
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(data)
        installed_manifest[relative.as_posix()] = hashlib.sha256(data).hexdigest()
    for file in app.rglob("*"):
        if file.is_file() and file.relative_to(app).as_posix() not in installed_manifest:
            if "__pycache__" not in file.parts and ".local" not in file.parts:
                file.unlink()
    (out / "build-files.json").write_text(
        json.dumps(installed_manifest, indent=2, sort_keys=True) + "\n",
        encoding="utf-8",
    )
    print(f"Built {len(files)} files at {app}")


if __name__ == "__main__":
    main()
