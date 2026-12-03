"""Append-only, hash-chained, optionally HMAC-signed understanding ledger."""
import hashlib
import hmac
import json
import os
import re
import time
from datetime import datetime

try:
    import fcntl
except ImportError:  # pragma: no cover - exercised on Windows
    fcntl = None
    try:
        import msvcrt
    except ImportError:
        msvcrt = None
else:
    msvcrt = None

from .claims import claim_hash


def _lock_fd(fd, exclusive):
    if fcntl is not None:
        fcntl.flock(fd, fcntl.LOCK_EX if exclusive else fcntl.LOCK_SH)
    elif msvcrt is not None:
        os.lseek(fd, 0, os.SEEK_SET)
        mode = msvcrt.LK_LOCK if exclusive else msvcrt.LK_RLCK
        msvcrt.locking(fd, mode, 1)


def _unlock_fd(fd):
    if fcntl is not None:
        fcntl.flock(fd, fcntl.LOCK_UN)
    elif msvcrt is not None:
        os.lseek(fd, 0, os.SEEK_SET)
        msvcrt.locking(fd, msvcrt.LK_UNLCK, 1)

GENESIS = "0" * 64


def _canon(value):
    return json.dumps(value, sort_keys=True, separators=(",", ":")).encode("utf-8")


def _unique_json_object(pairs):
    """Reject duplicate JSON keys instead of accepting parser-dependent meaning."""
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError(f"duplicate JSON key: {key}")
        result[key] = value
    return result


