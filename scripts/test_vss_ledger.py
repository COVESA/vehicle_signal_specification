# Copyright (c) 2026 Contributors to COVESA
#
# This program and the accompanying materials are made available under the
# terms of the Mozilla Public License 2.0 which is available at
# https://www.mozilla.org/en-US/MPL/2.0/
#
# SPDX-License-Identifier: MPL-2.0

import gzip
import json
import logging
import shutil
import tarfile
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import yaml

from modl.ir import DiffReportValidationError
from modl.ledger import empty_ledger, read_ledger, write_ledger

import vss_ledger as ledger

logging.getLogger("modl").setLevel(logging.WARNING)


class LedgerTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.addCleanup(self.temporary.cleanup)
        self.root = Path(self.temporary.name)
        self.ledger = self.root / "ledger"
        self.ledger.mkdir()
        for name in ("metadata.yaml", "breaking-aspects.yaml"):
            shutil.copyfile(ledger.ROOT / "ledger" / name, self.ledger / name)
        self.snapshot = self.ledger / "snapshot"
        self.snapshot.mkdir()
        (self.snapshot / "model.vspec").write_text(
            "Vehicle:\n  type: branch\n  description: Vehicle data.\n\n"
            "Vehicle.Speed:\n  type: sensor\n  datatype: float\n  unit: km/h\n  description: Vehicle speed.\n",
            encoding="utf-8",
        )
        payload = ledger.diff_folders(None, self.snapshot)
        tables = ledger.apply(empty_ledger(), payload, self.ledger)
        write_ledger(tables, self.ledger / "tables")
        ledger.save_change(self.ledger, payload, None, "0000")

    def work(self):
        return self.root / "work"

    def copy_snapshot(self, source, output):
        shutil.copytree(self.snapshot, output)

    def test_noop_update_preserves_every_file(self):
        before = {p.relative_to(self.ledger): p.read_bytes() for p in self.ledger.rglob("*") if p.is_file()}
        with patch.object(ledger, "compose", side_effect=self.copy_snapshot):
            ledger.update(self.ledger, self.root, self.work())
        after = {p.relative_to(self.ledger): p.read_bytes() for p in self.ledger.rglob("*") if p.is_file()}
        self.assertEqual(before, after)

    def test_stale_snapshot_fails_check(self):
        def changed(source, output):
            self.copy_snapshot(source, output)
            path = output / "model.vspec"
            path.write_text(path.read_text().replace("Vehicle speed.", "Ground speed."), encoding="utf-8")

        with patch.object(ledger, "compose", side_effect=changed):
            with self.assertRaisesRegex(ValueError, "snapshot is stale"):
                ledger.check(self.ledger, self.root, self.work())

    def test_tampered_table_fails_replay(self):
        path = self.ledger / "tables" / "concepts.csv"
        path.write_text(path.read_text().replace("Vehicle.Speed", "Vehicle.Velocity"), encoding="utf-8")
        with self.assertRaisesRegex(ValueError, "does not match replayed history"):
            ledger.check_tables(self.ledger, self.work())

    def test_history_chain_and_unknown_aspects_fail(self):
        path = self.ledger / "history" / "0000.json.gz"
        payload = json.loads(gzip.decompress(path.read_bytes()))
        ledger.save_change(self.ledger, payload, "missing", "0000")
        with self.assertRaisesRegex(ValueError, "Broken ledger history chain"):
            ledger.replay(self.ledger)
        payload = {
            "previous": "0000", "current": "0001",
            "changes": [{
                "label": "Vehicle", "kind": "ENTITY", "change_type": "MODIFIED",
                "aspects": {"unknown": {"_op": "added", "_value": "new"}},
            }],
        }
        with self.assertRaises(DiffReportValidationError):
            ledger.apply(read_ledger(self.ledger / "tables"), payload, self.ledger)

    def test_unit_change_keeps_concept_but_changes_contract_and_binding(self):
        before = read_ledger(self.ledger / "tables")

        def changed(source, output):
            self.copy_snapshot(source, output)
            path = output / "model.vspec"
            path.write_text(path.read_text().replace("km/h", "m/s"), encoding="utf-8")

        with patch.object(ledger, "compose", side_effect=changed):
            ledger.update(self.ledger, self.root, self.work())
        after = read_ledger(self.ledger / "tables")
        self.assertEqual(before["concepts"]["concept_uri"].tolist(), after["concepts"]["concept_uri"].tolist())
        for table, key in (("contracts", "contract_uri"), ("bindings", "binding_uri")):
            old = set(before[table][before[table]["status"] == "ACTIVE"][key])
            new = set(after[table][after[table]["status"] == "ACTIVE"][key])
            self.assertNotEqual(old, new)
        ledger.check_tables(self.ledger, self.root / "replayed")
        ledger.check_census(self.ledger, self.snapshot)

    def test_archive_is_reproducible(self):
        (self.ledger / "README.md").write_text("Ledger documentation.\n", encoding="utf-8")
        first, second = self.root / "first.tar.gz", self.root / "second.tar.gz"
        ledger.package(self.ledger, first)
        for path in (self.ledger / "tables").glob("*.csv"):
            path.write_bytes(path.read_bytes().replace(b"\r\n", b"\n"))
        ledger.package(self.ledger, second)
        self.assertEqual(first.read_bytes(), second.read_bytes())
        with tarfile.open(first) as archive:
            names = archive.getnames()
            self.assertEqual(names, sorted(names))
            self.assertIn("ledger/tables/concepts.csv", names)
            self.assertIn("ledger/history/0000.json.gz", names)
            self.assertTrue(all(item.mtime == 0 for item in archive.getmembers()))

    def test_census_resolves_entity_not_branch_pointer_as_parent(self):
        path = self.snapshot / "model.vspec"
        path.write_text(
            path.read_text().replace("Vehicle.Speed:", "Vehicle.Cabin.Speed:")
            + "\nVehicle.Cabin:\n  type: branch\n  description: Cabin data.\n",
            encoding="utf-8",
        )
        tables = ledger.apply(empty_ledger(), ledger.diff_folders(None, self.snapshot), self.ledger)
        write_ledger(tables, self.ledger / "tables")
        ledger.check_census(self.ledger, self.snapshot)
        concepts = read_ledger(self.ledger / "tables")["concepts"]
        concepts.loc[concepts["current_label"] == "Vehicle.Cabin.Speed", "current_label"] = "Missing"
        write_ledger({**tables, "concepts": concepts}, self.ledger / "tables")
        with self.assertRaisesRegex(ValueError, "1 missing, 1 extra"):
            ledger.check_census(self.ledger, self.snapshot)

    def test_composition_preserves_utf8_quantity_definitions(self):
        source = self.root / "source"
        spec = source / "spec"
        spec.mkdir(parents=True)
        shutil.copyfile(self.snapshot / "model.vspec", spec / "VehicleSignalSpecification.vspec")
        (spec / "VehicleDataTypes.vspec").write_text(
            "VehicleDataTypes:\n  type: branch\n  description: Custom data types.\n", encoding="utf-8"
        )
        definition = "Three\u2011dimensional extent."
        (spec / "quantities.yaml").write_text(
            f"volume:\n  definition: {definition}\n", encoding="utf-8"
        )
        (spec / "units.yaml").write_text(
            "km/h:\n  definition: Kilometers per hour.\n  quantity: volume\n  unit: km/h\n"
            "  allowed-datatypes: [numeric]\n", encoding="utf-8"
        )
        output = self.root / "composed"
        ledger.compose(source, output)
        quantities = yaml.safe_load((output / "quantities.yaml").read_text(encoding="utf-8"))
        self.assertEqual(quantities["volume"]["definition"], definition)


if __name__ == "__main__":
    unittest.main()
