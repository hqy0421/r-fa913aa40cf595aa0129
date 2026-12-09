from __future__ import annotations

import sqlite3
from contextlib import contextmanager
from pathlib import Path


SCHEMA = """
CREATE TABLE IF NOT EXISTS baskets (
    release TEXT PRIMARY KEY,
    revision INTEGER NOT NULL CHECK (revision >= 0),
    selection TEXT NOT NULL,
    candidates TEXT
);
CREATE TABLE IF NOT EXISTS editions (
    release TEXT NOT NULL,
    edition INTEGER NOT NULL CHECK (edition > 0),
    revision INTEGER NOT NULL,
    created TEXT NOT NULL,
    stamp TEXT NOT NULL,
    checksum TEXT NOT NULL,
    receipt TEXT NOT NULL,
    body BLOB NOT NULL,
    PRIMARY KEY (release, edition),
    UNIQUE (release, revision)
);
CREATE TABLE IF NOT EXISTS members (
    release TEXT NOT NULL,
    edition INTEGER NOT NULL,
    path TEXT NOT NULL,
    producer TEXT NOT NULL,
    chunk TEXT NOT NULL,
    size INTEGER NOT NULL,
    checksum TEXT NOT NULL,
    PRIMARY KEY (release, edition, path),
    FOREIGN KEY (release, edition) REFERENCES editions(release, edition)
);
CREATE TABLE IF NOT EXISTS credits (
    release TEXT NOT NULL,
    edition INTEGER NOT NULL,
    member TEXT NOT NULL,
    module TEXT NOT NULL,
    source TEXT NOT NULL,
    revision TEXT NOT NULL,
    owner TEXT NOT NULL,
    source_release TEXT NOT NULL,
    PRIMARY KEY (release, edition, member, module, source, revision),
    FOREIGN KEY (release, edition, member) REFERENCES members(release, edition, path)
);
CREATE INDEX IF NOT EXISTS source_usage ON credits (source, revision, release);
CREATE INDEX IF NOT EXISTS owner_usage ON credits (release, owner, edition);
"""


class StoreConflict(ValueError):
    def __init__(self, release, actual, message):
        self.release = release
        self.actual = actual
        super().__init__(message)


class NotSealed(LookupError):
    def __init__(self, release, edition):
        self.release = release
        self.edition = edition
        super().__init__(f"{release} has no edition {edition}")


class Database:
    def __init__(self, path: Path):
        self.path = path.resolve()
        self.path.parent.mkdir(exist_ok=True, parents=True)
        with self.connection() as connection:
            version = connection.execute("PRAGMA user_version").fetchone()[0]
            if version not in (0, 1, 2):
                raise ValueError(f"unsupported ledger version {version}")
            connection.executescript(SCHEMA)
            columns = {row["name"] for row in connection.execute("PRAGMA table_info(baskets)")}
            if "candidates" not in columns:
                # Ledger v1 stored only the flat selection; candidate pairs
                # are an optional ordered column added in ledger v2.
                connection.execute("ALTER TABLE baskets ADD COLUMN candidates TEXT")
            connection.execute("PRAGMA user_version = 2")

    @contextmanager
    def connection(self):
        connection = sqlite3.connect(
            self.path,
            isolation_level=None,
            timeout=5,
        )
        try:
            connection.row_factory = sqlite3.Row
            connection.execute("PRAGMA foreign_keys = ON")
            yield connection
        finally:
            connection.close()

    @contextmanager
    def transaction(self):
        with self.connection() as connection:
            connection.execute("BEGIN IMMEDIATE")
            try:
                yield connection
            except BaseException:
                connection.rollback()
                raise
            else:
                connection.commit()
