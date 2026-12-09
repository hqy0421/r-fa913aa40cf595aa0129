from __future__ import annotations

import json
from datetime import datetime, timezone

from intake.fields import canonical
from ledger.baskets import Basket, read_basket, write_basket
from ledger.database import Database, NotSealed, StoreConflict
from release.archive import Package


def summary(row):
    receipt = json.loads(row["receipt"])
    return {
        "release": row["release"],
        "edition": row["edition"],
        "created": row["created"],
        "selectionRevision": row["revision"],
        "stamp": row["stamp"],
        "checksum": row["checksum"],
        "bytes": receipt["bytes"],
        "members": len(receipt["members"]),
        "selection": receipt["selection"],
    }


class Editions:
    def __init__(self, database: Database):
        self.database = database

    def list(self, release):
        with self.database.connection() as connection:
            rows = connection.execute(
                """
                SELECT release, edition, revision, created, stamp, checksum, receipt
                FROM editions WHERE release = ? ORDER BY edition DESC
                """,
                (release,),
            )
            return [summary(row) for row in rows]

    def receipt(self, release, edition):
        with self.database.connection() as connection:
            row = connection.execute(
                "SELECT receipt FROM editions WHERE release = ? AND edition = ?",
                (release, edition),
            ).fetchone()
            if row is None:
                raise NotSealed(release, edition)
            return json.loads(row["receipt"])

    def deliver(self, release, edition):
        with self.database.connection() as connection:
            row = connection.execute(
                "SELECT body, checksum, receipt FROM editions WHERE release = ? AND edition = ?",
                (release, edition),
            ).fetchone()
        if row is None:
            raise NotSealed(release, edition)
        package = Package(row["body"], row["checksum"], json.loads(row["receipt"]))
        package.verify()
        return package

    def record_members(self, connection, release, edition, members):
        for item in members:
            connection.execute(
                "INSERT INTO members VALUES (?, ?, ?, ?, ?, ?, ?)",
                (
                    release, edition, item["path"], item["build"],
                    item["chunk"], item["bytes"], item["sha256"],
                ),
            )
            connection.executemany(
                "INSERT INTO credits VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                [
                    (
                        release, edition, item["path"], credit["module"],
                        credit["path"], credit["revision"], credit["owner"],
                        credit["release"],
                    )
                    for credit in item["credits"]
                ],
            )

    def seal(self, basket, plan, package):
        plan.require_clear()
        release = basket.release
        if plan.contract.release != release or basket.picks != plan.picks:
            raise ValueError("plan belongs to another selection")
        if plan.content() != package.receipt:
            raise ValueError("package is not the approved plan")
        with self.database.transaction() as connection:
            current = read_basket(connection, release)
            previous = connection.execute(
                """
                SELECT release, edition, revision, created, stamp, checksum, receipt
                FROM editions WHERE release = ? AND revision = ?
                """,
                (release, basket.revision),
            ).fetchone()
            if previous is not None:
                if previous["stamp"] == plan.stamp and previous["checksum"] == package.checksum:
                    return summary(previous)
                raise StoreConflict(release, current.revision, "selection already sealed")
            current.check(basket.revision)
            if not self._selection_allows_plan(current, plan.picks):
                raise StoreConflict(release, current.revision, "prepared selection differs")
            edition = connection.execute(
                "SELECT COALESCE(MAX(edition), 0) + 1 FROM editions WHERE release = ?",
                (release,),
            ).fetchone()[0]
            created = datetime.now(timezone.utc).isoformat(timespec="microseconds")
            connection.execute(
                "INSERT INTO editions VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                (
                    release, edition, basket.revision, created, plan.stamp,
                    package.checksum, canonical(package.receipt).decode(), package.data,
                ),
            )
            self.record_members(connection, release, edition, package.receipt["members"])
            # A successful seal advances the basket to exactly the selection
            # that was packaged.  For a candidate submission this collapses
            # the two-candidate group to the single approved candidate, so
            # the reopened basket and later receipts stay consistent.
            write_basket(connection, Basket(release, current.revision + 1, tuple(plan.picks)))
            row = connection.execute(
                """
                SELECT release, edition, revision, created, stamp, checksum, receipt
                FROM editions WHERE release = ? AND edition = ?
                """,
                (release, edition),
            ).fetchone()
            return summary(row)

    @staticmethod
    def _selection_allows_plan(current: Basket, plan_picks) -> bool:
        if tuple(current.picks) == tuple(plan_picks):
            return True
        # Candidate submission: the sealed plan must be exactly one of the
        # two independently evaluated candidates.  Cross-candidate mixes are
        # impossible because each plan contains only its own pick.
        return (
            bool(current.candidates)
            and len(plan_picks) == 1
            and plan_picks[0] in tuple(current.candidates)
        )

    def usage(self, release, source, revision=None):
        sql = """
            SELECT c.edition, c.member, c.module, c.source, c.revision, c.owner,
                   m.producer, m.chunk, m.checksum
            FROM credits AS c JOIN members AS m
              ON m.release = c.release AND m.edition = c.edition AND m.path = c.member
            WHERE c.release = ? AND c.source = ?
        """
        parameters = [release, source]
        if revision is not None:
            sql += " AND c.revision = ?"
            parameters.append(revision)
        sql += " ORDER BY c.edition DESC, c.member, c.module, c.revision"
        with self.database.connection() as connection:
            return [dict(row) for row in connection.execute(sql, parameters)]
