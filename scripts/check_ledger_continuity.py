#!/usr/bin/env python3
# Copyright (c) 2026 Contributors to COVESA
#
# This program and the accompanying materials are made available under the
# terms of the Mozilla Public License 2.0 which is available at
# https://www.mozilla.org/en-US/MPL/2.0/
#
# SPDX-License-Identifier: MPL-2.0

"""Check that a ledger built by `modl sync` continues the previous release ledger.

The ledger is append-only: existing records keep their URI, serial and identifying
columns; their status may only move from ACTIVE to SUPERSEDED or REMOVED. The check
also validates references inside the new ledger and writes a Markdown summary to
stdout and, in GitHub Actions, to the job summary.

Exit codes: 0 passed, 1 inconsistencies found.
"""

import argparse
import csv
import json
import os
import sys
from collections import Counter
from dataclasses import dataclass, field
from pathlib import Path

SERIAL_TABLES = {
    "concepts": "concept_uri",
    "revisions": "revision_uri",
    "contracts": "contract_uri",
    "bindings": "binding_uri",
}
COMPOSITE_TABLES = ("revision_aspects", "contract_references")
TABLES = (*SERIAL_TABLES, *COMPOSITE_TABLES)
# Columns ModL updates on existing records (status changes, renames via fka).
MUTABLE = {
    "concepts": {"status", "current_label", "previous_labels", "instances"},
    "revisions": {"status"},
    "contracts": {"status"},
    "bindings": {"status", "runtime_path"},
}
# (table, column) -> table whose URI the column references.
REFERENCES = {
    ("concepts", "parent_uri"): "concepts",
    ("revisions", "concept_uri"): "concepts",
    ("revisions", "previous_revision_uri"): "revisions",
    ("contracts", "concept_uri"): "concepts",
    ("contracts", "revision_uri"): "revisions",
    ("bindings", "contract_uri"): "contracts",
    ("revision_aspects", "revision_uri"): "revisions",
    ("contract_references", "contract_uri"): "contracts",
    ("contract_references", "target_contract_uri"): "contracts",
}
ACTIVE = "ACTIVE"
RETIRED = {"SUPERSEDED", "REMOVED"}
MAX_EXAMPLES = 10

Table = list[dict[str, str]]


@dataclass
class Finding:
    code: str
    title: str
    examples: list[str] = field(default_factory=list)


def read_ledger(path: Path) -> tuple[dict[str, Table], dict[str, list[str]], list[str]]:
    rows, headers, missing = {}, {}, []
    for table in TABLES:
        file = path / f"{table}.csv"
        if not file.is_file():
            missing.append(file.name)
            continue
        with file.open(encoding="utf-8", newline="") as handle:
            reader = csv.DictReader(handle)
            headers[table] = list(reader.fieldnames or [])
            rows[table] = list(reader)
    return rows, headers, missing


def namespace(uri: str, table: str) -> str:
    return uri.rsplit(f"{table}/", 1)[0]


