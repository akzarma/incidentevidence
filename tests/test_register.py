import copy
import itertools
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

from incidentevidence import MAX_BYTES, RegisterError, assess_register, loads_register

ROOT = Path(__file__).resolve().parents[1]
EXAMPLE = ROOT / "examples" / "tabletop.json"


def record():
    return json.loads(EXAMPLE.read_text())


class AssessmentTests(unittest.TestCase):
    def test_tabletop(self):
        r = assess_register(record())
        self.assertEqual(r["counts"], {"supported": 1, "not-supported": 1, "needs-human-review": 1})
        self.assertEqual(r["source_count"], 2)
        self.assertEqual(r["claims"][1]["reasons"], ["conflicting-evidence"])
        self.assertEqual([x["sensitivity"] for x in r["claims"]], ["internal", "restricted", "restricted"])

    def test_serialisation_consistency(self):
        self.assertEqual(loads_register(EXAMPLE.read_bytes()), assess_register(record()))
        self.assertEqual(loads_register(EXAMPLE.read_text()), assess_register(record()))

    def test_stable_with_reordered_input(self):
        d = record()
        before = copy.deepcopy(d)
        expected = assess_register(d)
        self.assertEqual(d, before)
        d["sources"].reverse()
        d["claims"].reverse()
        for c in d["claims"]:
            c["links"].reverse()
        self.assertEqual(assess_register(d), expected)

    def test_omits_raw_text_and_actor_and_reference(self):
        d = record()
        d["claims"][0]["summary"] = "PRIVATE DETAILS NOT FOR EXPORT"
        d["claims"][0]["review"]["by"] = "sensitive-identity"
        d["sources"][0]["reference"] = "confidential-reference"
        output = json.dumps(assess_register(d))
        for marker in ("PRIVATE DETAILS", "sensitive-identity", "confidential-reference", "scheduler"):
            self.assertNotIn(marker, output)

    def test_review_required_with_support(self):
        d = record()
        del d["claims"][0]["review"]
        claim = assess_register(d)["claims"][0]
        self.assertEqual(claim["status"], "needs-human-review")
        self.assertIn("no-recorded-review", claim["reasons"])

    def test_context_is_not_support(self):
        d = record()
        d["claims"][0]["links"][0]["stance"] = "context"
        self.assertEqual(assess_register(d)["claims"][0]["reasons"], ["context-only"])

    def test_no_evidence_is_not_a_rejection(self):
        d = record()
        d["claims"][0]["links"] = []
        claim = assess_register(d)["claims"][0]
        self.assertEqual(claim["status"], "needs-human-review")
        self.assertEqual(claim["reasons"], ["no-sources"])

    def test_source_added_after_review(self):
        d = record()
        d["sources"][0]["collected_at"] = "2026-03-01T22:00:00-03:00"
        self.assertIn("evidence-after-review", assess_register(d)["claims"][0]["reasons"])

    def test_equal_instants_with_offset(self):
        d = record()
        d["sources"][0]["collected_at"] = "2026-03-01T17:30:00+05:30"
        self.assertEqual(assess_register(d)["claims"][0]["status"], "supported")

    def test_stance_matrix(self):
        for stances in itertools.product(("supports", "contradicts", "context"), repeat=2):
            with self.subTest(stances=stances):
                d = record()
                c = d["claims"][0]
                c["links"] = [{"source_id": key, "stance": stance}
                              for key, stance in zip(("src-a", "src-b"), stances)]
                expected = "needs-human-review"
                if "supports" in stances and "contradicts" not in stances:
                    expected = "supported"
                if "contradicts" in stances and "supports" not in stances:
                    expected = "not-supported"
                self.assertEqual(assess_register(d)["claims"][0]["status"], expected)

    def test_context_inherits_highest_sensitivity(self):
        d = record()
        d["claims"][0]["links"].append({"source_id":"src-b","stance":"context"})
        self.assertEqual(assess_register(d)["claims"][0]["sensitivity"], "restricted")


