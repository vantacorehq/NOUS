<p align="center">
  <img src="banner.svg" alt="NOUS — the ledger of human understanding" width="100%">
</p>

<h3 align="center">NO UNDERSTANDING · NO MERGE</h3>

<p align="center">
  <img src="https://img.shields.io/badge/python-3.9%2B-f5c542?style=for-the-badge" alt="Python 3.9+">
  <img src="https://img.shields.io/badge/runtime_dependencies-0-f5c542?style=for-the-badge" alt="Zero runtime dependencies">
  <img src="https://img.shields.io/badge/license-MIT-f5c542?style=for-the-badge" alt="MIT license">
</p>

NOUS is a command-line tool that tracks whether people have explained the code
they own. It records attestations against stable code-unit identities, detects
when code changes, and can enforce comprehension thresholds in CI.

## Why it exists

Passing tests does not prove that a team understands the code it ships.
NOUS makes explanations reviewable artifacts rather than informal assumptions.

## How it works

1. **Discover units.** Source files are split into functions, methods and other
   supported code units. Each unit receives an identity derived from normalized
   source text.
2. **Explain a unit.** A reviewer records what the unit does, why it exists and
   what could break it. The built-in check rejects short, generic or duplicated
   explanations.
3. **Keep an append-only record.** Entries are stored in `.nous/ledger.jsonl`,
   linked by SHA-256 hashes and optionally authenticated with HMAC-SHA256.
4. **Detect drift.** Editing a unit invalidates its prior attestation; moving
   unchanged code preserves its identity.
5. **Gate changes.** CI can enforce global coverage, critical-path coverage and
   attestations for newly changed units.

<p align="center"><img src="pipeline.svg" width="100%" alt="NOUS workflow"></p>

## Install

NOUS has no runtime dependencies and supports Python 3.9 or newer.

```bash
python -m pip install .
nous --help
```

For a source checkout:

```bash
python -m pip install -e .
python -m unittest discover -v
```

## Commands

Run commands from the repository being analyzed, or pass its path with `-C`.

```bash
nous -C . status
nous -C . status --json
nous -C . dark --top 25
nous -C . vouch path/to/module.py::function_name
nous -C . verify
nous -C . gate --min 80 --critical 'src/payments/*=100'
nous -C . map --out nous-map.svg
```

The exact unit key is shown by `nous dark`. Use that key with `nous vouch`.

## CI gate

```bash
nous gate --min 80 --critical 'src/payments/*=100' --since origin/main
```

The gate fails when the ledger is invalid, coverage is below the configured
threshold, a critical path misses its bar, or newly introduced units have no
attestation. The built-in explanation check is a lightweight heuristic, not a
proof that a reviewer truly understands the code.

## External interrogator

Set `NOUS_JUDGE` to an executable and its arguments. NOUS passes a JSON object
containing `code` and `claim` on standard input. The process must exit with
status zero to accept the explanation.

```bash
NOUS_JUDGE="python -m my_team_reviewer" nous vouch src/core.py::transfer
```

The command is parsed as an argument vector and launched without a shell.
It has a 30-second timeout. Do not put secrets in the command line.

## Ledger integrity and signing

By default, entries are hash-chained. To authenticate them, set a stable
`NOUS_KEY` before both writing and verifying:

```bash
export NOUS_KEY="use-a-long-random-secret-from-your-secret-manager"
nous vouch src/core.py::transfer
nous verify
```

When `NOUS_KEY` is set, every entry must carry a valid HMAC signature. A
signed ledger cannot be verified without the key, and an unsigned entry cannot
be appended to a signed chain. Keep the key outside the repository and CI logs.

The ledger is designed for a single writer per repository at a time. Do not run
concurrent `vouch` operations against the same ledger from multiple processes.

## Configuration

- `NOUS_KEY`: optional HMAC key for ledger authenticity.
- `NOUS_JUDGE`: optional external explanation reviewer command.

## Limitations

- Unit discovery depends on the language parsers supported by the current
  release; it is not a universal parser for every programming language.
- The built-in claim check is heuristic. Use an external reviewer for stronger
  policy or domain-specific checks.
- Hash chaining detects edits and reordering, but without HMAC it does not
  authenticate who created an entry.
- The ledger is append-only by convention and integrity checks, not a
  tamper-proof storage service. Protect repository write access and backups.
- A single writer is supported; cross-process concurrent appends are not
  coordinated.

## License

MIT. See [LICENSE](LICENSE).
