from io import BytesIO
from pathlib import Path
import json
import shutil
import tempfile
import unittest
from zipfile import ZipFile

from intake.fields import DocumentError, sha256
from ledger.database import StoreConflict
from release.archive import Package
from release.candidates import (
    CandidateChoiceRequired, CandidateSetRejected, read_candidate_picks,
)
from release.contracts import Pick
from release.planning import PlanRejected, Planner
from service.routes import Router
from service.workbench import Workbench


ROOT = Path(__file__).resolve().parents[1]
MAIN = {"build": "winter-main", "entry": "map"}
ANNEX = {"build": "winter-annex", "entry": "map"}
INCOMPLETE = {"build": "winter-incomplete", "entry": "map"}
ALPHA = {"build": "winter-cand-alpha", "entry": "map"}
BETA = {"build": "winter-cand-beta", "entry": "map"}
TWIN = {"build": "winter-cand-alpha-twin", "entry": "map"}
GAP_PALETTE = {"build": "winter-cand-gap-palette", "entry": "map"}
GAP_LABELS = {"build": "winter-cand-gap-labels", "entry": "map"}


class CandidateFlowTests(unittest.TestCase):
    def setUp(self):
        (ROOT / ".local").mkdir(exist_ok=True)
        self.scratch = tempfile.TemporaryDirectory(dir=ROOT / ".local")
        self.addCleanup(self.scratch.cleanup)
        root = Path(self.scratch.name)
        self.library = root / "samples"
        shutil.copytree(ROOT / "samples", self.library)
        self.db = root / "workbench.sqlite"
        self.desk = Workbench(self.library, self.db)

    def submit(self, pair, release="winter"):
        current = self.desk.current(release)
        return self.desk.selection(release, {
            "revision": current["basket"]["revision"],
            "candidates": list(pair),
        })

    def seal(self, state, release="winter", **extra):
        payload = {
            "revision": state["basket"]["revision"],
            "stamp": state["plan"]["stamp"],
        }
        payload.update(extra)
        return self.desk.seal(release, payload)

    def edit(self, build, document, transform):
        path = self.library / build / document
        value = json.loads(path.read_bytes())
        transform(value)
        path.write_text(json.dumps(value, ensure_ascii=False), encoding="utf-8")

    def plan_for(self, pick):
        bundles = self.desk.catalog.snapshot([pick["build"]])
        contract = self.desk.contracts.get("winter")
        return Planner(contract, bundles).evaluate([Pick(pick["build"], pick["entry"])])

    def test_candidate_payload_must_have_two_distinct_picks(self):
        with self.assertRaises(DocumentError):
            read_candidate_picks([MAIN], "candidates")
        with self.assertRaises(DocumentError):
            read_candidate_picks([MAIN, MAIN], "candidates")
        picks = read_candidate_picks([{"pick": MAIN}, ANNEX])
        self.assertEqual([pick.key for pick in picks], ["winter-main:map", "winter-annex:map"])
        router = Router(self.desk)
        body = router.dispatch("POST", "/api/basket?release=winter",
                               {"revision": 0, "candidates": [MAIN]})
        self.assertEqual(body.status, 400)
        self.assertEqual(json.loads(body.body)["error"], "document")

    def test_primary_missing_material_backup_alone_is_packaged(self):
        state = self.submit([INCOMPLETE, MAIN])
        self.assertEqual(state["decision"]["status"], "one-ready")
        self.assertEqual(state["decision"]["choice"], "backup")
        self.assertFalse(state["candidates"][0]["ready"])
        self.assertIn("source-revision", {f["code"] for f in state["candidates"][0]["findings"]})
        self.assertTrue(state["candidates"][1]["ready"])
        # The default-approved top-level plan is exactly the viable backup.
        self.assertEqual(state["plan"]["selection"], [MAIN])

        row = self.seal(state)
        receipt = self.desk.editions.receipt("winter", row["edition"])
        self.assertEqual(receipt["selection"], [MAIN])
        self.assertEqual(set(receipt["builds"]), {"winter-main"})
        self.assertEqual(
            sorted(member["path"] for member in receipt["members"]),
            ["exhibit/labels.mjs", "exhibit/map.mjs", "exhibit/palette.mjs"],
        )
        # Nothing from the deficient primary candidate enters the package.
        for member in receipt["members"]:
            self.assertFalse(any(credit["revision"].startswith("0" * 10)
                                 for credit in member["credits"]))
        deliver = self.desk.editions.deliver("winter", row["edition"])
        with ZipFile(BytesIO(deliver.data)) as archive:
            self.assertEqual(set(archive.namelist()), {"origin.json", *(
                "output/" + member["path"] for member in receipt["members"])})
        expected = Package.assemble(
            self.plan_for(MAIN), self.desk.catalog.snapshot(["winter-main"]),
        )
        self.assertEqual(deliver.data, expected.data)
        self.assertEqual(row["checksum"], sha256(deliver.data))

    def test_package_comes_entirely_from_the_only_ready_candidate_regardless_of_order(self):
        state = self.submit([MAIN, INCOMPLETE])
        self.assertEqual(state["decision"]["status"], "one-ready")
        self.assertEqual(state["decision"]["choice"], "primary")
        row = self.seal(state)
        receipt = self.desk.editions.receipt("winter", row["edition"])
        self.assertEqual(receipt["selection"], [MAIN])
        package = self.desk.editions.deliver("winter", row["edition"])
        expected = Package.assemble(
            self.plan_for(MAIN), self.desk.catalog.snapshot(["winter-main"]),
        )
        self.assertEqual(package.data, expected.data)

    def test_divergent_ready_pair_requires_explicit_publisher_choice(self):
        state = self.submit([MAIN, ANNEX])
        self.assertEqual(state["decision"]["status"], "choice-required")
        self.assertTrue(state["decision"]["requiresChoice"])
        self.assertFalse(state["decision"]["consistent"])

        with self.assertRaises(PlanRejected):
            self.seal(state)
        with self.assertRaises(CandidateChoiceRequired):
            self.seal(state)
        self.assertEqual(self.desk.history("winter")["editions"], [])

        router = Router(self.desk)
        blocked = router.dispatch("POST", "/api/seal?release=winter",
                                  self.seal_payload(state))
        self.assertEqual(blocked.status, 422)
        error = json.loads(blocked.body)
        self.assertEqual(error["error"], "choice-required")
        self.assertEqual(len(error["candidates"]), 2)
        self.assertIn("decision", error)

        # Explicitly approve the backup (annex) by role id and its own stamp.
        backup = state["candidates"][1]
        row = self.seal(state, choice="backup", stamp=backup["plan"]["stamp"])
        receipt = self.desk.editions.receipt("winter", row["edition"])
        self.assertEqual(receipt["selection"], [ANNEX])
        sources = {credit["path"] for member in receipt["members"] for credit in member["credits"]}
        self.assertIn("exhibit/annex/map.mjs", sources)

        # A fresh submission of the same pair lets the publisher choose the
        # primary, this time by numeric index.
        state = self.submit([MAIN, ANNEX])
        primary = state["candidates"][0]
        row = self.seal(state, choice=0, stamp=primary["plan"]["stamp"])
        receipt = self.desk.editions.receipt("winter", row["edition"])
        self.assertEqual(receipt["selection"], [MAIN])
        sources = {credit["path"] for member in receipt["members"] for credit in member["credits"]}
        self.assertNotIn("exhibit/annex/map.mjs", sources)

        # A pick object is also accepted as the choice selector.
        state = self.submit([MAIN, ANNEX])
        row = self.seal(state, choice=ANNEX, stamp=state["candidates"][1]["plan"]["stamp"])
        self.assertEqual(
            self.desk.editions.receipt("winter", row["edition"])["selection"], [ANNEX])

    def seal_payload(self, state):
        return {"revision": state["basket"]["revision"], "stamp": state["plan"]["stamp"]}

    def test_explicit_choice_of_blocked_candidate_is_rejected(self):
        state = self.submit([INCOMPLETE, MAIN])
        with self.assertRaises(PlanRejected):
            self.seal(state, choice="primary",
                      stamp=state["candidates"][0]["plan"]["stamp"])
        self.assertEqual(self.desk.history("winter")["editions"], [])
        # The viable backup remains independently sealable without a choice.
        row = self.seal(state)
        self.assertEqual(
            self.desk.editions.receipt("winter", row["edition"])["selection"], [MAIN])

    def test_each_candidate_missing_different_dependency_is_not_merged(self):
        state = self.submit([GAP_PALETTE, GAP_LABELS])
        self.assertEqual(state["decision"]["status"], "none-ready")
        by_role = {row["role"]: row for row in state["candidates"]}
        palette_missing = [f["detail"] for f in by_role["primary"]["findings"]
                           if f["code"] == "missing-chunk"]
        labels_missing = [f["detail"] for f in by_role["backup"]["findings"]
                          if f["code"] == "missing-chunk"]
        self.assertEqual(palette_missing, ["palette"])
        self.assertEqual(labels_missing, ["labels"])
        # Every candidate plan stays single-pick: there is no merged plan to
        # salvage the two complementary gaps.
        for candidate in state["candidates"]:
            self.assertEqual(len(candidate["plan"]["selection"]), 1)
        with self.assertRaises(CandidateSetRejected):
            self.seal(state)
        self.assertEqual(self.desk.history("winter")["editions"], [])

    def test_different_gaps_are_detected_without_dedicated_fixtures(self):
        # General engine check using the maintained samples plus a manifest
        # mutation, mirroring how operators repair/break installed builds.
        self.edit("winter-annex", "manifest.json", lambda row:
                  next(chunk for chunk in row["chunks"] if chunk["id"] == "map")
                  .update(needs=["palette", "typography"]))
        state = self.submit([INCOMPLETE, ANNEX])
        self.assertEqual(state["decision"]["status"], "none-ready")
        codes = {
            row["role"]: {f["code"] for f in row["findings"]}
            for row in state["candidates"]
        }
        self.assertIn("source-revision", codes["primary"])
        self.assertIn("missing-chunk", codes["backup"])
        with self.assertRaises(PlanRejected):
            self.seal(state)
        self.assertEqual(self.desk.history("winter")["editions"], [])

    def test_equivalent_ready_pair_auto_uses_primary(self):
        state = self.submit([ALPHA, TWIN])
        self.assertEqual(state["decision"]["status"], "equivalent")
        self.assertTrue(state["decision"]["consistent"])
        row = self.seal(state)
        receipt = self.desk.editions.receipt("winter", row["edition"])
        self.assertEqual(receipt["selection"], [ALPHA])
        expected = Package.assemble(
            self.plan_for(ALPHA), self.desk.catalog.snapshot(["winter-cand-alpha"]),
        )
        self.assertEqual(self.desk.editions.deliver("winter", row["edition"]).data,
                         expected.data)

    def test_candidate_basket_persists_across_restart_and_retry_is_idempotent(self):
        state = self.submit([MAIN, ANNEX])
        self.assertEqual(state["decision"]["status"], "choice-required")
        restored = Workbench(self.library, self.db)
        reopened = restored.current("winter")
        self.assertEqual(reopened["basket"]["candidates"], [MAIN, ANNEX])
        self.assertEqual(reopened["decision"]["status"], "choice-required")

        payload = {
            "revision": state["basket"]["revision"],
            "stamp": state["candidates"][0]["plan"]["stamp"],
            "choice": "primary",
        }
        first = restored.seal("winter", payload)
        second = restored.seal("winter", payload)
        self.assertEqual(first["edition"], second["edition"])
        self.assertEqual(len(restored.history("winter")["editions"]), 1)
        receipt = restored.editions.receipt("winter", first["edition"])
        self.assertEqual(receipt["selection"], [MAIN])

    def test_evidence_change_after_preview_requires_new_approval(self):
        state = self.submit([ALPHA, BETA])
        self.edit("winter-cand-alpha", "manifest.json",
                  lambda row: row.update(title="主馆地图候选 · 甲（证据已修订）"))
        with self.assertRaisesRegex(StoreConflict, "evidence changed"):
            self.seal(state, choice="primary", stamp=state["candidates"][0]["plan"]["stamp"])
        self.assertEqual(self.desk.history("winter")["editions"], [])

    def test_router_candidate_submit_and_package_download(self):
        router = Router(self.desk)
        body = router.dispatch("POST", "/api/basket?release=winter",
                               {"revision": 0, "candidates": [INCOMPLETE, MAIN]})
        self.assertEqual(body.status, 200)
        state = json.loads(body.body)
        seal_body = router.dispatch("POST", "/api/seal?release=winter",
                                    self.seal_payload(state))
        self.assertEqual(seal_body.status, 200, seal_body.body[:300])
        edition = json.loads(seal_body.body)["edition"]
        package = router.dispatch("GET", f"/api/package?release=winter&edition={edition}")
        self.assertEqual(package.media, "application/zip")
        self.assertEqual(package.headers["ETag"], '"' + sha256(package.body) + '"')
        self.assertEqual(package.body[:4], b"PK\x03\x04")


if __name__ == "__main__":
    unittest.main()
