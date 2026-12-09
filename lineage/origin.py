from __future__ import annotations

from dataclasses import dataclass, field

from intake.catalog import Bundle
from intake.evidence import SourceRef
from intake.fields import sha256
from intake.manifest import Chunk
from lineage.graph import ChunkGraph


@dataclass(frozen=True, order=True)
class Finding:
    code: str
    subject: str
    detail: str

    def record(self):
        return {
            "code": self.code,
            "subject": self.subject,
            "detail": self.detail,
        }


@dataclass(frozen=True, order=True)
class Credit:
    module: str
    path: str
    revision: str
    owner: str
    release: str

    def record(self):
        return {
            "module": self.module,
            "path": self.path,
            "revision": self.revision,
            "owner": self.owner,
            "release": self.release,
        }


@dataclass
class Attribution:
    chunk: str
    credits: set[Credit] = field(default_factory=set)
    problems: set[Finding] = field(default_factory=set)
    exports: list[dict] = field(default_factory=list)

    def record(self):
        return {
            "chunk": self.chunk,
            "credits": [item.record() for item in sorted(self.credits)],
            "findings": [item.record() for item in sorted(self.problems)],
            "exports": list(self.exports),
        }


class OriginReader:
    def __init__(self, bundle: Bundle):
        self.bundle = bundle

    def resolve(self, module: str, ref: SourceRef, result: Attribution):
        source = self.bundle.evidence.sources.get(ref.path)
        subject = f"{module}/{ref.path}"
        if source is None:
            result.problems.add(Finding("unknown-source", subject, ref.revision))
            return
        if source.ref.revision != ref.revision:
            result.problems.add(Finding("source-revision", subject, ref.revision))
            return
        result.credits.add(Credit(
            module=module,
            path=source.ref.path,
            revision=source.ref.revision,
            owner=source.owner,
            release=source.release,
        ))

    def inspect(self, chunk: Chunk) -> Attribution:
        result = Attribution(chunk.key)
        payload = self.bundle.payloads.get(chunk.file)
        if payload is None:
            result.problems.add(Finding("missing-output", chunk.key, chunk.file))
        else:
            if len(payload) != chunk.size:
                result.problems.add(Finding("output-size", chunk.file, str(len(payload))))
            actual = sha256(payload)
            if actual != chunk.checksum:
                result.problems.add(Finding("output-digest", chunk.file, actual))
        for key in chunk.modules:
            module = self.bundle.evidence.modules.get(key)
            if module is None:
                result.problems.add(Finding("unknown-module", chunk.key, key))
                continue
            refs = set(module.inputs)
            if not refs:
                result.problems.add(Finding("no-inputs", key, chunk.key))
            for ref in module.inputs:
                self.resolve(key, ref, result)
            for name, export in sorted(module.exports.items()):
                if export.source not in refs:
                    result.problems.add(Finding("unlisted-input", key, name))
                result.exports.append({
                    "module": key,
                    "name": name,
                    "path": export.source.path,
                    "revision": export.source.revision,
                })
        return result


@dataclass
class Trace:
    entry: str
    graph: list[dict]
    chunks: dict[str, Attribution]
    problems: set[Finding]

    def record(self) -> dict:
        owners = set()
        sources = set()
        for result in self.chunks.values():
            for credit in result.credits:
                owners.add(credit.owner)
                sources.add((credit.path, credit.revision))
        return {
            "entry": self.entry,
            "graph": self.graph,
            "chunks": [value.record() for value in self.chunks.values()],
            "findings": [item.record() for item in sorted(self.problems)],
            "owners": sorted(owners),
            "sourceCount": len(sources),
        }


def trace_entry(bundle: Bundle, key: str) -> Trace:
    manifest = bundle.manifest
    entry = manifest.entries[key]
    walk = ChunkGraph(manifest).walk(entry.chunk)
    chunks = {}
    problems = set()
    for origin, target in walk.missing:
        problems.add(Finding("missing-chunk", origin, target))
    reader = OriginReader(bundle)
    for chunk_key in walk.order:
        result = reader.inspect(manifest.chunks[chunk_key])
        chunks[chunk_key] = result
        problems.update(result.problems)
    root = manifest.chunks.get(entry.chunk)
    module = bundle.evidence.modules.get(entry.module)
    if root is None or entry.module not in root.modules or module is None:
        problems.add(Finding("entry-module", key, entry.module))
    else:
        for name in entry.surface:
            if name not in module.exports:
                problems.add(Finding("missing-export", entry.module, name))
    return Trace(key, walk.describe(manifest), chunks, problems)
