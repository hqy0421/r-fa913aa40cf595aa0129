from __future__ import annotations

from collections import Counter


def credit_identity(credit):
    return (
        credit["module"],
        credit["path"],
        credit["revision"],
        credit["owner"],
        credit["release"],
    )


def owner_set(member):
    if member is None:
        return []
    return sorted({credit["owner"] for credit in member["credits"]})


def classify(before, after):
    if before is None:
        return ["added"]
    if after is None:
        return ["removed"]
    kinds = []
    if before["sha256"] != after["sha256"]:
        kinds.append("content")
    left = {credit_identity(credit) for credit in before["credits"]}
    right = {credit_identity(credit) for credit in after["credits"]}
    if left != right:
        kinds.append("origin")
    if (before["build"], before["chunk"]) != (after["build"], after["chunk"]):
        kinds.append("producer")
    if before["roots"] != after["roots"]:
        kinds.append("roots")
    return kinds or ["unchanged"]


def compare_receipts(before, after):
    left = {row["path"]: row for row in before["members"]}
    right = {row["path"]: row for row in after["members"]}
    counts = Counter()
    rows = []
    for path in sorted(left.keys() | right.keys()):
        old = left.get(path)
        new = right.get(path)
        kinds = classify(old, new)
        counts.update(kinds)
        old_size = old["bytes"] if old else 0
        new_size = new["bytes"] if new else 0
        rows.append({
            "path": path,
            "changes": kinds,
            "beforeBytes": old_size,
            "afterBytes": new_size,
            "delta": new_size - old_size,
            "beforeOwners": owner_set(old),
            "afterOwners": owner_set(new),
            "beforeSha": old["sha256"] if old else None,
            "afterSha": new["sha256"] if new else None,
        })
    old_roots = {(p["build"], p["entry"]) for p in before["selection"]}
    new_roots = {(p["build"], p["entry"]) for p in after["selection"]}
    return {
        "beforeRelease": before["release"],
        "afterRelease": after["release"],
        "byteDelta": after["bytes"] - before["bytes"],
        "addedEntries": [f"{b}:{e}" for b, e in sorted(new_roots - old_roots)],
        "removedEntries": [f"{b}:{e}" for b, e in sorted(old_roots - new_roots)],
        "counts": dict(sorted(counts.items())),
        "paths": rows,
    }
