# Copyright (c) 2026 Contributors to COVESA
#
# This program and the accompanying materials are made available under the
# terms of the Mozilla Public License 2.0 which is available at
# https://www.mozilla.org/en-US/MPL/2.0/
#
# SPDX-License-Identifier: MPL-2.0

"""Populate, replay-check, and package the VSS identity ledger."""

import argparse
import gzip
import io
import json
import logging
import os
import shutil
import subprocess
import sys
import tarfile
import tempfile
from pathlib import Path
from typing import Any

import pandas as pd

from modl.config import BreakingChangeConfig, ModelMetadata
from modl.ir import DiffReport, validate_report_aspects
from modl.ledger import TABLES, empty_ledger, read_ledger, write_ledger
from modl.sync import sync
from vss_tools.diff import diff_folders

ROOT = Path(__file__).resolve().parents[1]
HEADER = "\n".join(Path(__file__).read_text(encoding="utf-8").splitlines()[:7]) + "\n\n"


def compose(source: Path, output: Path) -> None:
    executable = shutil.which("vspec", path=str(Path(sys.executable).parent))
    if executable is None:
        raise RuntimeError("Install scripts/ledger-requirements.txt in the active Python environment.")
    subprocess.run(
        [
            executable, "compose", "--strict",
            "--vspec", str(source / "spec" / "VehicleSignalSpecification.vspec"),
            "--units", str(source / "spec" / "units.yaml"),
            "--quantities", str(source / "spec" / "quantities.yaml"),
            "--types", str(source / "spec" / "VehicleDataTypes.vspec"),
            "--output-dir", str(output),
        ],
        check=True,
        env={**os.environ, "PYTHONUTF8": "1"},
    )
    for path in output.glob("*.vspec"):
        path.write_text(HEADER + path.read_text(encoding="utf-8"), encoding="utf-8", newline="\n")


def apply(tables: dict[str, pd.DataFrame], payload: dict[str, Any], ledger: Path) -> dict[str, pd.DataFrame]:
    report = DiffReport.model_validate(payload)
    report.validate_structure(strict=True)
    config = BreakingChangeConfig.from_yaml(ledger / "breaking-aspects.yaml")
    validate_report_aspects(report, config, strict=True)
    metadata = ModelMetadata.from_yaml(ledger / "metadata.yaml")
    return sync(tables, report, metadata, config)


def save_change(ledger: Path, payload: dict[str, Any], previous: str | None, current: str) -> None:
    payload["previous"] = previous
    payload["current"] = current
    history = ledger / "history"
    history.mkdir(exist_ok=True)
    (history / f"{current}.json.gz").write_bytes(
        gzip.compress((json.dumps(payload, indent=2, ensure_ascii=True) + "\n").encode("utf-8"), mtime=0)
    )


def replay(ledger: Path) -> dict[str, pd.DataFrame]:
    files = sorted((ledger / "history").glob("*.json.gz"))
    if not files:
        raise ValueError("Ledger history is missing; bootstrap from the stable release first.")
    tables = empty_ledger()
    previous = None
    for path in files:
        payload = json.loads(gzip.decompress(path.read_bytes()))
        if payload["previous"] != previous or payload["current"] != path.name.removesuffix(".json.gz"):
            raise ValueError(f"Broken ledger history chain: {path.name}")
        tables = apply(tables, payload, ledger)
        previous = payload["current"]
    return tables


def check_tables(ledger: Path, generated: Path) -> None:
    read_ledger(ledger / "tables")
    write_ledger(replay(ledger), generated)
    for table in TABLES:
        name = f"{table}.csv"
        if (ledger / "tables" / name).read_text(encoding="utf-8") != (
            generated / name
        ).read_text(encoding="utf-8"):
            raise ValueError(f"Ledger table does not match replayed history: {name}")


def update(ledger: Path, source: Path, work: Path) -> None:
    check_tables(ledger, work / "replayed")
    current = work / "current"
    compose(source, current)
    payload = diff_folders(ledger / "snapshot", current)
    if not payload["changes"]:
        return
    tables = apply(read_ledger(ledger / "tables"), payload, ledger)
    write_ledger(tables, work / "updated")
    history = sorted((ledger / "history").glob("*.json.gz"))
    previous = history[-1].name.removesuffix(".json.gz")
    save_change(ledger, payload, previous, f"{len(history):04d}")
    for path in (work / "updated").iterdir():
        shutil.copyfile(path, ledger / "tables" / path.name)
    shutil.copytree(current, ledger / "snapshot", dirs_exist_ok=True)


