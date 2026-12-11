# VSS identity ledger

The ledger is populated from the canonical `spec/*.vspec`, units, quantities, and
custom datatypes using COVESA's `vspec compose`, `vspec diff`, and ModL sync engine.
It is bootstrapped from **v6.1**, the latest stable release at introduction.
`baseline.json` records the exact release commit. Earlier releases are not assigned
identities retrospectively without validated mappings.

## Contents and reproduction

* `tables/`: ModL concepts, revisions, contracts, bindings, revision aspects, and
  contract references. Allowed enum values are recorded as property aspects;
  units and quantities are vocabulary concepts. Concrete instance paths and
  instance tags are recorded in bindings.
* `snapshot/`: composed, unexpanded source at the last ledger update, including
  instance declarations and overrides.
* `history/`: ordered, compressed ModL diff reports. `0000` initializes v6.1;
  subsequent reports preserve the identities allocated by earlier reports.
  Reports use logical sequence identifiers, not local filesystem paths.
* `metadata.yaml` and `breaking-aspects.yaml`: namespace and compatibility rules.

Install the pinned toolchain in a Python virtual environment:

```sh
python -m pip install -r scripts/ledger-requirements.txt
python scripts/vss_ledger.py check
```

After changing the canonical specification, run:

```sh
python scripts/vss_ledger.py update
python scripts/vss_ledger.py check
```

Commit the changed tables, snapshot, and new history report together with the
specification changes. Do not edit generated tables or re-bootstrap an existing
ledger. A no-op update does not mint identities or append history. To reproduce
the initial allocation in a separate clean checkout without generated ledger
files, fetch tag `v6.1` and run `python scripts/vss_ledger.py bootstrap`.

`make ledger` (or `python scripts/vss_ledger.py archive`) validates the ledger and
creates `vss_ledger.tar.gz`. CI replays the entire history, compares every table,
checks snapshot freshness and the exact active concept census, and validates
schemas, serial uniqueness, URI encoding, and foreign keys through ModL.
The draft-release workflow downloads this artifact alongside the other build
artifacts and attaches it to every new release. Existing releases are not modified.
Archive entries and gzip timestamps are normalized for reproducible packaging.
Composition runs in Python UTF-8 mode so non-ASCII definitions are preserved
consistently on Windows and Linux.

## Namespace and authority

This contribution proposes `https://www.covesa.global/model/vss#` for maintainer
approval. Merging this policy accepts that namespace for the ledger; it does not
claim that an HTTP resolver has been deployed. COVESA VSS maintainers are the
minting authority through reviewed repository changes. Serial identifiers are
allocated independently of mutable VSS paths, for example
`https://www.covesa.global/model/vss#concepts/0`. Each ModL table has its own
monotonic, base-36 serial space. Never reuse or renumber retired identifiers.

Private overlays must use their own namespace for new or semantically changed
concepts. They must not mint identifiers in COVESA's namespace.

## Compatibility decision matrix

The rules below apply to ledger contracts, not to the acceptability of a change.
Maintainers review semantic intent and migration guidance; CI cannot infer
whether prose changes alter meaning.

| Change | Compatibility and identity handling |
| --- | --- |
| Add property, instance, quantity, or unit | Add identities; retain existing identities where semantics are unchanged. |
| Rename or move | Breaking for path consumers. Use validated `fka` mappings to retain concept identity; allocate new affected contracts/bindings. Without a mapping, treat as removal plus addition. |
| Change datatype, unit, list/required shape, default, range, or pattern | Conservatively breaking; retain the concept only if meaning is retained, mint new contracts and affected bindings. |
| Change an allowed-value list or enum reference | Conservatively breaking, including additions; mint new affected contracts/bindings. This policy deliberately does not guess whether consumers tolerate additions. |
| Remove a property, instance, or enum/unit value | Breaking; retire affected identities, preserve history, and document replacements or removal. |
| Editorial description/comment or deprecation annotation | Record a revision; retain contracts/bindings. |
| Semantic meaning changes, including changes expressed only in prose | Require maintainer review and a new concept when meaning changes. Use removal/addition rather than `fka` for unrelated meanings; supply a migration mapping. |
| Split or merge | No automatic identity equivalence. Retire old concepts, introduce new concepts, and document validated migration mappings. |

Unknown changed aspects fail strict validation until their policy is reviewed.
Breaking changes belong in major releases and must have release notes and
migration guidance. For a minor release, keep the old path/contract available,
mark it deprecated, and add the replacement separately; remove it no earlier
than a subsequent major release. Maintenance branches retain their own ledger
history; cross-branch identity reconciliation requires validated mappings.

This ledger does not establish GraphQL authority, inject binding IDs into every
exporter, implement an HTTP resolver, or settle multi-branch release maintenance.
Those remain separate work in the related VSS, vss-tools, and ModL issues.
