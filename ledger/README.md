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
