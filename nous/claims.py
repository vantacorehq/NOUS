"""The anti-rubber-stamp check for NOUS attestations."""
import hashlib
import json
import os
import re
import shlex
import subprocess

KW = set("""self return import from class def none true false elif else while with yield lambda
pass break continue raise except finally assert global nonlocal print this const function var let
async await static void public private int string bool float double char long main args kwargs""".split())


def idents(text):
    return {w for w in re.findall(r"[A-Za-z_][A-Za-z0-9_]{3,}", text) if w.lower() not in KW}


def judge(code, claim, used=frozenset()):
    if len(claim.split()) < 12:
        return False, "explanation too short — say what it does, why, and what breaks it (>= 12 words)"
    ids = idents(code)
    need = min(2, len(ids))
    hit = {i for i in ids if re.search(r"\\b" + re.escape(i) + r"\\b", claim)}
    if len(hit) < need:
        return False, f"your explanation never touches the code; mention >= {need} of: {sorted(ids)[:6]}"
    if claim_hash(claim) in used:
        return False, "that exact explanation was already used for another unit"
    configured = os.environ.get("NOUS_JUDGE")
    if configured:
        try:
            command = shlex.split(configured)
            if not command:
                return False, "NOUS_JUDGE is empty"
            result = subprocess.run(
                command,
                shell=False,
                input=json.dumps({"code": code, "claim": claim}),
                capture_output=True,
                text=True,
                timeout=30,
                check=False,
            )
        except (OSError, ValueError, subprocess.TimeoutExpired) as exc:
            return False, f"interrogator could not complete: {type(exc).__name__}"
        if result.returncode != 0:
            detail = (result.stdout or result.stderr).strip()[:300]
            return False, "interrogator rejected the claim" + (f": {detail}" if detail else "")
    return True, "ok"


def claim_hash(claim):
    return hashlib.sha256(" ".join(claim.lower().split()).encode()).hexdigest()
