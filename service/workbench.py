from __future__ import annotations

from pathlib import Path

from intake.catalog import Catalog
from intake.fields import DocumentError, count, digest, logical_path, sequence
from ledger.audit import EditionAudit
from ledger.baskets import Basket, Baskets
from ledger.database import Database, StoreConflict
from ledger.editions import Editions
from lineage.graph import ChunkGraph
from lineage.index import BuildIndex
from lineage.origin import OriginReader, trace_entry
from lineage.reconcile import Reconciliation
from lineage.source_detail import describe_source
from release.archive import Package
from release.compare import compare_receipts
from release.contracts import Contracts, Pick
from release.candidates import evaluate_candidates, read_candidate_picks
from release.footprint import EditionFootprint
from release.planning import Planner


class Workbench:
    def __init__(self, library: Path, database: Path):
        self.catalog = Catalog(library)
        self.contracts = Contracts(self.catalog.releases)
        store = Database(database)
        self.baskets = Baskets(store)
        self.editions = Editions(store)
        self.audit = EditionAudit(store)

    def library(self):
        builds = []
        for key, listing in self.catalog.listings.items():
            bundle = self.catalog.open_build(key)
            manifest = bundle.manifest
            builds.append({
                "key": key,
                "title": manifest.title,
                "release": manifest.release,
                "caption": listing.caption,
                "entries": [
                    {"key": item.key, "title": item.title}
                    for item in manifest.entries.values()
                ],
            })
        return {
            "name": "ArtifactOrigin",
            "builds": builds,
            "releases": self.contracts.list(),
        }

    def inspect(self, key):
        index = BuildIndex(self.catalog.open_build(key))
        return {
            "overview": index.overview(),
            "sources": index.source_inventory(),
            "modules": index.module_inventory(),
        }

    def trace(self, build, entry):
        bundle = self.catalog.open_build(build)
        if entry not in bundle.manifest.entries:
            raise DocumentError("entry", "unknown entry")
        return trace_entry(bundle, entry).record()

    def chunk(self, build, key):
        bundle = self.catalog.open_build(build)
        chunk = bundle.manifest.chunks.get(key)
        if chunk is None:
            raise DocumentError("chunk", "unknown output chunk")
        attribution = OriginReader(bundle).inspect(chunk)
        graph = ChunkGraph(bundle.manifest)
        payload = bundle.payloads.get(chunk.file)
        return {
            "build": build,
            "chunk": key,
            "path": chunk.file,
            "expectedDigest": chunk.checksum,
            "expectedBytes": chunk.size,
            "actualBytes": len(payload) if payload is not None else None,
            "parents": sorted(graph.parents[key]),
            "needs": list(chunk.needs),
            "entries": graph.affected_entries([key]),
            "modules": list(chunk.modules),
            "attribution": attribution.record(),
        }

    def source(self, build, path):
        return describe_source(
            self.catalog.open_build(build),
            logical_path(path, "source"),
        )

    def selection(self, release, payload):
        self.contracts.get(release)
        revision = count(payload.get("revision"), "revision")
        candidate_rows = self._candidate_rows(payload)
        if candidate_rows is not None:
            picks = read_candidate_picks(candidate_rows)
            bundles = self.catalog.snapshot(pick.build for pick in picks)
            for pick in picks:
                if pick.entry not in bundles[pick.build].manifest.entries:
                    raise DocumentError("candidates", f"unknown entry {pick.key}")
            basket = self.baskets.replace_candidates(release, revision, picks)
            return self.candidate_preview(basket)
        rows = sequence(payload.get("selection"), "selection")
        picks = tuple(Pick.read(row, f"selection[{i}]") for i, row in enumerate(rows))
        bundles = self.catalog.snapshot(pick.build for pick in picks)
        for pick in picks:
            if pick.entry not in bundles[pick.build].manifest.entries:
                raise DocumentError("selection", f"unknown entry {pick.key}")
        basket = self.baskets.replace(release, revision, picks)
        return self.preview(basket)

    @staticmethod
    def _candidate_rows(payload):
        for key in ("candidates", "candidatePair", "pair"):
            value = payload.get(key)
            if isinstance(value, list):
                return value
        if payload.get("mode") == "candidates" and isinstance(payload.get("selection"), list):
            return payload["selection"]
        return None

    def candidate_preview(self, basket):
        contract = self.contracts.get(basket.release)
        bundles = self.catalog.snapshot(pick.build for pick in basket.candidates)
        review = evaluate_candidates(contract, bundles, basket.candidates)
        effective = self._effective_plan(review)
        return {
            "basket": basket.record(),
            # The plan the ordinary seal payload (revision + stamp) approves
            # by default: the sole clear candidate, the equivalent primary,
            # or the primary representative while a choice is pending.
            "plan": effective.record(),
            "candidates": [verdict.record() for verdict in review.verdicts],
            "review": review.record(),
            "decision": review.decision_record(),
            "resolution": review.decision_record(),
        }

    @staticmethod
    def _effective_plan(review):
        if review.status == "one-ready":
            return next(verdict.plan for verdict in review.verdicts if verdict.ready)
        return review.verdicts[0].plan

    def preview(self, basket):
        contract = self.contracts.get(basket.release)
        bundles = self.catalog.snapshot(pick.build for pick in basket.picks)
        plan = Planner(contract, bundles).evaluate(basket.picks)
        return {"basket": basket.record(), "plan": plan.record()}

    def current(self, release):
        self.contracts.get(release)
        basket = self.baskets.get(release)
        if basket.candidates:
            return self.candidate_preview(basket)
        return self.preview(basket)

    def seal(self, release, payload):
        contract = self.contracts.get(release)
        revision = count(payload.get("revision"), "revision")
        approved = digest(payload.get("stamp"), "stamp")
        basket = self.baskets.get(release)
        if basket.revision != revision:
            for edition in self.editions.list(release):
                if edition["selectionRevision"] == revision and edition["stamp"] == approved:
                    return edition
            basket.check(revision)
        if basket.candidates:
            return self._seal_candidates(contract, basket, payload, approved)
        bundles = self.catalog.snapshot(pick.build for pick in basket.picks)
        plan = Planner(contract, bundles).evaluate(basket.picks)
        if plan.stamp != approved:
            raise StoreConflict(release, basket.revision, "evidence changed since preview")
        plan.require_clear()
        package = Package.assemble(plan, bundles)
        return self.editions.seal(basket, plan, package)

    def _seal_candidates(self, contract, basket, payload, approved):
        bundles = self.catalog.snapshot(pick.build for pick in basket.candidates)
        review = evaluate_candidates(contract, bundles, basket.candidates)
        selector = payload.get("choice", payload.get("candidate", payload.get("select")))
        verdict = review.resolve(selector, approved_stamp=approved)
        plan = verdict.plan
        if plan.stamp != approved:
            raise StoreConflict(basket.release, basket.revision, "evidence changed since preview")
        plan.require_clear()
        # Assembly uses only the chosen candidate's own plan and bundles, so
        # the package can never contain fragments from the other candidate.
        package = Package.assemble(plan, bundles)
        effective = Basket(basket.release, basket.revision, (verdict.candidate.pick,))
        return self.editions.seal(effective, plan, package)

    def history(self, release):
        self.contracts.get(release)
        return {"editions": self.editions.list(release)}

    def audit_edition(self, release, edition):
        self.contracts.get(release)
        return self.audit.inspect(release, edition)

    def footprint(self, release, edition):
        self.contracts.get(release)
        receipt = self.editions.receipt(release, edition)
        return EditionFootprint(receipt).record()

    def reconcile(self, release, edition):
        self.contracts.get(release)
        receipt = self.editions.receipt(release, edition)
        return Reconciliation(self.catalog, receipt).record()

    def compare(self, release, left, right):
        self.contracts.get(release)
        before = self.editions.receipt(release, left)
        after = self.editions.receipt(release, right)
        return compare_receipts(before, after)

    def source_usage(self, release, path, revision):
        self.contracts.get(release)
        source = logical_path(path, "source")
        if revision is not None:
            revision = digest(revision, "revision")
        return {
            "release": release,
            "source": source,
            "revision": revision,
            "uses": self.editions.usage(release, source, revision),
        }