class ValidationTests(unittest.TestCase):
    def test_duplicate_ids(self):
        for kind in ("sources", "claims"):
            with self.subTest(kind=kind):
                d = record()
                d[kind].append(d[kind][0])
                with self.assertRaisesRegex(RegisterError, "duplicate"):
                    assess_register(d)

    def test_duplicate_origin_reference(self):
        d = record()
        d["sources"][1].update(origin=d["sources"][0]["origin"], reference=d["sources"][0]["reference"])
        with self.assertRaisesRegex(RegisterError, "duplicate origin/reference"):
            assess_register(d)

    def test_unknown_reference(self):
        d = record()
        d["claims"][0]["links"][0]["source_id"] = "not-here"
        with self.assertRaisesRegex(RegisterError, "unknown source"):
            assess_register(d)

    def test_duplicate_link_not_additional_evidence(self):
        d = record()
        d["claims"][0]["links"].append({"source_id":"src-a","stance":"contradicts"})
        with self.assertRaisesRegex(RegisterError, "duplicate source in claim"):
            assess_register(d)

    def test_invalid_times(self):
        for s in ("2026-02-31T12:00:00Z", "2026-01-01", "2026-01-01T10:00:00",
                  "2026-02-01T00:00:00+09:60", "2026-02-01T00:00:00-00:00", "0001-01-01T00:00:00+23:00"):
            with self.subTest(s=s):
                d = record()
                d["sources"][0]["collected_at"] = s
                with self.assertRaises(RegisterError):
                    assess_register(d)

    def test_strict_schema(self):
        for field in ("version", "sources", "claims"):
            d = record()
            del d[field]
            with self.subTest(field=field), self.assertRaises(RegisterError):
                assess_register(d)
        for value in (True, "1", 1.0, 3):
            with self.subTest(value=value), self.assertRaises(RegisterError):
                assess_register(dict(record(), version=value))
        with self.assertRaisesRegex(RegisterError, "unexpected"):
            assess_register(dict(record(), extra="ignored?"))

    def test_unknown_sensitivity_cannot_downgrade(self):
        d = record()
        d["sources"][1]["sensitivity"] = "secret-level-4"
        with self.assertRaisesRegex(RegisterError, "sensitivity"):
            assess_register(d)

    def test_does_not_open_source_references(self):
        d = record()
        d["sources"][0]["reference"] = "/tmp/private/file"
        with self.assertRaisesRegex(RegisterError, "identifier"):
            assess_register(d)

    def test_unknown_stance(self):
        d = record()
        d["claims"][0]["links"][0]["stance"] = "maybe"
        with self.assertRaisesRegex(RegisterError, "stance"):
            assess_register(d)

    def test_syntax_and_size_errors(self):
        for raw in (b'{"version":1,"version":1}', b"incomplete ", b"\xff", " " * (MAX_BYTES + 1),
                    '{"version": NaN, "sources": [], "claims": []}', b'['*2000+b']'*2000):
            with self.subTest(size=len(raw)), self.assertRaises(RegisterError):
                loads_register(raw)

    def test_limits_and_types(self):
        for d in (dict(record(), sources={}), dict(record(), claims=[None]*10001)):
            with self.assertRaises(RegisterError):
                assess_register(d)
        d = record()
        d["claims"][0]["links"] *= 1001
        with self.assertRaisesRegex(RegisterError, "1000"):
            assess_register(d)

    def test_malformed_nested_input_rejected_without_data_echo(self):
        d = record()
        d["claims"][0]["review"] = {"by":"PRIVATE#NAME","at":"broken"}
        with self.assertRaises(RegisterError) as error:
            assess_register(d)
        self.assertNotIn("PRIVATE", str(error.exception))


class CliTests(unittest.TestCase):
    def run_cli(self, *args, data=b''):
        return subprocess.run([sys.executable, "-m", "incidentevidence", *args], input=data,
                              capture_output=True, check=False)

    def test_file_and_stdin(self):
        normal = self.run_cli(str(EXAMPLE))
        self.assertEqual(normal.returncode, 0)
        self.assertEqual(self.run_cli("-", data=EXAMPLE.read_bytes()).stdout, normal.stdout)
        self.assertEqual(json.loads(normal.stdout)["claim_count"], 3)

    def test_require_supported(self):
        check = self.run_cli("--require-supported", str(EXAMPLE))
        self.assertEqual(check.returncode, 1)
        self.assertEqual(json.loads(check.stdout)["counts"]["not-supported"], 1)
        d = record()
        d["claims"] = d["claims"][:1]
        self.assertEqual(self.run_cli("--require-supported","-",data=json.dumps(d).encode()).returncode, 0)
        d["claims"] = []
        self.assertEqual(self.run_cli("--require-supported","-",data=json.dumps(d).encode()).returncode, 1)

    def test_unreadable_or_invalid_inputs(self):
        with tempfile.TemporaryDirectory() as td:
            missing = self.run_cli(str(Path(td) / "not-present.json"))
            self.assertEqual(missing.returncode, 2)
        broken = self.run_cli("-", data=b"private-marker")
        self.assertEqual(broken.returncode, 2)
        self.assertEqual(broken.stdout, b"")
        self.assertNotIn(b"private-marker", broken.stderr)


if __name__ == "__main__":
    unittest.main()
