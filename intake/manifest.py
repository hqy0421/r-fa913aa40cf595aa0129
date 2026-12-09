from __future__ import annotations

from dataclasses import dataclass

from intake.fields import (
    DocumentError, count, digest, identifier, items, label, logical_path,
    mapping, schema, symbol, unique, unique_names,
)


@dataclass(frozen=True)
class Chunk:
    key: str
    file: str
    checksum: str
    size: int
    modules: tuple[str, ...]
    needs: tuple[str, ...]

    @classmethod
    def read(cls, value, location):
        row = mapping(value, location)
        modules = unique_names(row, "modules", location)
        if not modules:
            raise DocumentError(location, "chunk requires module evidence")
        return cls(
            key=identifier(row.get("id"), location),
            file=logical_path(row.get("file"), location),
            checksum=digest(row.get("sha256"), location),
            size=count(row.get("bytes"), location),
            modules=modules,
            needs=unique_names(row, "needs", location),
        )


@dataclass(frozen=True)
class Entry:
    key: str
    title: str
    chunk: str
    module: str
    surface: tuple[str, ...]

    @classmethod
    def read(cls, value, location):
        row = mapping(value, location)
        surface = unique_names(row, "surface", location, symbol)
        if not surface:
            raise DocumentError(location, "entry requires a named export")
        return cls(
            key=identifier(row.get("id"), location),
            title=label(row.get("title"), location),
            chunk=identifier(row.get("chunk"), location),
            module=identifier(row.get("module"), location),
            surface=surface,
        )


@dataclass(frozen=True)
class Manifest:
    build: str
    release: str
    title: str
    chunks: dict[str, Chunk]
    entries: dict[str, Entry]

    @classmethod
    def read(cls, row):
        schema(row, "manifest")
        chunks = items(row, "chunks", "manifest", Chunk.read)
        entries = items(row, "entries", "manifest", Entry.read)
        if not chunks or not entries:
            raise DocumentError("manifest", "at least one chunk and entry required")
        return cls(
            build=identifier(row.get("build"), "build"),
            release=identifier(row.get("release"), "release"),
            title=label(row.get("title"), "title"),
            chunks=unique(chunks, lambda chunk: chunk.key, "chunks"),
            entries=unique(entries, lambda entry: entry.key, "entries"),
        )
