from __future__ import annotations

from collections import deque
from dataclasses import dataclass

from intake.manifest import Manifest


@dataclass(frozen=True)
class Walk:
    root: str
    order: tuple[str, ...]
    parent: dict[str, str | None]
    missing: tuple[tuple[str, str], ...]

    def path(self, target: str) -> tuple[str, ...]:
        if target not in self.parent:
            return ()
        route = []
        key = target
        while key is not None:
            route.append(key)
            key = self.parent[key]
        return tuple(reversed(route))

    def describe(self, manifest: Manifest) -> list[dict]:
        records = []
        for key in self.order:
            chunk = manifest.chunks[key]
            path = self.path(key)
            records.append({
                "chunk": key,
                "file": chunk.file,
                "bytes": chunk.size,
                "depth": len(path) - 1,
                "route": list(path),
                "needs": list(chunk.needs),
            })
        return records


class ChunkGraph:
    def __init__(self, manifest: Manifest):
        self.manifest = manifest
        self.parents = {key: set() for key in manifest.chunks}
        self.roots = {}
        for entry in manifest.entries.values():
            self.roots.setdefault(entry.chunk, set()).add(entry.key)
        for chunk in manifest.chunks.values():
            for target in chunk.needs:
                self.parents.setdefault(target, set()).add(chunk.key)

    def walk(self, root: str) -> Walk:
        chunks = self.manifest.chunks
        order = []
        missing = []
        parent = {root: None}
        queue = deque([root])
        while queue:
            key = queue.popleft()
            chunk = chunks.get(key)
            if chunk is None:
                missing.append((parent[key] or key, key))
                continue
            order.append(key)
            for target in chunk.needs:
                if target not in chunks:
                    missing.append((key, target))
                elif target not in parent:
                    parent[target] = key
                    queue.append(target)
        return Walk(root, tuple(order), parent, tuple(missing))

    def affected_entries(self, chunks) -> list[str]:
        visited = set(chunks)
        pending = deque(sorted(visited))
        entries = set()
        while pending:
            key = pending.popleft()
            entries.update(self.roots.get(key, ()))
            for parent in self.parents.get(key, ()):
                if parent not in visited:
                    visited.add(parent)
                    pending.append(parent)
        return sorted(entries)

    def usage(self) -> list[dict]:
        owners = {key: [] for key in self.manifest.chunks}
        for entry in self.manifest.entries.values():
            for key in self.walk(entry.chunk).order:
                owners[key].append(entry.key)
        return [
            {
                "chunk": key,
                "entries": sorted(entries),
                "parents": sorted(self.parents[key]),
                "direct": sorted(self.roots.get(key, ())),
            }
            for key, entries in sorted(owners.items())
        ]
