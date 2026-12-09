from concurrent.futures import ThreadPoolExecutor
from io import BytesIO
from pathlib import Path
import json
import shutil
import sqlite3
import tempfile
import unittest
from zipfile import ZipFile

from intake.fields import DocumentError, decode_document, sha256
from ledger.database import StoreConflict
from release.archive import Package
from release.contracts import Pick
from release.planning import PlanRejected, Planner
from service.routes import Router
from service.workbench import Workbench


ROOT = Path(__file__).resolve().parents[1]
MAIN = {"build": "winter-main", "entry": "map"}
GUIDE = {"build": "winter-main", "entry": "guide"}
ANNEX = {"build": "winter-annex", "entry": "map"}
INCOMPLETE = {"build": "winter-incomplete", "entry": "map"}
SPRING = {"build": "spring-kiosk", "entry": "kiosk"}


class WorkbenchTests(unittest.TestCase):
    def setUp(self):
        (ROOT / ".local").mkdir(exist_ok=True)
        self.scratch = tempfile.TemporaryDirectory(dir=ROOT / ".local")
        self.addCleanup(self.scratch.cleanup)
        root = Path(self.scratch.name)
        self.library = root / "samples"
        shutil.copytree(ROOT / "samples", self.library)
        self.db = root / "workbench.sqlite"
        self.desk = Workbench(self.library, self.db)

    def replace(self, *entries, release="winter"):
        current = self.desk.current(release)
        return self.desk.selection(release, {
            "revision": current["basket"]["revision"], "selection": list(entries),
        })

    def seal_payload(self, state):
        return {"revision": state["basket"]["revision"], "stamp": state["plan"]["stamp"]}

    def seal(self, state, release="winter"):
        return self.desk.seal(release, self.seal_payload(state))

    def edit(self, build, document, transform):
        path = self.library / build / document
        value = json.loads(path.read_bytes())
        transform(value)
        path.write_text(json.dumps(value, ensure_ascii=False), encoding="utf-8")

    def findings(self, result):
        return {row["code"] for row in result["plan"]["findings"]}

    def test_library_topology_and_reverse_usage(self):
        view = self.desk.inspect("winter-main")
        self.assertEqual(view["overview"]["chunkCount"], 4)
        labels = next(row for row in view["sources"] if row["path"] == "exhibit/labels.mjs")
        self.assertEqual(labels["entries"], ["guide", "map"])
        trace = self.desk.trace("winter-main", "map")
        self.assertEqual([row["route"] for row in trace["graph"]],
                         [["map"], ["map", "palette"], ["map", "labels"]])
        self.assertFalse(trace["findings"])
        self.assertEqual(self.desk.chunk("winter-main", "labels")["parents"], ["guide", "map"])

    def test_source_detail_exposes_declared_mismatching_revision(self):
        view = self.desk.source("winter-incomplete", "exhibit/palette.mjs")
        self.assertEqual(view["counts"], {"input": 1, "export": 1, "differentRevision": 2})
        self.assertEqual(view["entries"], ["map"])

    def test_duplicate_json_key_is_reported(self):
        with self.assertRaises(DocumentError):
            decode_document(b'{"build":"first","build":"second"}', "manifest")

    def test_public_surface_is_required(self):
        self.edit("winter-main", "exports.json", lambda row: row["modules"][0]["exports"].clear())
        state = self.replace(MAIN)
        self.assertIn("missing-export", self.findings(state))
        with self.assertRaises(PlanRejected):
            self.seal(state)

    def test_cycle_terminates_and_missing_edge_is_specific(self):
        self.edit("winter-main", "manifest.json",
                  lambda row: row["chunks"][2]["needs"].extend(["map", "typography"]))
        trace = self.desk.trace("winter-main", "map")
        self.assertEqual(len(trace["graph"]), 3)
        self.assertIn({"code": "missing-chunk", "subject": "palette", "detail": "typography"},
                      trace["findings"])

    def test_unattributed_dependency_blocks_release(self):
        state = self.replace(INCOMPLETE)
        self.assertIn("source-revision", self.findings(state))
        with self.assertRaises(PlanRejected):
            self.seal(state)
        self.assertEqual(self.desk.history("winter"), {"editions": []})

    def test_foreign_build_cannot_be_released(self):
        state = self.replace(SPRING)
        self.assertTrue({"build-release", "source-release"}.issubset(self.findings(state)))
        self.assertTrue(self.replace(SPRING, release="spring")["plan"]["ready"])

    def test_shared_chunks_billed_once_and_track_both_roots(self):
        state = self.replace(GUIDE, MAIN, MAIN)
        self.assertEqual(len(state["basket"]["selection"]), 2)
        shared = next(row for row in state["plan"]["members"] if row["chunk"] == "labels")
        self.assertEqual(shared["roots"], [GUIDE, MAIN])
        self.assertEqual(state["plan"]["bytes"], sum(row["bytes"] for row in state["plan"]["members"]))

    def test_different_producers_cannot_occupy_one_path(self):
        state = self.replace(MAIN, ANNEX)
        self.assertIn("output-collision", self.findings(state))
        self.assertEqual(len({row["path"] for row in state["plan"]["members"]}), 3)

    def test_unapproved_owner_blocks_even_if_data_matches(self):
        self.edit("winter-main", "sources.json", lambda row: row["files"][1].update(owner="fabric"))
        self.assertIn("owner-outside-contract", self.findings(self.replace(GUIDE)))
        self.assertTrue(self.replace(MAIN)["plan"]["ready"])

    def test_capacity_counts_unique_encoded_bytes(self):
        self.edit("winter-main", "manifest.json", lambda row: row["chunks"][0].update(bytes=1701))
        self.assertTrue({"capacity", "output-size"}.issubset(self.findings(self.replace(MAIN))))

    def test_old_selection_cannot_replace_newer_selection(self):
        saved = self.replace(MAIN)
        with self.assertRaises(StoreConflict):
            self.desk.selection("winter", {"revision": 0, "selection": [GUIDE]})
        self.assertEqual(self.desk.current("winter")["basket"], saved["basket"])

    def test_edit_after_preview_requires_new_approval(self):
        saved = self.replace(MAIN)
        self.edit("winter-main", "manifest.json", lambda row: row.update(title="Revised exhibit"))
        with self.assertRaisesRegex(StoreConflict, "evidence changed"):
            self.seal(saved)
        self.assertEqual(self.desk.history("winter")["editions"], [])

    def test_archive_round_trip_and_deterministic_assembly(self):
        state = self.replace(MAIN, GUIDE)
        row = self.seal(state)
        deliver = self.desk.editions.deliver("winter", row["edition"])
        self.assertEqual(sha256(deliver.data), row["checksum"])
        with ZipFile(BytesIO(deliver.data)) as archive:
            receipt = json.loads(archive.read("origin.json"))
            self.assertEqual(receipt, deliver.receipt)
            self.assertEqual(set(archive.namelist()), {"origin.json", *(
                "output/" + item["path"] for item in receipt["members"]
            )})
        bundles = self.desk.catalog.snapshot(["winter-main"])
        plan = Planner(self.desk.contracts.get("winter"), bundles).evaluate([
            Pick("winter-main", "map"), Pick("winter-main", "guide"),
        ])
        self.assertEqual(Package.assemble(plan, bundles).data, deliver.data)

    def test_concurrent_same_approval_creates_one_edition(self):
        saved = self.replace(MAIN)
        with ThreadPoolExecutor(max_workers=4) as pool:
            outputs = list(pool.map(lambda _: self.seal(saved), range(4)))
        self.assertEqual({row["edition"] for row in outputs}, {1})
        self.assertEqual(len(self.desk.history("winter")["editions"]), 1)

    def test_restart_reads_receipt_and_source_history(self):
        row = self.seal(self.replace(MAIN))
        restored = Workbench(self.library, self.db)
        receipt = restored.editions.receipt("winter", row["edition"])
        source = restored.source_usage("winter", "exhibit/labels.mjs", None)["uses"]
        self.assertEqual(source[0]["member"], "exhibit/labels.mjs")
        self.assertEqual(receipt["selection"], [MAIN])

    def test_compare_distinguishes_identical_bytes_and_owner_change(self):
        first = self.seal(self.replace(MAIN))
        self.edit("winter-main", "sources.json",
                  lambda row: row["files"][0].update(owner="visitor"))
        second = self.seal(self.desk.current("winter"))
        delta = self.desk.compare("winter", first["edition"], second["edition"])
        row = next(result for result in delta["paths"] if result["path"] == "exhibit/map.mjs")
        self.assertEqual(row["changes"], ["origin"])
        self.assertEqual(row["beforeOwners"], ["venue"])
        self.assertEqual(row["afterOwners"], ["visitor"])
        self.assertEqual(delta["byteDelta"], 0)

    def test_audit_detects_receipt_index_disagreement(self):
        self.seal(self.replace(MAIN))
        self.assertTrue(self.desk.audit_edition("winter", 1)["consistent"])
        connection = sqlite3.connect(self.db)
        try:
            connection.execute(
                "DELETE FROM credits WHERE source = ?",
                ("exhibit/labels.mjs",),
            )
            connection.commit()
        finally:
            connection.close()
        audit = self.desk.audit_edition("winter", 1)
        self.assertFalse(audit["consistent"])
        self.assertEqual(audit["findings"][0]["path"], "exhibit/labels.mjs")
        self.assertEqual(audit["findings"][0]["code"], "missing-credit-record")

    def test_footprint_accounts_for_shared_output_without_double_counting(self):
        first = self.seal(self.replace(MAIN, GUIDE))
        footprint = self.desk.footprint("winter", first["edition"])
        self.assertEqual(footprint["overall"], {"members": 4, "bytes": first["bytes"]})
        self.assertEqual(footprint["shared"]["members"], 1)
        self.assertEqual(footprint["paths"][0]["path"], "exhibit/labels.mjs")
        self.assertEqual(footprint["pairs"][0]["bytes"], footprint["shared"]["bytes"])

    def test_reconciliation_preserves_immutable_package_after_current_origin_change(self):
        first = self.seal(self.replace(MAIN))
        self.assertTrue(self.desk.reconcile("winter", first["edition"])["fullyMatched"])
        self.edit("winter-main", "sources.json",
                  lambda row: row["files"][0].update(owner="visitor"))
        result = self.desk.reconcile("winter", first["edition"])
        changed = next(row for row in result["members"] if row["chunk"] == "map")
        self.assertEqual(changed["status"], "origin-changed")
        self.assertEqual(changed["oldChecksum"], changed["newChecksum"])
        self.assertEqual({credit["owner"] for credit in changed["sourceChanges"]}, {"venue", "visitor"})
        self.assertEqual(self.desk.editions.deliver("winter", 1).checksum, first["checksum"])

    def test_router_preserves_gate_and_package_response(self):
        router = Router(self.desk)
        path = "/api/seal?release=winter"
        self.assertEqual(router.dispatch("POST", path, self.seal_payload(self.replace(INCOMPLETE))).status, 422)
        saved = self.replace(MAIN)
        body = router.dispatch("POST", path, self.seal_payload(saved))
        self.assertEqual(body.status, 200)
        result = router.dispatch("GET", "/api/package?release=winter&edition=1")
        self.assertEqual(result.media, "application/zip")
        self.assertEqual(result.headers["ETag"], '"' + sha256(result.body) + '"')


if __name__ == "__main__":
    unittest.main()
