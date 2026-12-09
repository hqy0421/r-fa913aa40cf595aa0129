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


#: Output/evidence description of the map dependency closure shared by the
#: main-hall candidate builds.  ``input`` is the maintained source module
#: under samples/inputs; ``source_path`` is the logical source path recorded
#: in the build evidence (it may differ from the output file name).
MAP_CLOSURE_SPECS = {
    "map": ("exhibit/map.mjs", "galleryMap"),
    "palette": ("exhibit/palette.mjs", "galleryColors"),
    "labels": ("exhibit/labels.mjs", "exhibitNames"),
}


def map_candidate(key, title, *, map_input, map_source_path, map_owner,
                  palette_input, palette_source_path, palette_owner,
                  labels_input="labels.mjs", labels_source_path="exhibit/labels.mjs",
                  labels_owner="visitor", include=("map", "palette", "labels"),
                  map_needs=("palette", "labels"), release="winter"):
    """Generate one independent main-hall map candidate build.

    ``include`` selects which dependency chunks are installed.  Omitting a
    chunk that ``map_needs`` references produces a specific missing-chunk
    finding, used for the "different entry dependencies" pair scenario.
    """
    directory = ROOT / key
    input_specs = {
        "map": (map_input, map_source_path, map_owner),
        "palette": (palette_input, palette_source_path, palette_owner),
        "labels": (labels_input, labels_source_path, labels_owner),
    }
    modules = []
    sources = []
    chunks = []
    for name in include:
        output_file, export_name = MAP_CLOSURE_SPECS[name]
        input_rel, source_path, owner = input_specs[name]
        source = (INPUT / input_rel).read_bytes()
        payload = (f"// ArtifactOrigin exhibit collection: {release}\n".encode() + source)
        output_path = directory / "output" / output_file
        output_path.parent.mkdir(parents=True, exist_ok=True)
        output_path.write_bytes(payload)
        ref = {"path": source_path, "rev": digest(source)}
        sources.append({**ref, "owner": owner, "release": release})
        module_id = name + "-module"
        modules.append({
            "id": module_id,
            "inputs": [dict(ref)],
            "exports": [{"name": export_name, "source": dict(ref)}],
        })
        chunks.append({
            "id": name,
            "file": output_file,
            "sha256": digest(payload),
            "bytes": len(payload),
            "modules": [module_id],
            "needs": list(map_needs) if name == "map" else [],
        })
    entries = []
    if "map" in include:
        entries.append({
            "id": "map",
            "title": "展厅地图",
            "chunk": "map",
            "module": "map-module",
            "surface": ["galleryMap"],
        })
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
    # 主馆同一次冬季发布为地图生成的两份独立候选构建（甲/乙），证据齐全
    # 但包体内容与来源不一致；另有甲的同证据副本用于“一致”分支。
    alpha = dict(
        map_input="candidates/alpha-map.mjs",
        map_source_path="exhibit/candidates/alpha-map.mjs",
        map_owner="venue",
        palette_input="candidates/alpha-palette.mjs",
        palette_source_path="exhibit/candidates/alpha-palette.mjs",
        palette_owner="venue",
    )
    beta = dict(
        map_input="candidates/beta-map.mjs",
        map_source_path="exhibit/candidates/beta-map.mjs",
        map_owner="visitor",
        palette_input="candidates/beta-palette.mjs",
        palette_source_path="exhibit/candidates/beta-palette.mjs",
        palette_owner="visitor",
    )
    map_candidate("winter-cand-alpha", "冬季主馆地图候选 · 甲（证据齐全）", **alpha)
    map_candidate("winter-cand-beta", "冬季主馆地图候选 · 乙（来源不同）", **beta)
    map_candidate(
        "winter-cand-alpha-twin", "冬季主馆地图候选 · 甲同证据副本", **alpha,
    )
    # 两份候选各自缺少不同的入口依赖块：不能跨候选拼成可发布包。
    map_candidate(
        "winter-cand-gap-palette", "冬季主馆地图候选 · 缺调色依赖",
        **alpha, include=("map", "labels"),
    )
    map_candidate(
        "winter-cand-gap-labels", "冬季主馆地图候选 · 缺名称依赖",
        **beta, include=("map", "palette"),
    )
    listings = [
        ("winter-main", "主馆地图和导览共用展品名称块。"),
        ("winter-annex", "附馆地图在同一发布中占用同一输出位置。"),
        ("winter-incomplete", "调色模块引用了登记表中缺席的文件修订。"),
        ("spring-kiosk", "春季入口拥有独立发布合同。"),
        ("winter-cand-alpha", "主馆同次发布的地图候选甲：证据齐全，独立封包。"),
        ("winter-cand-beta", "主馆同次发布的地图候选乙：证据齐全，但内容与来源和甲不一致。"),
        ("winter-cand-alpha-twin", "候选甲的同内容同来源副本，用于一致候选的自动择定。"),
        ("winter-cand-gap-palette", "候选缺少调色入口依赖块，不能独立封包。"),
        ("winter-cand-gap-labels", "候选缺少展品名称入口依赖块，与另一候选缺失项不同。"),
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
