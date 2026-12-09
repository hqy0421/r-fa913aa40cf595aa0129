from __future__ import annotations

import json
from dataclasses import dataclass

from intake.fields import canonical
from ledger.database import Database, StoreConflict
from release.contracts import Pick


@dataclass(frozen=True)
class Basket:
    release: str
    revision: int
    picks: tuple[Pick, ...]

    def record(self):
        return {
            "release": self.release,
            "revision": self.revision,
            "selection": [pick.record() for pick in self.picks],
        }

    def check(self, expected):
        if self.revision != expected:
            raise StoreConflict(self.release, self.revision, "working selection has changed")


def read_basket(connection, release):
    row = connection.execute(
        "SELECT revision, selection FROM baskets WHERE release = ?",
        (release,),
    ).fetchone()
    if row is None:
        return Basket(release, 0, ())
    entries = json.loads(row["selection"])
    return Basket(
        release,
        row["revision"],
        tuple(Pick.read(entry, "selection") for entry in entries),
    )


def write_basket(connection, basket):
    selection = [pick.record() for pick in basket.picks]
    connection.execute(
        """
        INSERT INTO baskets (release, revision, selection) VALUES (?, ?, ?)
        ON CONFLICT (release) DO UPDATE SET
            revision = excluded.revision,
            selection = excluded.selection
        """,
        (basket.release, basket.revision, canonical(selection).decode()),
    )


class Baskets:
    def __init__(self, database: Database):
        self.database = database

    def get(self, release):
        with self.database.connection() as connection:
            return read_basket(connection, release)

    def replace(self, release, expected, picks):
        with self.database.transaction() as connection:
            current = read_basket(connection, release)
            current.check(expected)
            normalized = tuple(sorted(set(picks)))
            if current.picks == normalized:
                return current
            updated = Basket(release, current.revision + 1, normalized)
            write_basket(connection, updated)
            return updated
