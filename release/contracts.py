from __future__ import annotations

from dataclasses import dataclass

from intake.fields import (
    DocumentError, canonical, count, identifier, label, mapping, sha256,
    unique, unique_names,
)
from lineage.origin import Credit, Finding


@dataclass(frozen=True, order=True)
class Pick:
    build: str
    entry: str

    @classmethod
    def read(cls, value, location):
        row = mapping(value, location)
        return cls(
            identifier(row.get("build"), location),
            identifier(row.get("entry"), location),
        )

    def record(self):
        return {"build": self.build, "entry": self.entry}

    @property
    def key(self):
        return f"{self.build}:{self.entry}"


@dataclass(frozen=True)
class Contract:
    release: str
    title: str
    owners: frozenset[str]
    capacity: int
    sequence: int

    @classmethod
    def read(cls, value, location):
        row = mapping(value, location)
        return cls(
            release=identifier(row.get("id"), location),
            title=label(row.get("title"), location),
            owners=frozenset(unique_names(row, "owners", location)),
            capacity=count(row.get("capacity"), location),
            sequence=count(row.get("sequence"), location),
        )

    def check_credit(self, credit: Credit) -> set[Finding]:
        issues = set()
        if credit.owner not in self.owners:
            issues.add(Finding("owner-outside-contract", credit.path, credit.owner))
        if credit.release != self.release:
            issues.add(Finding("source-release", credit.path, credit.release))
        return issues

    def record(self):
        return {
            "release": self.release,
            "title": self.title,
            "owners": sorted(self.owners),
            "capacity": self.capacity,
            "sequence": self.sequence,
        }

    @property
    def stamp(self):
        return sha256(canonical(self.record()))


class Contracts:
    def __init__(self, rows):
        contracts = [
            Contract.read(row, f"releases[{index}]")
            for index, row in enumerate(rows)
        ]
        self.by_key = unique(contracts, lambda item: item.release, "releases")

    def get(self, key: str) -> Contract:
        if key not in self.by_key:
            raise DocumentError("release", f"unknown release {key}")
        return self.by_key[key]

    def list(self):
        return [
            contract.record()
            for contract in sorted(self.by_key.values(), key=lambda item: item.sequence)
        ]
