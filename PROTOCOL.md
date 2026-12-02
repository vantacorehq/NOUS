# NOUS Ledger Protocol v1

One JSON object per line in `.nous/ledger.jsonl`.

| Field | Meaning |
|---|---|
| `unit` | SHA-256 of the normalized unit source text |
| `key` | `path::qualified_name`, used to detect drift when the source identity changes |
| `loc` | Non-blank source lines in the unit |
| `who` | Local Git email, falling back to the current user name; not cryptographic identity |
| `claim` | The reviewer's explanation in their own words |
| `claim_hash` | SHA-256 of the lowercased, whitespace-collapsed claim |
| `ts` | UTC timestamp |
| `prev` | Hash of the previous entry (64 zeroes for the first entry) |
| `sig` | Optional HMAC-SHA256 over the entry, using `NOUS_KEY` |
| `hash` | SHA-256 over the canonical JSON of all other fields |

A unit is **lit** if an entry carries its current `unit` identity. **Drift** means an entry exists for the same path-qualified `key`, but not for the current source identity. **Dark** means neither exists.

Coverage is weighted by non-blank source lines. The parser currently supports Python `.py`, `.pyw`, and `.pyi` files, extracting top-level functions and class methods with the standard-library AST. Decorators are included in the identity. Nested functions are covered by their enclosing function to avoid overlapping line counts.

Unit identity normalizes line endings and trailing whitespace while preserving indentation and internal blank lines. Moving an unchanged unit preserves its identity; changing its implementation or decorators changes it.

The hash chain is tamper-evident, not tamper-proof by itself. HMAC signatures provide authenticity while the signing key remains secret. Use one writer per ledger; concurrent writers are not supported.

Interrogators: set `NOUS_JUDGE` to a trusted command. It receives `{"code","claim"}` on stdin; exit 0 accepts the claim.
