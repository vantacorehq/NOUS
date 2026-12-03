import os, sys, tempfile, unittest
from unittest.mock import patch
sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
from nous.ledger import Ledger
from nous.report import analyze, LIT, DRIFT, DARK, Report
from nous.claims import judge, claim_hash
from nous.gate import evaluate
from nous.units import split
from nous import gitio
from nous.cli import main

SRC = "def transfer(amount, account):\n    if amount > account.balance:\n        raise ValueError('overdraft')\n    account.balance -= amount\n\ndef audit(log):\n    return [l for l in log if l.flagged]\n"
GOOD = "transfer refuses any amount larger than account balance by raising ValueError for overdraft, otherwise it subtracts amount from account.balance"
GOOD2 = "audit returns every entry from log whose flagged attribute is truthy, as a list comprehension over log"


class T(unittest.TestCase):
    def setUp(self):
        self._judge_env = patch.dict(os.environ, {"NOUS_JUDGE": ""})
        self._judge_env.start()
        self.addCleanup(self._judge_env.stop)
        self.d = tempfile.mkdtemp()
        os.makedirs(os.path.join(self.d, "core"))
        self.f = os.path.join(self.d, "core", "pay.py")
        open(self.f, "w").write(SRC)
        self.led = Ledger(self.d)

    def unit(self, name):
        return next(r.unit for r in analyze(self.d, self.led).rows if r.unit.name == name)

    def states(self):
        return {r.unit.name: r.state for r in analyze(self.d, self.led).rows}

    def test_splits_functions(self):
        self.assertEqual({u.name for u in split("a.py", SRC)}, {"transfer", "audit"})

    def test_class_methods_are_qualified_and_nested_functions_are_not_double_counted(self):
        source = (
            "class Wallet:\n"
            "    def debit(self, amount):\n"
            "        def check():\n"
            "            return amount > 0\n"
            "        return check()\n"
        )
        units = split("wallet.py", source)
        self.assertEqual([unit.name for unit in units], ["Wallet.debit"])
        self.assertEqual(units[0].key, "wallet.py::Wallet.debit")

    def test_decorators_are_part_of_the_unit_identity(self):
        first = split("worker.py", "@cache\ndef run():\n    return 1\n")[0]
        changed = split("worker.py", "@retry\ndef run():\n    return 1\n")[0]
        self.assertEqual(first.start, 1)
        self.assertIn("@cache", first.text)
        self.assertNotEqual(first.id, changed.id)

    def test_identity_ignores_trailing_whitespace_and_loc_counts_nonblank_lines(self):
        plain = split("worker.py", "def run():\n    return 1\n")[0]
        spaced = split("worker.py", "def run():\n    return 1   \n\n")[0]
        self.assertEqual(plain.id, spaced.id)
        self.assertEqual(plain.loc, 2)

    def test_invalid_python_fails_closed(self):
        with self.assertRaises(SyntaxError):
            split("broken.py", "def broken(:\n    pass\n")

    def test_external_judge_timeout_is_a_rejection(self):
        from subprocess import TimeoutExpired
        with patch.dict(os.environ, {"NOUS_JUDGE": "trusted-checker"}):
            with patch("nous.claims.subprocess.run", side_effect=TimeoutExpired("trusted-checker", 30)):
                accepted, reason = judge(SRC, GOOD)
        self.assertFalse(accepted)
        self.assertIn("could not complete", reason)

    def test_empty_analysis_has_zero_coverage_and_fails_gate(self):
        report = Report([])
        self.assertEqual(report.coverage, 0.0)
        self.assertTrue(evaluate(self.d, report))

    def test_cli_rejects_non_finite_percentages(self):
        with patch("sys.stderr"):
            self.assertEqual(main(["gate", "--min", "nan"]), 2)
            self.assertEqual(main(["gate", "--critical", "core/*=inf"]), 2)

    def test_standalone_source_tree_is_scanned_without_parent_git_discovery(self):
        self.assertEqual(gitio.tracked(self.d), ["core/pay.py"])

    def test_git_repository_enumeration_failure_fails_closed(self):
        os.makedirs(os.path.join(self.d, ".git"), exist_ok=True)
        with patch("nous.gitio.git", return_value=(128, "")):
            with self.assertRaisesRegex(ValueError, "cannot enumerate tracked source files"):
                gitio.tracked(self.d)

    def test_changed_files_fails_when_base_ref_cannot_be_resolved(self):
        with patch("nous.gitio.git", side_effect=[(128, ""), (128, "")]):
            with self.assertRaisesRegex(ValueError, "cannot diff against base ref"):
                gitio.changed_files(self.d, "missing-base")

    def test_source_reader_rejects_symlinks_and_path_traversal(self):
        outside = os.path.join(self.d, "outside.py")
        with open(outside, "w", encoding="utf-8") as stream:
            stream.write("def secret():\n    return 1\n")
        link = os.path.join(self.d, "core", "linked.py")
        os.symlink(outside, link)
        with self.assertRaisesRegex(ValueError, "symlink"):
            gitio.read(self.d, "core/linked.py")
        with self.assertRaisesRegex(ValueError, "unsafe source path"):
            gitio.read(self.d, "../outside.py")

    def test_oversized_source_is_not_silently_skipped(self):
        path = os.path.join(self.d, "core", "large.py")
        with open(path, "w", encoding="utf-8") as stream:
            stream.write("x" * 1_048_577)
        with self.assertRaisesRegex(ValueError, "1 MiB analysis limit"):
            gitio.read(self.d, "core/large.py")

    def test_lifecycle_dark_lit_drift(self):
        self.assertEqual(set(self.states().values()), {DARK})
        self.led.append(self.unit("transfer"), "ann@x.io", GOOD)
        self.assertEqual(self.states(), {"transfer": LIT, "audit": DARK})
        open(self.f, "w").write(SRC.replace("amount >", "amount >="))
        self.assertEqual(self.states()["transfer"], DRIFT)

    def test_moving_code_keeps_proof(self):
        self.led.append(self.unit("transfer"), "ann@x.io", GOOD)
        a, b = SRC.split("\n\n")
        open(self.f, "w").write("\n\n" + b + "\n\n" + a)
        self.assertEqual(self.states()["transfer"], LIT)

    def test_rubber_stamp_rejected(self):
        code = self.unit("transfer").text
        self.assertFalse(judge(code, "lgtm looks good to me")[0])
        self.assertFalse(judge(code, "this function is very good and does what it should do for everyone involved here")[0])
        self.assertTrue(judge(code, GOOD)[0])
        self.assertFalse(judge(code, GOOD, {claim_hash(GOOD)})[0])

    def test_tamper_detected(self):
        self.led.append(self.unit("transfer"), "a", GOOD)
        self.led.append(self.unit("audit"), "a", GOOD2)
        self.assertTrue(self.led.verify()[0])
        t = open(self.led.path).read().replace('"who": "a"', '"who": "mallory"', 1)
        open(self.led.path, "w").write(t)
        self.assertFalse(self.led.verify()[0])

    def test_gate(self):
        rep = analyze(self.d, self.led)
        self.assertTrue(evaluate(self.d, rep, minimum=50))
        self.assertTrue(evaluate(self.d, rep, critical=[("core/*", 100)]))
        self.assertFalse(evaluate(self.d, rep, minimum=0))
        self.led.append(self.unit("transfer"), "a", GOOD)
        self.led.append(self.unit("audit"), "a", GOOD2)
        self.assertFalse(evaluate(self.d, analyze(self.d, self.led), 100, [("core/*", 100)]))



    def test_ledger_reports_truncated_or_malformed_line(self):
        os.makedirs(os.path.dirname(self.led.path), exist_ok=True)
        with open(self.led.path, "w", encoding="utf-8") as stream:
            stream.write('{"v": 1}\n{"broken":\n')
        ok, message = self.led.verify()
        self.assertFalse(ok)
        self.assertIn("invalid JSON", message)

    def test_ledger_rejects_duplicate_json_keys(self):
        os.makedirs(os.path.dirname(self.led.path), exist_ok=True)
        with open(self.led.path, "w", encoding="utf-8") as stream:
            stream.write('{"v": 1, "v": 1}\n')
        ok, message = self.led.verify()
        self.assertFalse(ok)
        self.assertIn("duplicate JSON key", message)

    def test_ledger_refuses_symlinked_directory_and_file(self):
        outside_dir = tempfile.mkdtemp()
        os.symlink(outside_dir, self.led.dir)
        with self.assertRaisesRegex(ValueError, "symlinked .nous directory"):
            self.led.append(self.unit("transfer"), "reviewer", GOOD)
        os.unlink(self.led.dir)

        os.makedirs(self.led.dir, exist_ok=True)
        outside_file = os.path.join(outside_dir, "ledger.jsonl")
        with open(outside_file, "w", encoding="utf-8") as stream:
            stream.write("")
        os.symlink(outside_file, self.led.path)
        with self.assertRaisesRegex(ValueError, "symlinked ledger file"):
            self.led.append(self.unit("transfer"), "reviewer", GOOD)

    def test_signed_ledger_requires_key_for_verification(self):
        with patch.dict(os.environ, {"NOUS_KEY": "test-secret"}, clear=False):
            self.led.append(self.unit("transfer"), "reviewer", GOOD)
        with patch.dict(os.environ, {}, clear=True):
            ok, message = self.led.verify()
        self.assertFalse(ok)
        self.assertIn("NOUS_KEY is required", message)

    def test_signed_ledger_rejects_wrong_key(self):
        with patch.dict(os.environ, {"NOUS_KEY": "first-secret"}, clear=False):
            self.led.append(self.unit("transfer"), "reviewer", GOOD)
        with patch.dict(os.environ, {"NOUS_KEY": "wrong-secret"}, clear=False):
            ok, message = self.led.verify()
        self.assertFalse(ok)
        self.assertIn("signature invalid", message)

    def test_concurrent_appends_preserve_a_single_hash_chain(self):
        from concurrent.futures import ThreadPoolExecutor
        from hashlib import sha256
        from types import SimpleNamespace

        def append_one(index):
            unit_id = sha256(f"unit-{index}".encode()).hexdigest()
            unit = SimpleNamespace(
                id=unit_id,
                key=f"core/pay.py::unit_{index}",
                loc=index + 1,
            )
            claim = (
                f"Claim {index} verifies the recorded invariant with "
                "reproducible evidence and reviewer context."
            )
            self.led.append(unit, "reviewer", claim)

        with ThreadPoolExecutor(max_workers=8) as pool:
            list(pool.map(append_one, range(32)))

        ok, message = self.led.verify()
        self.assertTrue(ok, message)
        entries = self.led.entries()
        self.assertEqual(len(entries), 32)
        self.assertEqual(len({entry["hash"] for entry in entries}), 32)

    def test_verify_rejects_impossible_timestamp_even_with_recomputed_hash(self):
        import hashlib
        import json
        from nous.ledger import _canon

        unit = self.unit("transfer")
        self.led.append(
            unit,
            "reviewer",
            "This claim records a stable invariant with sufficient supporting evidence for future independent review.",
        )
        entry = self.led.entries()[0]
        entry["ts"] = "2026-99-99T00:00:00Z"
        body = {key: value for key, value in entry.items() if key != "hash"}
        entry["hash"] = hashlib.sha256(_canon(body)).hexdigest()
        with open(self.led.path, "w", encoding="utf-8") as stream:
            stream.write(json.dumps(entry, sort_keys=True) + "\n")

        ok, message = self.led.verify()
        self.assertFalse(ok)
        self.assertIn("invalid timestamp", message)

    def test_append_refuses_to_extend_corrupt_ledger(self):
        os.makedirs(os.path.dirname(self.led.path), exist_ok=True)
        with open(self.led.path, "w", encoding="utf-8") as stream:
            stream.write("{}\n")
        with self.assertRaisesRegex(ValueError, "invalid ledger"):
            self.led.append(self.unit("transfer"), "reviewer", GOOD)

    def test_external_judge_never_uses_shell(self):
        with patch.dict(os.environ, {"NOUS_JUDGE": "python -m judge_plugin"}, clear=False):
            with patch("nous.claims.subprocess.run") as run:
                run.return_value.returncode = 0
                self.assertTrue(judge(self.unit("transfer").text, GOOD)[0])
                self.assertIs(run.call_args.kwargs["shell"], False)
                self.assertEqual(run.call_args.args[0], ["python", "-m", "judge_plugin"])


    def test_analysis_fails_closed_on_tampered_ledger(self):
        self.led.append(self.unit("transfer"), "reviewer", GOOD)
        with open(self.led.path, encoding="utf-8") as stream:
            data = stream.read().replace('"who": "reviewer"', '"who": "attacker"')
        with open(self.led.path, "w", encoding="utf-8") as stream:
            stream.write(data)
        with self.assertRaisesRegex(ValueError, "ledger integrity check failed"):
            analyze(self.d, self.led)

if __name__ == "__main__":
    unittest.main()
