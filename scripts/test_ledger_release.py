#!/usr/bin/env python3
# Copyright (c) 2026 Contributors to COVESA
#
# This program and the accompanying materials are made available under the
# terms of the Mozilla Public License 2.0 which is available at
# https://www.mozilla.org/en-US/MPL/2.0/
#
# SPDX-License-Identifier: MPL-2.0

import copy
import csv
import io
import tarfile
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path

import check_ledger_continuity as continuity
import ledger_previous_release as previous_release

NS = "https://www.covesa.global/model/vss#"
LEDGER = {
    "concepts": [
        {"serial": "0", "concept_uri": f"{NS}concepts/0", "current_label": "Vehicle", "previous_labels": "[]",
         "kind": "ENTITY", "status": "ACTIVE", "parent_uri": "", "instances": ""},
        {"serial": "1", "concept_uri": f"{NS}concepts/1", "current_label": "Vehicle.Speed", "previous_labels": "[]",
         "kind": "PROPERTY", "status": "ACTIVE", "parent_uri": f"{NS}concepts/0", "instances": ""},
    ],
    "revisions": [
        {"serial": "0", "revision_uri": f"{NS}revisions/0", "concept_uri": f"{NS}concepts/1",
         "previous_revision_uri": "", "status": "ACTIVE"},
    ],
    "contracts": [
        {"serial": "0", "contract_uri": f"{NS}contracts/0", "concept_uri": f"{NS}concepts/1",
         "revision_uri": f"{NS}revisions/0", "status": "ACTIVE"},
    ],
    "bindings": [
        {"serial": "0", "binding_uri": f"{NS}bindings/0", "contract_uri": f"{NS}contracts/0", "instance_tags": "",
         "runtime_path": "Vehicle.Speed", "status": "ACTIVE"},
    ],
    "revision_aspects": [
        {"revision_uri": f"{NS}revisions/0", "aspect_key": "unit", "operation": "ADDED", "previous_value": "",
         "newer_value": "km/h", "reason": ""},
    ],
    "contract_references": [],
}
HEADERS = {
    "contract_references": ["contract_uri", "role", "target_contract_uri"],
}


def write_ledger(path: Path, ledger: dict) -> Path:
    path.mkdir(parents=True)
    for table, rows in ledger.items():
        with (path / f"{table}.csv").open("w", encoding="utf-8", newline="") as handle:
            writer = csv.DictWriter(handle, fieldnames=HEADERS.get(table) or list(LEDGER[table][0]))
            writer.writeheader()
            writer.writerows(rows)
    return path


def successor() -> dict:
    """Ledger after a sync that changed the unit of Vehicle.Speed."""
    ledger = copy.deepcopy(LEDGER)
    ledger["revisions"][0]["status"] = "SUPERSEDED"
    ledger["contracts"][0]["status"] = "SUPERSEDED"
    ledger["bindings"][0]["status"] = "SUPERSEDED"
    ledger["revisions"].append({"serial": "1", "revision_uri": f"{NS}revisions/1", "concept_uri": f"{NS}concepts/1",
                                "previous_revision_uri": f"{NS}revisions/0", "status": "ACTIVE"})
    ledger["contracts"].append({"serial": "1", "contract_uri": f"{NS}contracts/1", "concept_uri": f"{NS}concepts/1",
                                "revision_uri": f"{NS}revisions/1", "status": "ACTIVE"})
    ledger["bindings"].append({"serial": "1", "binding_uri": f"{NS}bindings/1", "contract_uri": f"{NS}contracts/1",
                               "instance_tags": "", "runtime_path": "Vehicle.Speed", "status": "ACTIVE"})
    return ledger