class Ledger:
    def __init__(self, root):
        self.dir = os.path.join(root, ".nous")
        self.path = os.path.join(self.dir, "ledger.jsonl")

    def _check_paths(self):
        root_real = os.path.realpath(os.path.dirname(self.dir) or ".")
        expected_dir = os.path.join(root_real, ".nous")
        if os.path.islink(self.dir):
            raise ValueError("refusing symlinked .nous directory")
        if os.path.exists(self.dir) and not os.path.isdir(self.dir):
            raise ValueError(".nous path is not a directory")
        if os.path.realpath(self.dir) != expected_dir:
            raise ValueError(".nous directory escapes repository root")
        if os.path.islink(self.path):
            raise ValueError("refusing symlinked ledger file")
        if os.path.exists(self.path) and not os.path.isfile(self.path):
            raise ValueError("ledger path is not a regular file")

    def _read_entries_fd(self, fd):
        os.lseek(fd, 0, os.SEEK_SET)
        result = []
        with os.fdopen(os.dup(fd), "r", encoding="utf-8") as stream:
            for line_number, line in enumerate(stream, 1):
                if not line.strip():
                    continue
                try:
                    entry = json.loads(line, object_pairs_hook=_unique_json_object)
                except (json.JSONDecodeError, ValueError) as exc:
                    raise ValueError(f"ledger line {line_number}: invalid JSON: {exc}") from exc
                if not isinstance(entry, dict):
                    raise ValueError(f"ledger line {line_number}: entry must be an object")
                result.append(entry)
        return result

    def entries(self):
        self._check_paths()
        if not os.path.exists(self.path):
            return []
        flags = os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0)
        fd = os.open(self.path, flags)
        locked = False
        try:
            _lock_fd(fd, exclusive=False)
            locked = True
            return self._read_entries_fd(fd)
        finally:
            try:
                if locked:
                    _unlock_fd(fd)
            finally:
                os.close(fd)

    def used_claims(self):
        entries = self.entries()
        ok, message = self._verify_entries(entries)
        if not ok:
            raise ValueError(f"invalid ledger: {message}")
        return {entry["claim_hash"] for entry in entries}

    def append(self, unit, who, claim):
        self._check_paths()
        os.makedirs(self.dir, exist_ok=True)
        self._check_paths()
        if not isinstance(who, str) or not who.strip():
            raise ValueError("reviewer identity must be a non-empty string")
        if not isinstance(claim, str) or len(claim.split()) < 12:
            raise ValueError("claim must contain at least 12 words")
        if not isinstance(unit.id, str) or not re.fullmatch(r"[0-9a-f]{64}", unit.id):
            raise ValueError("unit identity must be a SHA-256 digest")
        if not isinstance(unit.key, str) or not unit.key or not isinstance(unit.loc, int) or isinstance(unit.loc, bool) or unit.loc < 1:
            raise ValueError("unit metadata is invalid")
        flags = os.O_RDWR | os.O_CREAT | os.O_APPEND | getattr(os, "O_NOFOLLOW", 0)
        fd = os.open(self.path, flags, 0o600)
        locked = False
        try:
            _lock_fd(fd, exclusive=True)
            locked = True
            try:
                existing = self._read_entries_fd(fd)
            except (OSError, UnicodeError, ValueError) as exc:
                raise ValueError(f"refusing to append to invalid ledger: {exc}") from exc
            ok, message = self._verify_entries(existing)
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
            with os.fdopen(os.dup(fd), "a", encoding="utf-8", newline="\n") as stream:
                stream.write(json.dumps(body, sort_keys=True, ensure_ascii=False) + "\n")
                stream.flush()
                os.fsync(stream.fileno())
            return body
        finally:
            try:
                if locked:
                    _unlock_fd(fd)
            finally:
                os.close(fd)

    def verify(self):
        try:
            entries = self.entries()
        except (OSError, UnicodeError, ValueError) as exc:
            return False, f"ledger cannot be read: {exc}"
        return self._verify_entries(entries)

    def _verify_entries(self, entries):
        prev = GENESIS
        secret = os.environ.get("NOUS_KEY")
        for index, entry in enumerate(entries, 1):
            required = {"v", "unit", "key", "loc", "who", "claim", "claim_hash", "ts", "prev", "hash"}
            if not required.issubset(entry):
                return False, f"entry {index}: required fields missing"
            if type(entry.get("v")) is not int or entry["v"] != 1:
                return False, f"entry {index}: unsupported format version"
            if any(not isinstance(entry.get(field), str) or not entry[field] for field in ("unit", "key", "who", "claim", "claim_hash", "ts", "prev", "hash")):
                return False, f"entry {index}: invalid string fields"
            if not re.fullmatch(r"[0-9a-f]{64}", entry["unit"]):
                return False, f"entry {index}: invalid unit digest"
            if not re.fullmatch(r"[0-9a-f]{64}", entry["claim_hash"]):
                return False, f"entry {index}: invalid claim digest"
            if not re.fullmatch(r"[0-9a-f]{64}", entry["prev"]) or not re.fullmatch(r"[0-9a-f]{64}", entry["hash"]):
                return False, f"entry {index}: invalid hash field"
            if not isinstance(entry.get("loc"), int) or isinstance(entry["loc"], bool) or entry["loc"] < 1:
                return False, f"entry {index}: invalid source line count"
            if not re.fullmatch(r"\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}Z", entry["ts"]):
                return False, f"entry {index}: invalid timestamp"
            try:
                datetime.strptime(entry["ts"], "%Y-%m-%dT%H:%M:%SZ")
            except ValueError:
                return False, f"entry {index}: invalid timestamp"
            if len(entry["claim"].split()) < 12:
                return False, f"entry {index}: claim is too short"
            body = {key: value for key, value in entry.items() if key != "hash"}
            if body["prev"] != prev:
                return False, f"entry {index}: chain broken (history was rewritten)"
            if claim_hash(body["claim"]) != body["claim_hash"]:
                return False, f"entry {index}: claim hash mismatch"
            if hashlib.sha256(_canon(body)).hexdigest() != entry["hash"]:
                return False, f"entry {index}: contents were tampered with"
            signature = body.get("sig")
            if signature is not None:
                if not isinstance(signature, str) or not re.fullmatch(r"[0-9a-f]{64}", signature):
                    return False, f"entry {index}: invalid signature field"
                if not secret:
                    return False, f"entry {index}: NOUS_KEY is required to verify its signature"
                unsigned = dict(body)
                unsigned.pop("sig")
                expected = hmac.new(secret.encode(), _canon(unsigned), hashlib.sha256).hexdigest()
                if not hmac.compare_digest(signature, expected):
                    return False, f"entry {index}: signature invalid"
            elif secret:
                return False, f"entry {index}: signature missing while NOUS_KEY is set"
            prev = entry["hash"]
        return True, f"{len(entries)} entries, chain intact"
