import json
import os
import unittest

from ai_report_writer.evals import format_report, load_cases, run_eval
from ai_report_writer.validator import FAILURE_TYPES
from tests.helpers import ROOT, TmpDirMixin, good_draft, small_factset

CASES = os.path.join(ROOT, "evals", "cases")
# Known validator misses kept in the eval set on purpose (case id -> failure type with the false positive).
KNOWN_MISSES = {"clean-noun-gain-loss-before-number": "direction"}


class Eval(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.cases = load_cases(CASES)
        cls.stats, cls.mismatches = run_eval(cls.cases)

    def test_at_least_twelve_cases(self):
        self.assertGreaterEqual(len(self.cases), 12)

    def test_every_failure_type_has_a_case(self):
        covered = {t for c in self.cases for t in c["expected"]}
        self.assertEqual(covered, set(FAILURE_TYPES))

    def test_has_clean_cases(self):
        self.assertGreaterEqual(sum(1 for c in self.cases if not c["expected"]), 3)

    def test_no_mismatches(self):
        self.assertEqual({m[0] for m in self.mismatches}, set(KNOWN_MISSES))

    def test_only_known_misses(self):
        for t, s in self.stats.items():
            self.assertEqual((s["fp"], s["fn"]), (1 if t in KNOWN_MISSES.values() else 0, 0), t)

    def test_report_lists_each_type(self):
        text = format_report(self.cases, self.stats, self.mismatches)
        for t in FAILURE_TYPES:
            self.assertIn(t, text)

    def test_deterministic(self):
        self.assertEqual(run_eval(self.cases)[0], self.stats)


class EvalMismatchDetection(unittest.TestCase):
    def test_wrong_expectation_is_reported(self):
        case = {"id": "x", "facts": small_factset().to_dict(), "draft": good_draft("Clicks fell 5."),
                "expected": []}
        stats, mism = run_eval([case])
        self.assertEqual(len(mism), 1)
        self.assertEqual(stats["raw_digit"]["fp"], 1)

    def test_missed_failure_counts_as_fn(self):
        case = {"id": "x", "facts": small_factset().to_dict(), "draft": good_draft(), "expected": ["guarantee"]}
        stats, _ = run_eval([case])
        self.assertEqual(stats["guarantee"]["fn"], 1)

    def test_precision_na_when_nothing_predicted(self):
        case = {"id": "x", "facts": small_factset().to_dict(), "draft": good_draft(), "expected": []}
        stats, mism = run_eval([case])
        self.assertIn("n/a", format_report([case], stats, mism))


if __name__ == "__main__":
    unittest.main()