class ContinuityTest(unittest.TestCase):
    def run_check(self, current: dict) -> tuple[int, str]:
        with tempfile.TemporaryDirectory() as temp:
            previous = write_ledger(Path(temp) / "previous", LEDGER)
            built = write_ledger(Path(temp) / "current", current)
            output = io.StringIO()
            with redirect_stdout(output):
                code = continuity.main(["--previous", str(previous), "--current", str(built)])
        return code, output.getvalue()

    def test_superseding_sync_passes_and_is_summarized(self):
        code, summary = self.run_check(successor())
        self.assertEqual(code, 0, summary)
        self.assertIn("| bindings | 1 | 1 | 1 | 1 | 0 |", summary)

    def test_rewritten_records_fail(self):
        renumbered = successor()
        for row in renumbered["revisions"] + renumbered["contracts"]:
            row["concept_uri"] = row["concept_uri"].replace("concepts/1", "concepts/7")
        renumbered["concepts"][1]["concept_uri"] = f"{NS}concepts/7"
        retyped = successor()
        retyped["concepts"][1]["kind"] = "ENTITY"
        invalid_status = successor()
        invalid_status["bindings"][0]["status"] = "DRAFT"
        for ledger, code in ((renumbered, "LEDGER-04"), (retyped, "LEDGER-05"), (invalid_status, "LEDGER-06")):
            with self.subTest(code):
                exit_code, summary = self.run_check(ledger)
                self.assertEqual(exit_code, 1)
                self.assertIn(code, summary)

    def test_inconsistent_references_fail(self):
        ledger = successor()
        ledger["bindings"][1]["contract_uri"] = f"{NS}contracts/9"
        ledger["contracts"][1]["concept_uri"] = f"{NS}concepts/0"
        ledger["concepts"][0]["status"] = "REMOVED"
        code, summary = self.run_check(ledger)
        self.assertEqual(code, 1)
        self.assertIn("LEDGER-08", summary)
        self.assertIn("LEDGER-09", summary)


def release_assets(directory: Path, label: str) -> None:
    for asset, member in (("vss_ledger.tar.gz", "concepts.csv"), ("vss_compose.tar.gz", "model.vspec")):
        source = directory / member
        source.write_text(label, encoding="utf-8")
        with tarfile.open(directory / asset, "w:gz") as archive:
            archive.add(source, arcname=member)
        source.unlink()


class PreviousReleaseTest(unittest.TestCase):
    TAGS = ["v6.0", "v6.1rc2", "v6.1", "v6.2rc0", "v6.2rc1", "v6.2", "v7.0rc0", "nightly"]

    def resolve(self, target, with_ledger, tags=TAGS):
        fetched = []

        def fetch(tag, directory):
            fetched.append(tag)
            if tag in with_ledger:
                release_assets(directory, tag)
            return {path.name for path in directory.iterdir()}

        with tempfile.TemporaryDirectory() as temp:
            output = Path(temp) / "prev_release"
            tag = previous_release.resolve(tags, target, "v6.1", fetch, output)
            state = (output / "ledger" / "concepts.csv").read_text(encoding="utf-8") if output.exists() else None
        return tag, state, fetched

    def test_highest_published_release_below_target_including_release_candidates(self):
        self.assertEqual(self.resolve("6.2", {"v6.2rc1"}), ("v6.2rc1", "v6.2rc1", ["v6.2rc1"]))
        self.assertEqual(self.resolve(None, {"v7.0rc0"})[0], "v7.0rc0")
        self.assertEqual(self.resolve("6.2rc1", {"v6.2rc0"})[0], "v6.2rc0")

    def test_releases_without_ledger_are_skipped_down_to_the_seed(self):
        self.assertEqual(self.resolve("6.2", {"v6.2rc0"}), ("v6.2rc0", "v6.2rc0", ["v6.2rc1", "v6.2rc0"]))
        self.assertEqual(self.resolve("6.2", set()), ("v6.1", None, ["v6.2rc1", "v6.2rc0"]))

    def test_target_before_the_seed_is_rejected(self):
        with self.assertRaises(RuntimeError):
            self.resolve("6.1", set())


if __name__ == "__main__":
    unittest.main()
