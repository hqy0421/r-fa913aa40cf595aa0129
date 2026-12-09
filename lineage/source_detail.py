from __future__ import annotations

from intake.catalog import Bundle
from intake.fields import DocumentError
from lineage.graph import ChunkGraph


def holding_modules(bundle: Bundle, source):
    records = {}
    for module in bundle.evidence.modules.values():
        references = [
            item.revision for item in module.inputs
            if item.path == source.ref.path
        ]
        exports = [
            {"name": item.name, "revision": item.source.revision}
            for item in sorted(module.exports.values(), key=lambda item: item.name)
            if item.source.path == source.ref.path
        ]
        if references or exports:
            records[module.key] = {
                "module": module.key,
                "references": sorted(references),
                "exports": exports,
                "chunks": [],
                "entries": [],
            }
    graph = ChunkGraph(bundle.manifest)
    for chunk in bundle.manifest.chunks.values():
        for module in chunk.modules:
            if module in records:
                records[module]["chunks"].append(chunk.key)
    for record in records.values():
        record["chunks"].sort()
        record["entries"] = graph.affected_entries(record["chunks"])
    return list(record for _, record in sorted(records.items()))


def describe_source(bundle: Bundle, path: str):
    source = bundle.evidence.sources.get(path)
    if source is None:
        raise DocumentError("source", "source is not registered in this build")
    modules = holding_modules(bundle, source)
    counts = {"input": 0, "export": 0, "differentRevision": 0}
    for record in modules:
        counts["input"] += len(record["references"])
        counts["export"] += len(record["exports"])
        counts["differentRevision"] += sum(
            revision != source.ref.revision for revision in record["references"]
        )
        counts["differentRevision"] += sum(
            export["revision"] != source.ref.revision for export in record["exports"]
        )
    return {
        "build": bundle.manifest.build,
        "path": path,
        "revision": source.ref.revision,
        "release": source.release,
        "owner": source.owner,
        "modules": modules,
        "entries": sorted({entry for row in modules for entry in row["entries"]}),
        "counts": counts,
    }
