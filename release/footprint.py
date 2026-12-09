from __future__ import annotations

from collections import Counter
from dataclasses import dataclass, field
from itertools import combinations


@dataclass
class Size:
    members: int = 0
    bytes: int = 0

    def include(self, size):
        self.members += 1
        self.bytes += size

    def record(self):
        return {"members": self.members, "bytes": self.bytes}


@dataclass
class EntrySize:
    key: str
    direct: Size = field(default_factory=Size)
    shared: Size = field(default_factory=Size)
    teams: Counter = field(default_factory=Counter)

    def add(self, member):
        size = member["bytes"]
        if len(member["roots"]) == 1:
            self.direct.include(size)
        else:
            self.shared.include(size)
        for owner in {credit["owner"] for credit in member["credits"]}:
            self.teams[owner] += 1

    def record(self):
        return {
            "entry": self.key,
            "totalBytes": self.direct.bytes + self.shared.bytes,
            "exclusive": self.direct.record(),
            "shared": self.shared.record(),
            "responsibilities": [
                {"owner": owner, "members": count}
                for owner, count in sorted(self.teams.items())
            ],
        }


def identify(root):
    return root["build"] + ":" + root["entry"]


class EditionFootprint:
    def __init__(self, receipt):
        self.release = receipt["release"]
        self.overall = Size()
        self.shared = Size()
        self.by_entry = {identify(root): EntrySize(identify(root)) for root in receipt["selection"]}
        self.links = {}
        self.shared_paths = []
        for member in receipt["members"]:
            self.add(member)

    def add(self, member):
        size = member["bytes"]
        roots = sorted({identify(root) for root in member["roots"]})
        self.overall.include(size)
        for root in roots:
            self.by_entry[root].add(member)
        if len(roots) < 2:
            return
        self.shared.include(size)
        self.shared_paths.append({
            "path": member["path"],
            "bytes": size,
            "roots": roots,
            "owners": sorted({credit["owner"] for credit in member["credits"]}),
        })
        for first, second in combinations(roots, 2):
            self.links.setdefault((first, second), Size()).include(size)

    def record(self):
        pairs = [
            {"first": first, "second": second, **size.record()}
            for (first, second), size in sorted(
                self.links.items(), key=lambda item: (-item[1].bytes, *item[0]),
            )
        ]
        return {
            "release": self.release,
            "overall": self.overall.record(),
            "shared": self.shared.record(),
            "entries": [size.record() for _, size in sorted(self.by_entry.items())],
            "pairs": pairs,
            "paths": sorted(self.shared_paths, key=lambda item: (-item["bytes"], item["path"])),
        }
