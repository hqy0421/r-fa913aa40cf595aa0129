from __future__ import annotations

from collections import defaultdict

from intake.catalog import Bundle
from lineage.graph import ChunkGraph
from lineage.origin import OriginReader


class BuildIndex:
    def __init__(self, bundle: Bundle):
        self.bundle = bundle
        self.graph = ChunkGraph(bundle.manifest)
        self.sources = defaultdict(set)
        self.modules = defaultdict(set)
        self.owners = defaultdict(set)
        self.attributions = {}
        reader = OriginReader(bundle)
        for chunk in bundle.manifest.chunks.values():
            result = reader.inspect(chunk)
            self.attributions[chunk.key] = result
            for module in chunk.modules:
                self.modules[module].add(chunk.key)
            for credit in result.credits:
                self.sources[credit.path].add(chunk.key)
                self.owners[credit.owner].add(chunk.key)

    def source_inventory(self) -> list[dict]:
        rows = []
        for source in self.bundle.evidence.sources.values():
            chunks = self.sources.get(source.ref.path, set())
            rows.append({
                "path": source.ref.path,
                "revision": source.ref.revision,
                "owner": source.owner,
                "release": source.release,
                "chunks": sorted(chunks),
                "entries": self.graph.affected_entries(chunks),
            })
        return sorted(rows, key=lambda row: row["path"])

    def module_inventory(self) -> list[dict]:
        rows = []
        for key, module in sorted(self.bundle.evidence.modules.items()):
            chunks = self.modules.get(key, set())
            rows.append({
                "module": key,
                "chunks": sorted(chunks),
                "exports": sorted(module.exports),
                "inputs": sorted(ref.path for ref in module.inputs),
                "entries": self.graph.affected_entries(chunks),
            })
        return rows

    def overview(self) -> dict:
        manifest = self.bundle.manifest
        shared = self.graph.usage()
        findings = set()
        for result in self.attributions.values():
            findings.update(result.problems)
        return {
            "build": manifest.build,
            "release": manifest.release,
            "title": manifest.title,
            "stamp": self.bundle.stamp,
            "chunkCount": len(manifest.chunks),
            "moduleCount": len(self.bundle.evidence.modules),
            "sourceCount": len(self.bundle.evidence.sources),
            "outputBytes": sum(len(data) for data in self.bundle.payloads.values()),
            "entries": [
                {
                    "key": entry.key,
                    "title": entry.title,
                    "root": entry.chunk,
                    "module": entry.module,
                    "surface": list(entry.surface),
                }
                for entry in manifest.entries.values()
            ],
            "owners": [
                {"owner": owner, "chunks": sorted(chunks)}
                for owner, chunks in sorted(self.owners.items())
            ],
            "usage": shared,
            "findings": [item.record() for item in sorted(findings)],
        }
