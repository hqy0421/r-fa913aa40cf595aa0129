from __future__ import annotations

import json

from ledger.database import Database, NotSealed
from release.archive import ArchiveError, Package


def indexed_members(connection, release, edition):
    rows = connection.execute(
        """
        SELECT path, producer, chunk, size, checksum
        FROM members WHERE release = ? AND edition = ? ORDER BY path
        """,
        (release, edition),
    )
    return {
        row["path"]: (row["producer"], row["chunk"], row["size"], row["checksum"])
        for row in rows
    }


def indexed_credits(connection, release, edition):
    rows = connection.execute(
        """
        SELECT member, module, source, revision, owner, source_release
        FROM credits WHERE release = ? AND edition = ?
        """,
        (release, edition),
    )
    return {tuple(row) for row in rows}


def compare_members(expected, actual):
    changes = []
    for path in sorted(expected.keys() | actual.keys()):
        if path not in actual:
            changes.append({"code": "missing-member-record", "path": path})
        elif path not in expected:
            changes.append({"code": "extra-member-record", "path": path})
        elif expected[path] != actual[path]:
            changes.append({"code": "member-record-mismatch", "path": path})
    return changes


def compare_credits(expected, actual):
    details = []
    for kind, records in (
        ("missing-credit-record", expected - actual),
        ("extra-credit-record", actual - expected),
    ):
        for path, module, source, revision, owner, release in sorted(records):
            details.append({
                "code": kind,
                "path": path,
                "module": module,
                "source": source,
                "revision": revision,
                "owner": owner,
                "release": release,
            })
    return details


class EditionAudit:
    def __init__(self, database: Database):
        self.database = database

    def inspect(self, release, edition):
        with self.database.connection() as connection:
            connection.execute("BEGIN")
            row = connection.execute(
                """
                SELECT body, checksum, receipt FROM editions
                WHERE release = ? AND edition = ?
                """,
                (release, edition),
            ).fetchone()
            if row is None:
                raise NotSealed(release, edition)
            members = indexed_members(connection, release, edition)
            credits = indexed_credits(connection, release, edition)
        receipt = json.loads(row["receipt"])
        changes = []
        try:
            Package(row["body"], row["checksum"], receipt).verify()
        except ArchiveError as error:
            changes.append({"code": "package-evidence", "detail": str(error)})
        expected_members = {}
        expected_credits = set()
        for item in receipt["members"]:
            path = item["path"]
            expected_members[path] = (item["build"], item["chunk"], item["bytes"], item["sha256"])
            for credit in item["credits"]:
                expected_credits.add((
                    path, credit["module"], credit["path"], credit["revision"],
                    credit["owner"], credit["release"],
                ))
        changes.extend(compare_members(expected_members, members))
        changes.extend(compare_credits(expected_credits, credits))
        return {
            "release": release,
            "edition": edition,
            "archiveSha": row["checksum"],
            "consistent": not changes,
            "archiveMembers": len(expected_members),
            "indexedMembers": len(members),
            "archiveCredits": len(expected_credits),
            "indexedCredits": len(credits),
            "findings": changes,
        }