def check(previous: dict[str, Table], current: dict[str, Table]) -> list[Finding]:
    findings: list[Finding] = []

    def report(code: str, title: str, examples: list[str]) -> None:
        if examples:
            findings.append(Finding(code, title, examples))

    namespaces = {
        namespace(row[uri], table)
        for ledger in (previous, current)
        for table, uri in SERIAL_TABLES.items()
        for row in ledger.get(table, [])
    }
    if len(namespaces) > 1:
        report("LEDGER-02", "Records use more than one namespace", sorted(namespaces))

    for table, uri in SERIAL_TABLES.items():
        before = {row[uri]: row for row in previous.get(table, [])}
        after: dict[str, dict[str, str]] = {}
        duplicates = []
        for row in current.get(table, []):
            if row[uri] in after:
                duplicates.append(row[uri])
            after[row[uri]] = row
        serials = Counter(row["serial"] for row in current.get(table, []))
        duplicates += [f"serial {serial}" for serial, count in serials.items() if count > 1]
        report("LEDGER-03", f"Duplicate {table} identities", duplicates)
        report("LEDGER-04", f"Previous {table} records are missing (removed or renumbered)",
               [u for u in before if u not in after])
        changed, reactivated = [], []
        for key, old in before.items():
            new = after.get(key)
            if new is None:
                continue
            columns = [c for c in old if c not in MUTABLE[table] and old[c] != new.get(c)]
            if columns:
                changed.append(f"{key}: {', '.join(columns)}")
            if old["status"] != new["status"] and not (old["status"] == ACTIVE and new["status"] in RETIRED):
                reactivated.append(f"{key}: {old['status']} -> {new['status']}")
        report("LEDGER-05", f"Identifying columns of existing {table} changed", changed)
        report("LEDGER-06", f"Invalid {table} status transitions", reactivated)

    for table in COMPOSITE_TABLES:
        after_rows = {tuple(sorted(row.items())) for row in current.get(table, [])}
        lost = [" | ".join(row.values()) for row in previous.get(table, [])
                if tuple(sorted(row.items())) not in after_rows]
        report("LEDGER-07", f"Previous {table} rows are missing or changed", lost)

    uris = {table: {row[uri] for row in current.get(table, [])} for table, uri in SERIAL_TABLES.items()}
    dangling = [
        f"{table}.{column} = {row[column]}"
        for (table, column), target in REFERENCES.items()
        for row in current.get(table, [])
        if row.get(column) and row[column] not in uris[target]
    ]
    report("LEDGER-08", "References to unknown records", dangling)

    status = {table: {row[uri]: row["status"] for row in current.get(table, [])}
              for table, uri in SERIAL_TABLES.items()}
    references = (("contracts", "concept_uri", "concepts"), ("bindings", "contract_uri", "contracts"))
    orphaned = [
        f"{table} {row[SERIAL_TABLES[table]]} -> {row[column]} ({status[target].get(row[column])})"
        for table, column, target in references
        for row in current.get(table, [])
        if row["status"] == ACTIVE and status[target].get(row[column], ACTIVE) != ACTIVE
    ]
    report("LEDGER-09", "Active records refer to retired records", orphaned)

    paths = Counter(row["runtime_path"] for row in current.get("bindings", []) if row["status"] == ACTIVE)
    report("LEDGER-10", "Several active bindings for one path", [p for p, count in paths.items() if count > 1])
    return findings


def statistics(previous: dict[str, Table], current: dict[str, Table]) -> list[tuple[str, int, int, int, int, int]]:
    result = []
    for table, uri in SERIAL_TABLES.items():
        before = {row[uri]: row["status"] for row in previous.get(table, [])}
        after = current.get(table, [])
        added = sum(1 for row in after if row[uri] not in before)
        retired = Counter(row["status"] for row in after if before.get(row[uri]) == ACTIVE and row["status"] in RETIRED)
        active = sum(1 for row in after if row["status"] == ACTIVE)
        result.append((table, len(before), active, added, retired["SUPERSEDED"], retired["REMOVED"]))
    return result


def binding_changes(previous: dict[str, Table], current: dict[str, Table]) -> dict[str, list[str]]:
    before = {row["binding_uri"]: row["status"] for row in previous.get("bindings", [])}
    changes: dict[str, list[str]] = {"new": [], "SUPERSEDED": [], "REMOVED": []}
    for row in current.get("bindings", []):
        label = f"`{row['runtime_path']}` ({row['binding_uri'].rsplit('/', 1)[-1]})"
        if row["binding_uri"] not in before:
            changes["new"].append(label)
        elif before[row["binding_uri"]] == ACTIVE and row["status"] in RETIRED:
            changes[row["status"]].append(label)
    return changes


def diff_counts(diff_report: Path) -> Counter:
    payload = json.loads(diff_report.read_text(encoding="utf-8"))
    return Counter((change.get("kind", "?"), change.get("change_type", "?")) for change in payload.get("changes", []))


