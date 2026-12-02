"""Append-only, hash-chained, optionally HMAC-signed understanding ledger."""
import hashlib
import hmac
import json
import os
import time

from .claims import claim_hash

GENESIS = "0" * 64


def _canon(value):
    return json.dumps(value, sort_keys=True, separators=(",", ":")).encode("utf-8")


class Ledger:
    def __init__(self, root):
        self.dir = os.path.join(root, ".nous")
        self.path = os.path.join(self.dir, "ledger.jsonl")

    def entries(self):
        if not os.path.exists(self.path):
            return []
        result = []
        with open(self.path, encoding="utf-8") as stream:
            for line_number, line in enumerate(stream, 1):
                if not line.strip():
                    continue
                try:
                    entry = json.loads(line)
                except json.JSONDecodeError as exc:
                    raise ValueError(f"ledger line {line_number}: invalid JSON") from exc
                if not isinstance(entry, dict):
                    raise ValueError(f"ledger line {line_number}: entry must be an object")
                result.append(entry)
        return result

    def used_claims(self):
        return {entry["claim_hash"] for entry in self.entries()}

    def append(self, unit, who, claim):
        os.makedirs(self.dir, exist_ok=True)
        try:
            existing = self.entries()
        except (OSError, UnicodeError, ValueError) as exc:
            raise ValueError(f"refusing to append to invalid ledger: {exc}") from exc
        ok, message = self.verify()
        if not ok:
            raise ValueError(f"refusing to append to invalid ledger: {message}")
        body = {
            "v": 1,
            "unit": unit.id,
            "key": unit.key,
            "loc": unit.loc,
            "who": who,
            "claim": claim,
            "claim_hash": claim_hash(claim),
            "ts": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
            "prev": existing[-1]["hash"] if existing else GENESIS,
        }
        secret = os.environ.get("NOUS_KEY")
        if secret:
            body["sig"] = hmac.new(secret.encode(), _canon(body), hashlib.sha256).hexdigest()
        body["hash"] = hashlib.sha256(_canon(body)).hexdigest()
        with open(self.path, "a", encoding="utf-8", newline="\n") as stream:
            stream.write(json.dumps(body, sort_keys=True, ensure_ascii=False) + "\n")
            stream.flush()
            os.fsync(stream.fileno())
        return body

    def verify(self):
        try:
            entries = self.entries()
        except (OSError, UnicodeError, ValueError) as exc:
            return False, f"ledger cannot be read: {exc}"
        prev = GENESIS
        secret = os.environ.get("NOUS_KEY")
        for index, entry in enumerate(entries, 1):
            required = {"v", "unit", "key", "loc", "who", "claim", "claim_hash", "ts", "prev", "hash"}
            if not required.issubset(entry):
                return False, f"entry {index}: required fields missing"
            if entry.get("v") != 1:
                return False, f"entry {index}: unsupported format version"
            if not isinstance(entry.get("claim"), str) or not isinstance(entry.get("claim_hash"), str):
                return False, f"entry {index}: invalid claim fields"
            if not isinstance(entry.get("prev"), str) or not isinstance(entry.get("hash"), str) or len(entry["hash"]) != 64:
                return False, f"entry {index}: invalid hash field"
            body = {key: value for key, value in entry.items() if key != "hash"}
            if body["prev"] != prev:
                return False, f"entry {index}: chain broken (history was rewritten)"
            if claim_hash(body["claim"]) != body["claim_hash"]:
                return False, f"entry {index}: claim hash mismatch"
            if hashlib.sha256(_canon(body)).hexdigest() != entry["hash"]:
                return False, f"entry {index}: contents were tampered with"
            signature = body.get("sig")
            if signature is not None:
                if not secret:
                    return False, f"entry {index}: NOUS_KEY is required to verify its signature"
                unsigned = dict(body)
                unsigned.pop("sig")
                expected = hmac.new(secret.encode(), _canon(unsigned), hashlib.sha256).hexdigest()
                if not isinstance(signature, str) or not hmac.compare_digest(signature, expected):
                    return False, f"entry {index}: signature invalid"
            elif secret:
                return False, f"entry {index}: signature missing while NOUS_KEY is set"
            prev = entry["hash"]
        return True, f"{len(entries)} entries, chain intact"
