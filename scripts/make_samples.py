"""Rebuild the installed synthetic catalog from the maintained sample inputs."""
from __future__ import annotations

import hashlib
import json
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1] / "samples"
INPUT = ROOT / "inputs"


def digest(data):
    return hashlib.sha256(data).hexdigest()


def save(directory, filename, value):
    directory.mkdir(parents=True, exist_ok=True)
    text = json.dumps(value, indent=2, ensure_ascii=False) + "\n"
    (directory / filename).write_text(text, encoding="utf-8", newline="\n")


def document(kind, **records):
    return {"format": f"origin/{kind}@1", **records}


def build(key, title, release, names, owners, *, incomplete=False, alternate=False):
    directory = ROOT / key
    modules = []
    sources = []
    chunks = []
    for name, export, dependencies in names:
        filename = name + ".mjs"
        sourcefile = ("annex/" if alternate and name == "map" else "") + filename
        source = (INPUT / sourcefile).read_bytes()
        payload = (f"// ArtifactOrigin exhibit collection: {release}\n".encode() + source)
        output_path = directory / "output" / "exhibit" / filename
        output_path.parent.mkdir(parents=True, exist_ok=True)
        output_path.write_bytes(payload)
        ref = {"path": "exhibit/" + sourcefile, "rev": digest(source)}
        evidence = dict(ref)
        if incomplete and name == "palette":
            evidence["rev"] = "0" * 64
        sources.append({**ref, "owner": owners[name], "release": release})
        modules.append({
            "id": name + "-module",
            "inputs": [evidence],
            "exports": [{"name": export, "source": evidence}],
        })
        chunks.append({
            "id": name,
            "file": "exhibit/" + filename,
            "sha256": digest(payload),
            "bytes": len(payload),
            "modules": [name + "-module"],
            "needs": dependencies,
        })
    entries = [
        {
            "id": name,
            "title": {"map": "展厅地图", "guide": "语音导览", "kiosk": "大厅自助台"}[name],
            "chunk": name,
            "module": name + "-module",
            "surface": [export],
        }
        for name, export, _ in names if name in ("map", "guide", "kiosk")
    ]
    save(directory, "manifest.json", document(
        "manifest", build=key, release=release, title=title, chunks=chunks, entries=entries,
    ))
    save(directory, "exports.json", document("exports", build=key, modules=modules))
    save(directory, "sources.json", document("sources", build=key, files=sources))


def main():
    names = [
        ("map", "galleryMap", ["palette", "labels"]),
        ("guide", "tourStops", ["labels"]),
        ("palette", "galleryColors", []),
        ("labels", "exhibitNames", []),
    ]
    group = {"map": "venue", "guide": "visitor", "palette": "venue", "labels": "visitor"}
    build("winter-main", "冬季展馆主构建", "winter", names, group)
    build(
        "winter-annex", "冬季展馆附馆构建", "winter",
        [names[0], names[2], names[3]], {**group, "map": "visitor"}, alternate=True,
    )
    build(
        "winter-incomplete", "冬季构建 · 缺修订证据", "winter",
        [names[0], names[2], names[3]], group, incomplete=True,
    )
    build(
        "spring-kiosk", "春季大厅自助台", "spring",
        [("kiosk", "welcome", ["labels"]), names[3]],
        {**group, "kiosk": "venue"},
    )
    listings = [
        ("winter-main", "主馆地图和导览共用展品名称块。"),
        ("winter-annex", "附馆地图在同一发布中占用同一输出位置。"),
        ("winter-incomplete", "调色模块引用了登记表中缺席的文件修订。"),
        ("spring-kiosk", "春季入口拥有独立发布合同。"),
    ]
    save(ROOT, "catalog.json", document(
        "catalog",
        builds=[{"id": key, "directory": key, "caption": caption} for key, caption in listings],
        releases=[
            {"id": "winter", "title": "冬季展馆", "owners": ["venue", "visitor"],
             "capacity": 1700, "sequence": 1},
            {"id": "spring", "title": "春季展馆", "owners": ["venue", "visitor"],
             "capacity": 1000, "sequence": 2},
        ],
    ))


if __name__ == "__main__":
    main()
