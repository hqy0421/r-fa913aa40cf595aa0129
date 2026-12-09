from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

from intake.evidence import Evidence
from intake.fields import (
    DocumentError, canonical, identifier, items, label, mapping, read_document,
    read_owned, schema, sha256, unique,
)
from intake.manifest import Manifest


@dataclass(frozen=True)
class Listing:
    key: str
    directory: str
    caption: str

    @classmethod
    def read(cls, value, location):
        row = mapping(value, location)
        return cls(
            key=identifier(row.get("id"), location),
            directory=identifier(row.get("directory"), location),
            caption=label(row.get("caption"), location),
        )


@dataclass(frozen=True)
class Bundle:
    manifest: Manifest
    evidence: Evidence
    payloads: dict[str, bytes]
    missing: dict[str, str]
    stamp: str

    @classmethod
    def open(cls, directory: Path, key: str):
        raw = read_document(directory, "manifest.json")
        manifest = Manifest.read(raw)
        if manifest.build != key:
            raise DocumentError(key, "manifest does not match catalog identity")
        exports = read_document(directory, "exports.json")
        sources = read_document(directory, "sources.json")
        evidence = Evidence.read(key, exports, sources)
        payloads = {}
        missing = {}
        for chunk in manifest.chunks.values():
            if chunk.file in payloads or chunk.file in missing:
                continue
            try:
                payloads[chunk.file] = read_owned(directory, "output/" + chunk.file)
            except DocumentError as error:
                missing[chunk.file] = error.detail
        stamp = sha256(canonical({
            "manifest": raw,
            "exports": exports,
            "sources": sources,
            "payloads": {name: sha256(data) for name, data in payloads.items()},
            "missing": sorted(missing),
        }))
        return cls(manifest, evidence, payloads, missing, stamp)


class Catalog:
    def __init__(self, root: Path):
        self.root = root.resolve(strict=True)
        data = read_document(self.root, "catalog.json")
        schema(data, "catalog")
        records = items(data, "builds", "catalog", Listing.read)
        self.listings = unique(records, lambda item: item.key, "catalog")
        self.releases = tuple(data.get("releases", []))
        if not self.listings or not self.releases:
            raise DocumentError("catalog", "empty catalog")

    def open_build(self, key: str) -> Bundle:
        listing = self.listings.get(key)
        if listing is None:
            raise DocumentError(key, "unknown installed build")
        directory = (self.root / listing.directory).resolve()
        if not directory.is_relative_to(self.root):
            raise DocumentError(key, "build directory outside catalog")
        return Bundle.open(directory, key)

    def snapshot(self, keys) -> dict[str, Bundle]:
        bundles = {}
        for key in sorted(set(keys)):
            bundles[key] = self.open_build(key)
        return bundles
