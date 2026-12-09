from __future__ import annotations

import json
from dataclasses import dataclass

from intake.fields import DocumentError, canonical
from ledger.database import Database, StoreConflict
from release.contracts import Pick


@dataclass(frozen=True)
class Basket:
    release: str
    revision: int
    picks: tuple[Pick, ...]
    #: Ordered alternative candidates (primary, backup) for a candidate
    #: submission.  Empty for an ordinary flat selection basket.
    candidates: tuple[Pick, ...] = ()

    def record(self):
        return {
            "release": self.release,
            "revision": self.revision,
            "selection": [pick.record() for pick in self.picks],
            "candidates": [pick.record() for pick in self.candidates],
        }

    def check(self, expected):
        if self.revision != expected:
            raise StoreConflict(self.release, self.revision, "working selection has changed")


def read_basket(connection, release):
    row = connection.execute(
        "SELECT revision, selection, candidates FROM baskets WHERE release = ?",
        (release,),
    ).fetchone()
    if row is None:
        return Basket(release, 0, ())
    entries = json.loads(row["selection"])
    picks = tuple(Pick.read(entry, "selection") for entry in entries)
    candidates = ()
    if row["candidates"]:
        candidate_entries = json.loads(row["candidates"])
        candidates = tuple(Pick.read(entry, "candidates") for entry in candidate_entries)
    return Basket(
        release,
        row["revision"],
        picks,
        candidates,
    )


def write_basket(connection, basket):
    selection = [pick.record() for pick in basket.picks]
    candidates = [pick.record() for pick in basket.candidates]
    connection.execute(
        """
        INSERT INTO baskets (release, revision, selection, candidates) VALUES (?, ?, ?, ?)
        ON CONFLICT (release) DO UPDATE SET
            revision = excluded.revision,
            selection = excluded.selection,
            candidates = excluded.candidates
        """,
        (
            basket.release,
            basket.revision,
            canonical(selection).decode(),
            canonical(candidates).decode() if candidates else None,
        ),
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
            if current.picks == normalized and not current.candidates:
                return current
            updated = Basket(release, current.revision + 1, normalized)
            write_basket(connection, updated)
            return updated

    def replace_candidates(self, release, expected, candidates):
        """Store one two-candidate submission without merging the pair."""
        candidates = tuple(candidates)
        if len(candidates) != 2 or len({pick.key for pick in candidates}) != 2:
            raise DocumentError("candidates", "submit exactly two distinct candidates")
        with self.database.transaction() as connection:
            current = read_basket(connection, release)
            current.check(expected)
            if current.candidates == candidates and current.picks == candidates:
                return current
            # The persisted selection mirrors the ordered pair; the
            # candidate-aware preview/seal paths evaluate the entries
            # independently instead of collecting them into one plan.
            updated = Basket(release, current.revision + 1, candidates, candidates)
            write_basket(connection, updated)
            return updated
