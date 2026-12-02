<p align="center">
  <img src="banner.svg" alt="NOUS — human comprehension ledger" width="100%">
</p>

# NOUS — Human Comprehension Ledger

**A tamper-evident review ledger and CI gate for Python code.**

NOUS tracks which supported code units have a recorded human explanation, which units changed after review, and which have never been reviewed. It makes that review state visible and can block a change when new or modified units remain unexplained.

It complements tests and static analysis; it does not replace either.

## What it measures

| State | Meaning |
|---|---|
| **Lit** | The current unit has a matching ledger entry |
| **Drift** | The path-qualified unit exists in the ledger, but its source identity changed |
| **Dark** | No ledger entry exists for the current unit |

Coverage is weighted by non-blank source lines, not by the number of functions. Empty analysis is reported as 0% and fails the gate rather than passing vacuously.

## Supported source

The current parser uses Python's standard-library AST and analyzes:

- Top-level synchronous and asynchronous functions
- Methods declared directly in classes, including nested classes
- Decorators as part of the unit identity

Nested functions are covered by their enclosing function to avoid overlapping coverage. Only `.py`, `.pyw`, and `.pyi` files are analyzed. Other languages are not currently parsed and are not counted as reviewed.

Syntax errors, unreadable tracked source, and source files larger than 1 MiB fail analysis instead of silently disappearing from the report.

## Install

Python 3.9 or newer:

```sh
python -m pip install .
nous --version
```

For local development:

```sh
python -m pip install -e ".[test]"
python -m pytest -q
```

NOUS has no runtime dependencies. Setuptools is used only to build and install the package.

## Quick start

Run these commands from the repository you want to review:

```sh
nous status
nous dark --top 25
nous vouch src/wallet.py::Wallet.debit
nous verify
nous gate --min 60
nous map --out nous-map.svg
```

- `status` shows lit, drifted, dark, and single-reviewer units.
- `dark` lists the largest dark or drifted units.
- `vouch` prints the unit and prompts for an explanation. A claim must be substantive, reference identifiers from the code, and not duplicate an earlier claim.
- `verify` checks the ledger hash chain and any available HMAC signatures.
- `gate` checks global coverage, optional critical-path thresholds, and optionally all units changed since a base ref.
- `map` exports a visual coverage map.

Use a path-qualified key exactly as printed by `nous dark`. For example:

```sh
nous vouch nous/ledger.py::Ledger.append \
  --message "append writes a JSONL entry, hashes the canonical fields, and links the previous entry"
```

The built-in claim check is a heuristic anti-rubber-stamp filter, not proof that a person truly understands the code. For stronger review, configure `NOUS_JUDGE` with a trusted command that reads a JSON object containing `code` and `claim` from stdin and exits 0 only when the claim passes its review.

## CI gate

The repository includes a composite GitHub Action. In a workflow in the same repository:

```yaml
name: NOUS
on: [pull_request]

jobs:
  comprehension:
    runs-on: ubuntu-latest
    steps:
      - uses: actions/checkout@v7
        with:
          fetch-depth: 0
      - uses: ./
        with:
          min: "60"
          base: "origin/${{ github.base_ref }}"
          critical: |
            nous/ledger.py=100
            nous/claims.py=100
```

The action installs the package and runs `nous gate`. The base ref must be fetched; the gate fails if it cannot calculate the diff. Pin third-party actions and reusable actions to versions reviewed by your team.

## Ledger and integrity

Entries are stored in `.nous/ledger.jsonl`. Each entry includes the unit identity, path-qualified key, reviewer attribution, explanation, timestamp, previous-entry hash, and current hash.

- The hash chain detects accidental edits and partial rewrites.
- Set `NOUS_KEY` to add HMAC-SHA256 signatures. Keep the key outside the repository and provide it only to trusted CI jobs.
- Reviewer attribution comes from the local Git email, falling back to the current user name; it is not identity verification.
- Use one writer per ledger. Concurrent writers and distributed merge conflict resolution are not implemented.

A hash chain without an HMAC key is tamper-evident, not tamper-proof: someone able to rewrite the entire file can recompute the chain. HMAC signatures make unauthorized rewrites detectable while the key remains secret.

## Configuration

| Environment variable | Purpose |
|---|---|
| `NOUS_KEY` | Optional HMAC-SHA256 signing key |
| `NOUS_JUDGE` | Optional trusted external claim checker |

Gate thresholds are percentages from 0 to 100. Invalid, non-finite, or unresolved configuration fails closed.

## Development

```sh
python -m compileall -q nous test_nous.py
python -m pytest -q
python -m nous --help
```

The tests cover unit identity, decorators, class methods, ledger integrity, drift, gate thresholds, invalid Git base refs, and fail-closed source handling.

## Project principles

See [MANIFESTO.md](MANIFESTO.md) for the design principles and [PROTOCOL.md](PROTOCOL.md) for the ledger format.

## License

MIT. See [LICENSE](LICENSE).