def details(title: str, items: list[str]) -> list[str]:
    if not items:
        return []
    shown = [f"- {item}" for item in items[:MAX_EXAMPLES]]
    if len(items) > MAX_EXAMPLES:
        shown.append(f"- ... and {len(items) - MAX_EXAMPLES} more")
    return ["", f"<details><summary>{title} ({len(items)})</summary>", "", *shown, "", "</details>"]


def render(findings: list[Finding], previous: dict[str, Table], current: dict[str, Table], label: str,
           diff_report: Path | None, compat_report: Path | None) -> str:
    verdict = "passed" if not findings else "FAILED"
    lines = [f"## Ledger continuity check {verdict}", "", f"Previous ledger: **{label}**", ""]
    for finding in findings:
        lines += [f"- :x: **{finding.code}** {finding.title} ({len(finding.examples)})"]
        lines += [f"  - `{example}`" for example in finding.examples[:MAX_EXAMPLES]]
    if findings:
        lines += ["", "The ledger must continue the previous release ledger. Build from the previous release state "
                  "(`make ledger` after `scripts/ledger_previous_release.py`) "
                  "and do not edit ledger tables by hand.", ""]
    lines += ["| Table | Previous | Active now | New | Superseded | Removed |",
              "| --- | ---: | ---: | ---: | ---: | ---: |"]
    lines += [f"| {t} | {p} | {a} | {n} | {s} | {r} |" for t, p, a, n, s, r in statistics(previous, current)]
    if diff_report and diff_report.is_file():
        counts = diff_counts(diff_report)
        lines += ["", "| Specification change | Count |", "| --- | ---: |"]
        lines += [f"| {kind} {change} | {count} |" for (kind, change), count in sorted(counts.items())]
    changes = binding_changes(previous, current)
    lines += details("New bindings", changes["new"])
    lines += details("Superseded bindings", changes["SUPERSEDED"])
    lines += details("Removed bindings", changes["REMOVED"])
    for report in sorted(compat_report.glob("*.md")) if compat_report and compat_report.is_dir() else []:
        body = report.read_text(encoding="utf-8").replace("# Compatibility report", "### Compatibility report", 1)
        lines += ["", "<details><summary>Compatibility report (modl adapt)</summary>", "", body, "", "</details>"]
    return "\n".join(lines) + "\n"


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--previous", type=Path, required=True, help="ledger of the previous release")
    parser.add_argument("--current", type=Path, required=True, help="ledger built by this run")
    parser.add_argument("--previous-label", default="previous release")
    parser.add_argument("--diff-report", type=Path, help="vspec diff report used for this sync")
    parser.add_argument("--compat-report", type=Path, help="modl adapt output directory")
    args = parser.parse_args(argv)

    previous, previous_headers, previous_missing = read_ledger(args.previous)
    current, current_headers, current_missing = read_ledger(args.current)
    findings = []
    if previous_missing or current_missing:
        missing = [f"previous: {f}" for f in previous_missing] + [f"current: {f}" for f in current_missing]
        findings.append(Finding("LEDGER-01", "Ledger tables are missing", missing))
    changed_headers = [t for t in previous_headers
                       if t in current_headers and previous_headers[t] != current_headers[t]]
    if changed_headers:
        findings.append(Finding("LEDGER-01", "Ledger table columns changed", changed_headers))
    if not findings:
        findings = check(previous, current)

    summary = render(findings, previous, current, args.previous_label, args.diff_report, args.compat_report)
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    print(summary)
    if os.environ.get("GITHUB_STEP_SUMMARY"):
        with open(os.environ["GITHUB_STEP_SUMMARY"], "a", encoding="utf-8") as handle:
            handle.write(summary)
    if os.environ.get("GITHUB_ACTIONS"):
        for finding in findings:
            print(f"::error title={finding.code}::{finding.title} ({len(finding.examples)})")
    return 1 if findings else 0


if __name__ == "__main__":
    sys.exit(main())
