# VSS identity ledger

The ledger assigns stable identities to VSS concepts, revisions, contracts, and
bindings using [COVESA ModL](https://github.com/COVESA/modl). It is built with the
command-line tools only: `vspec compose` and `vspec diff` from vss-tools produce a
ModL diff report, and `modl sync` applies it to the ledger.

The ledger tables are build output. They are not committed to this repository and
are published only as release artifact. This directory holds the policy that
controls how the ledger is minted.

## Contents

* `metadata.yaml`: model name and identity namespace.
* `breaking-aspects.yaml`: which changed aspects create new contracts and bindings.

## Seed

The initial ledger, the seed, is minted from release **v6.1**, the latest stable
release when the ledger was introduced. `make ledger-seed` writes it to
`ledger-build/seed/`:

* `ledger/`: ModL tables (concepts, revisions, contracts, bindings, revision
  aspects, contract references).
* `snapshot/`: the composed v6.1 specification (signals, data types, units,
  quantities) that the seed is synchronized against.

It composes `spec/` of tag `v6.1`, runs `vspec diff` in first-run mode (every
element is ADDED), and runs `modl sync --strict` on an empty ledger. Use the tools
pinned in [scripts/ledger-requirements.txt](../scripts/ledger-requirements.txt):

```sh
python -m pip install -r scripts/ledger-requirements.txt
make ledger-seed-check
```

`ledger-seed-check` mints the seed twice and compares the results, so every build
starts from the same identities. CI runs the check on every pull request and
uploads the seed tables as workflow artifact `vss-ledger-seed` for review.

The seed is the starting state until the first release publishes its ledger. It is
never edited by hand. Earlier releases are not assigned identities retrospectively
without validated mappings.

## Release workflow

Every build continues the ledger of the previous release; ledger tables are never
edited by hand. `make ledger` runs:

1. `ledger-diff`: `vspec diff` from the previous release snapshot to `compose/`.
2. `ledger-sync`: `modl sync --strict` on a fresh copy of the previous release ledger.
3. `ledger-export`: `modl export bindings` writes a binding overlay. `vss.json` and
   `vss.csv` carry the binding serial of each signal in the extended attribute
   `binding`; the full identifier is
   `https://www.covesa.global/model/vss#bindings/<binding>`.
4. Packages the tables as `vss_ledger.tar.gz`.

The previous release state is selected by
[scripts/ledger_previous_release.py](../scripts/ledger_previous_release.py) and
extracted to `prev_release/`:

* The previous release is the highest published (non-draft) GitHub release whose
  version is below the release being built, counting release candidates
  (`6.1rc3 < 6.1 < 6.2rc0`). Releases are compared by version, not by git ancestry,
  because release tags are created on release branches.
* Without a target version (pull requests and pushes) the highest published release
  is used.
* The ledger `vss_ledger.tar.gz` and the snapshot `vss_compose.tar.gz` must come
  from the same release. Releases without a ledger are skipped. For v6.1 and
  older, the seed is minted from tag v6.1 (`make ledger-seed`). Once a release
  has published its ledger, later builds no longer depend on the seed.

`make ledger-check` compares the new ledger with the previous one, writes a
summary to the CI job summary, and fails on these findings:

| Code | Finding |
| --- | --- |
| LEDGER-01 | Missing table or changed table columns |
| LEDGER-02 | More than one namespace |
| LEDGER-03 | Duplicate identifier or serial |
| LEDGER-04 | Record of the previous ledger missing |
| LEDGER-05 | Identifying column of an existing record changed |
| LEDGER-06 | Status transition other than ACTIVE to SUPERSEDED or REMOVED |
| LEDGER-07 | Revision aspect or contract reference of the previous ledger lost or changed |
| LEDGER-08 | Reference to an unknown record |
| LEDGER-09 | Active record referring to a retired record |
| LEDGER-10 | Runtime path bound by more than one active binding |

The summary also lists new, superseded, and removed records and the `modl adapt`
compatibility report. A draft release (`create_draft_release.yml`) builds with
its version as target and fails without `vss_ledger.tar.gz`.

Releases from maintenance branches (`release/X.Y`) continue the highest published
release below their version, the same as `master`. If a maintenance release and a
`master` release both mint identities from the same previous ledger, their serials
overlap. Until multi-branch maintenance is settled (see #634), publish releases in
version order and do not mint identities on maintenance branches.

## Namespace and authority

This contribution proposes `https://www.covesa.global/model/vss#` for maintainer
approval. Merging this policy accepts that namespace for the ledger; it does not
claim that an HTTP resolver has been deployed. COVESA VSS maintainers are the
minting authority through reviewed repository changes and releases. Serial
identifiers are allocated independently of mutable VSS paths, for example
`https://www.covesa.global/model/vss#concepts/0`. Each ModL table has its own
monotonic, base-36 serial space. Never reuse or renumber retired identifiers.

Private overlays must use their own namespace for new or semantically changed
concepts. They must not mint identifiers in COVESA's namespace.

## Compatibility decision matrix

The rules below apply to ledger contracts, not to the acceptability of a change.
Maintainers review semantic intent and migration guidance; tooling cannot infer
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

Unknown changed aspects fail `modl sync --strict` until their policy is reviewed.
Breaking changes belong in major releases and must have release notes and
migration guidance. For a minor release, keep the old path/contract available,
mark it deprecated, and add the replacement separately; remove it no earlier
than a subsequent major release.

This ledger does not establish GraphQL authority, implement an HTTP resolver, or
settle multi-branch release maintenance. Those remain separate work in the related
VSS, vss-tools, and ModL issues.
