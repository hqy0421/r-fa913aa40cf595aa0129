from __future__ import annotations

from intake.fields import DocumentError, sha256
from lineage.origin import OriginReader


def record_identity(credit):
    return (
        credit["module"],
        credit["path"],
        credit["revision"],
        credit["owner"],
        credit["release"],
    )


class Reconciliation:
    """Compare an immutable receipt against the currently installed build catalog."""

    def __init__(self, catalog, receipt):
        self.catalog = catalog
        self.receipt = receipt
        self.loaded = {}
        self.errors = {}

    def load(self, key):
        if key not in self.loaded and key not in self.errors:
            try:
                self.loaded[key] = self.catalog.open_build(key)
            except (DocumentError, OSError) as error:
                self.errors[key] = str(error)
        return self.loaded.get(key)

    def missing(self, member, code, detail):
        return {
            "path": member["path"],
            "build": member["build"],
            "chunk": member["chunk"],
            "status": code,
            "detail": detail,
            "oldChecksum": member["sha256"],
            "newChecksum": None,
            "sourceChanges": [],
            "findings": [],
        }

    def member(self, archived):
        key = archived["build"]
        bundle = self.load(key)
        if bundle is None:
            return self.missing(archived, "build-unavailable", self.errors[key])
        chunk = bundle.manifest.chunks.get(archived["chunk"])
        if chunk is None:
            return self.missing(archived, "chunk-unavailable", archived["chunk"])
        if chunk.file != archived["path"]:
            return self.missing(archived, "position-changed", chunk.file)
        result = OriginReader(bundle).inspect(chunk)
        old_credits = {record_identity(credit) for credit in archived["credits"]}
        new_credits = {record_identity(item.record()) for item in result.credits}
        changes = []
        for action, records in (
            ("removed", old_credits - new_credits),
            ("added", new_credits - old_credits),
        ):
            for module, source, revision, owner, release in sorted(records):
                changes.append({
                    "action": action,
                    "module": module,
                    "source": source,
                    "revision": revision,
                    "owner": owner,
                    "release": release,
                })
        body = bundle.payloads.get(chunk.file)
        current = sha256(body) if body is not None else None
        if result.problems:
            status = "evidence-gap"
        elif current != archived["sha256"]:
            status = "content-changed"
        elif changes:
            status = "origin-changed"
        else:
            status = "matched"
        return {
            "path": archived["path"],
            "build": key,
            "chunk": chunk.key,
            "status": status,
            "detail": "",
            "oldChecksum": archived["sha256"],
            "newChecksum": current,
            "sourceChanges": changes,
            "findings": [item.record() for item in sorted(result.problems)],
        }

    def record(self):
        members = [self.member(item) for item in self.receipt["members"]]
        status_counts = {}
        for member in members:
            status = member["status"]
            status_counts[status] = status_counts.get(status, 0) + 1
        builds = []
        for key, stamp in sorted(self.receipt["builds"].items()):
            bundle = self.load(key)
            builds.append({
                "build": key,
                "sealedStamp": stamp,
                "currentStamp": bundle.stamp if bundle else None,
                "error": self.errors.get(key),
            })
        return {
            "release": self.receipt["release"],
            "builds": builds,
            "counts": status_counts,
            "members": members,
            "fullyMatched": all(item["status"] == "matched" for item in members),
        }
