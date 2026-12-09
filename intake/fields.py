"""Readers for the synthetic build document format."""
from __future__ import annotations

import hashlib
import json
import re
from pathlib import Path, PurePosixPath
from typing import Any, Callable, Iterable, TypeVar


class DocumentError(ValueError):
    def __init__(self, location: str, message: str):
        self.location = location
        self.detail = message
        super().__init__(f"{location}: {message}")


T = TypeVar("T")
NAME = re.compile(r"[a-z][a-z0-9-]{0,63}")
SYMBOL = re.compile(r"[A-Za-z_$][A-Za-z0-9_$]{0,127}")
HEX = re.compile(r"[a-f0-9]{64}")
COMPONENT = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]{0,95}")


def sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def canonical(value: Any) -> bytes:
    return json.dumps(
        value,
        ensure_ascii=False,
        allow_nan=False,
        sort_keys=True,
        separators=(",", ":"),
    ).encode("utf-8")


def distinct_pairs(pairs: list) -> dict:
    result = {}
    for key, value in pairs:
        if key in result:
            raise DocumentError(key, "repeated document key")
        result[key] = value
    return result


def decode_document(raw: bytes, location: str) -> dict:
    try:
        value = json.loads(raw.decode("utf-8"), object_pairs_hook=distinct_pairs)
    except (ValueError, UnicodeError) as error:
        raise DocumentError(location, str(error)) from error
    return mapping(value, location)


def mapping(value: Any, location: str) -> dict:
    if not isinstance(value, dict):
        raise DocumentError(location, "object required")
    return value


def sequence(value: Any, location: str) -> list:
    if not isinstance(value, list):
        raise DocumentError(location, "list required")
    return value


def label(value: Any, location: str) -> str:
    if not isinstance(value, str) or not value.strip():
        raise DocumentError(location, "nonempty text required")
    if len(value) > 240:
        raise DocumentError(location, "label exceeds 240 characters")
    return value


def checked(value: Any, pattern: re.Pattern, location: str) -> str:
    if not isinstance(value, str) or not pattern.fullmatch(value):
        raise DocumentError(location, f"invalid value {value!r}")
    return value


def identifier(value: Any, location: str) -> str:
    return checked(value, NAME, location)


def symbol(value: Any, location: str) -> str:
    return checked(value, SYMBOL, location)


def digest(value: Any, location: str) -> str:
    return checked(value, HEX, location)


def count(value: Any, location: str) -> int:
    if type(value) is not int or value < 0:
        raise DocumentError(location, "nonnegative integer required")
    return value


def logical_path(value: Any, location: str) -> str:
    value = label(value, location)
    parts = value.split("/")
    if any(not COMPONENT.fullmatch(part) for part in parts):
        raise DocumentError(location, "invalid logical path component")
    return PurePosixPath(*parts).as_posix()


def items(row: dict, key: str, location: str, reader: Callable) -> tuple:
    values = sequence(row.get(key), f"{location}.{key}")
    return tuple(reader(item, f"{location}.{key}[{i}]") for i, item in enumerate(values))


def unique(values: Iterable[T], key: Callable, location: str) -> dict:
    indexed = {}
    for value in values:
        identity = key(value)
        if identity in indexed:
            raise DocumentError(location, f"duplicate identity {identity}")
        indexed[identity] = value
    return indexed


def unique_names(row: dict, key: str, location: str, reader=identifier) -> tuple[str, ...]:
    values = items(row, key, location, reader)
    unique(values, lambda name: name, f"{location}.{key}")
    return values


def read_owned(root: Path, relative: str) -> bytes:
    relative = logical_path(relative, "file")
    base = root.resolve(strict=True)
    path = (base / relative).resolve()
    if not path.is_relative_to(base):
        raise DocumentError(relative, "outside the installed build")
    try:
        return path.read_bytes()
    except OSError as error:
        raise DocumentError(relative, "installed file unavailable") from error


def read_document(root: Path, relative: str) -> dict:
    return decode_document(read_owned(root, relative), relative)


def schema(row: dict, kind: str) -> None:
    if row.get("format") != f"origin/{kind}@1":
        raise DocumentError(kind, "unsupported document format")