def check(ledger: Path, source: Path, work: Path) -> None:
    check_tables(ledger, work / "replayed")
    current = work / "current"
    compose(source, current)
    changes = diff_folders(ledger / "snapshot", current)["changes"]
    if changes:
        details = json.dumps(changes[:3], ensure_ascii=True)[:4000]
        raise ValueError(
            "Ledger snapshot is stale. Run python scripts/vss_ledger.py update and commit the result. "
            f"First changes: {details}"
        )
    check_census(ledger, current)


def check_census(ledger: Path, snapshot: Path) -> None:
    concepts = read_ledger(ledger / "tables")["concepts"]
    active = concepts[concepts["status"] == "ACTIVE"]
    # Branch pointer properties share labels with entities; only containers can be parents.
    containers = active[active["kind"].isin(("ENTITY", "ENUMERATION_SET"))]
    parents = dict(zip(containers["current_label"], containers["concept_uri"], strict=True))
    expected = set()
    for event in diff_folders(None, snapshot)["changes"]:
        parent = parents[event["parent_label"]] if event["kind"] in ("PROPERTY", "ENUM_VALUE") else None
        expected.add((event["label"], event["kind"], parent))
    actual = {
        (row.current_label, row.kind, None if pd.isna(row.parent_uri) else row.parent_uri)
        for row in active.itertuples()
    }
    if expected != actual:
        raise ValueError(
            f"Model/ledger census mismatch: {len(expected - actual)} missing, {len(actual - expected)} extra concepts."
        )


def bootstrap(ledger: Path, source: Path, work: Path, tag: str) -> None:
    if (ledger / "history").exists() or (ledger / "tables").exists():
        raise ValueError("Refusing to bootstrap an existing ledger; use update to preserve identities.")
    commit = subprocess.check_output(
        ["git", "-C", str(source), "rev-parse", "--verify", f"refs/tags/{tag}^{{commit}}"], text=True
    ).strip()
    archive = work / "baseline.tar"
    subprocess.run(
        ["git", "-C", str(source), "archive", "--format=tar", f"--output={archive}", commit, "spec"],
        check=True,
    )
    baseline = work / "baseline"
    baseline.mkdir()
    with tarfile.open(archive) as handle:
        handle.extractall(baseline, filter="data")
    current = work / "current"
    compose(baseline, current)
    payload = diff_folders(None, current)
    tables = apply(empty_ledger(), payload, ledger)
    write_ledger(tables, ledger / "tables")
    save_change(ledger, payload, None, "0000")
    shutil.copytree(current, ledger / "snapshot")
    (ledger / "baseline.json").write_text(
        json.dumps({"tag": tag, "commit": commit}, indent=2) + "\n", encoding="utf-8", newline="\n"
    )


def package(ledger: Path, output: Path) -> None:
    buffer = io.BytesIO()
    with tarfile.open(fileobj=buffer, mode="w") as archive:
        for path in sorted(ledger.rglob("*"), key=lambda item: item.relative_to(ledger).as_posix()):
            if not path.is_file():
                continue
            data = path.read_bytes() if path.suffix == ".gz" else path.read_text(encoding="utf-8").encode("utf-8")
            info = tarfile.TarInfo("ledger/" + path.relative_to(ledger).as_posix())
            info.size = len(data)
            info.mode = 0o644
            archive.addfile(info, io.BytesIO(data))
    output.write_bytes(gzip.compress(buffer.getvalue(), mtime=0))


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("command", choices=("bootstrap", "update", "check", "archive"))
    parser.add_argument("--baseline", default="v6.1")
    parser.add_argument("--output", type=Path, default=ROOT / "vss_ledger.tar.gz")
    args = parser.parse_args()
    ledger = ROOT / "ledger"
    with tempfile.TemporaryDirectory(prefix="vss-ledger-") as directory:
        work = Path(directory)
        if args.command == "bootstrap":
            bootstrap(ledger, ROOT, work, args.baseline)
        elif args.command == "update":
            update(ledger, ROOT, work)
        else:
            check(ledger, ROOT, work)
            if args.command == "archive":
                package(ledger, args.output)
    print(f"Ledger {args.command} succeeded")


if __name__ == "__main__":
    logging.basicConfig(level=logging.WARNING, format="%(levelname)s: %(message)s")
    logging.getLogger("modl").setLevel(logging.WARNING)
    main()
