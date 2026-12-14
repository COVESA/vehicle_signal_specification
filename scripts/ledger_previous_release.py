#!/usr/bin/env python3
# Copyright (c) 2026 Contributors to COVESA
#
# This program and the accompanying materials are made available under the
# terms of the Mozilla Public License 2.0 which is available at
# https://www.mozilla.org/en-US/MPL/2.0/
#
# SPDX-License-Identifier: MPL-2.0

"""Fetch the ledger state of the previous VSS release for `make ledger`.

COVESA tags releases on release branches, so the previous release is chosen by
version, not by git ancestry: the highest published (non-draft) release below
--target, including release candidates. Its vss_ledger.tar.gz and
vss_compose.tar.gz are extracted to <output>/ledger and <output>/snapshot, and the
tag is written to <output>/RELEASE. Releases without a ledger are skipped. When the
seed release is reached, nothing is extracted and make mints the seed from that tag
(`make ledger-seed`).

Requires an authenticated `gh` CLI (GH_TOKEN in GitHub Actions).
"""

import argparse
import json
import re
import shutil
import subprocess
import sys
import tarfile
import tempfile
from collections.abc import Callable
from pathlib import Path

LEDGER_ASSET = "vss_ledger.tar.gz"
SNAPSHOT_ASSET = "vss_compose.tar.gz"
VERSION = re.compile(r"^v?(\d+)\.(\d+)(?:\.(\d+))?(?:-?rc(\d+))?$")


def version_key(tag: str) -> tuple[int, int, int, float] | None:
    match = VERSION.match(tag)
    if not match:
        return None
    major, minor, patch, rc = match.groups()
    # A final release sorts after all of its release candidates.
    return int(major), int(minor), int(patch or 0), float(rc) if rc is not None else float("inf")


def candidates(tags: list[str], target: str | None) -> list[str]:
    limit = version_key(target) if target else None
    if target and limit is None:
        raise ValueError(f"Unsupported target version '{target}'")
    keyed = [(key, tag) for tag in tags if (key := version_key(tag)) is not None and (limit is None or key < limit)]
    return [tag for _, tag in sorted(keyed, reverse=True)]


def published_tags(repo: str) -> list[str]:
    output = subprocess.run(
        ["gh", "release", "list", "--repo", repo, "--exclude-drafts", "--limit", "1000", "--json", "tagName"],
        check=True, capture_output=True, text=True,
    ).stdout
    return [release["tagName"] for release in json.loads(output)]


def download(repo: str, tag: str, directory: Path) -> set[str]:
    subprocess.run(
        ["gh", "release", "download", tag, "--repo", repo, "--dir", str(directory),
         "--pattern", LEDGER_ASSET, "--pattern", SNAPSHOT_ASSET],
        capture_output=True, text=True,
    )
    return {path.name for path in directory.iterdir()}


def resolve(tags: list[str], target: str | None, seed_tag: str,
            fetch: Callable[[str, Path], set[str]], output: Path) -> str:
    """Return the previous release tag; its state is in output, or seed_tag for ledger/seed."""
    seed_key = version_key(seed_tag)
    if target and version_key(target) <= seed_key:
        raise RuntimeError(f"No ledger exists before {seed_tag}; target {target} cannot continue a ledger.")
    for tag in candidates(tags, target):
        if version_key(tag) <= seed_key:
            return seed_tag
        with tempfile.TemporaryDirectory() as temp:
            assets = fetch(tag, Path(temp))
            if LEDGER_ASSET not in assets:
                print(f"Release {tag} has no {LEDGER_ASSET}; trying the release before it.", file=sys.stderr)
                continue
            if SNAPSHOT_ASSET not in assets:
                raise RuntimeError(f"Release {tag} has {LEDGER_ASSET} but no {SNAPSHOT_ASSET}.")
            shutil.rmtree(output, ignore_errors=True)
            for asset, folder in ((LEDGER_ASSET, "ledger"), (SNAPSHOT_ASSET, "snapshot")):
                with tarfile.open(Path(temp) / asset) as archive:
                    archive.extractall(output / folder, filter="data")
            (output / "RELEASE").write_text(tag + "\n", encoding="utf-8")
            return tag
    return seed_tag


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--repo", default="COVESA/vehicle_signal_specification")
    parser.add_argument("--target", help="version being released, e.g. 6.2 or 6.2rc0; default: after all releases")
    parser.add_argument("--seed-tag", default="v6.1", help="release the seed ledger is minted from")
    parser.add_argument("--output", type=Path, default=Path("prev_release"))
    args = parser.parse_args(argv)

    shutil.rmtree(args.output, ignore_errors=True)
    tag = resolve(published_tags(args.repo), args.target, args.seed_tag,
                  lambda tag, directory: download(args.repo, tag, directory), args.output)
    source = "seed, minted by make ledger-seed" if tag == args.seed_tag else str(args.output)
    print(f"Previous release: {tag} ({source})")
    return 0


if __name__ == "__main__":
    sys.exit(main())
