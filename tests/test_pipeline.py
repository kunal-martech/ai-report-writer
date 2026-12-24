import unittest

from ai_report_writer.models import MockModel, ModelOutput
from ai_report_writer.pipeline import run_pipeline
from tests.helpers import good_draft, small_factset


class Scripted:
    """Fake model that returns scripted outputs and records prompts."""
    def __init__(self, outputs):
        self.outputs, self.prompts = list(outputs), []

    def generate(self, system, user):
        self.prompts.append(user)
        o = self.outputs.pop(0)
        return o if isinstance(o, ModelOutput) else ModelOutput(o)


BAD = good_draft("Clicks rose {{F2}} by 12 percent.")


class RetryLoop(unittest.TestCase):
    def test_first_attempt_ok_makes_one_call(self):
        m = Scripted([good_draft()])
        r = run_pipeline(m, small_factset())
        self.assertTrue(r.ok)
        self.assertEqual(len(r.attempts), 1)

    def test_retry_then_pass(self):
        m = Scripted([BAD, good_draft()])
        r = run_pipeline(m, small_factset())
        self.assertTrue(r.ok)
        self.assertEqual(len(r.attempts), 2)
        self.assertTrue(r.attempts[0].errors)

    def test_errors_fed_back_in_second_prompt(self):
        m = Scripted([BAD, good_draft()])
        run_pipeline(m, small_factset())
        self.assertNotIn("FAILED THESE CHECKS", m.prompts[0])
        self.assertIn("FAILED THESE CHECKS", m.prompts[1])
        self.assertIn("raw_digit", m.prompts[1])
        self.assertIn("direction", m.prompts[1])

    def test_at_most_two_retries(self):
        m = Scripted([BAD, BAD, BAD, good_draft()])
        r = run_pipeline(m, small_factset())
        self.assertFalse(r.ok)
        self.assertEqual(len(r.attempts), 3)
        self.assertEqual(len(m.outputs), 1)  # the fourth output was never requested

    def test_third_attempt_can_pass(self):
        r = run_pipeline(Scripted([BAD, BAD, good_draft()]), small_factset())
        self.assertTrue(r.ok)
        self.assertEqual(len(r.attempts), 3)

    def test_max_retries_zero(self):
        r = run_pipeline(Scripted([BAD]), small_factset(), max_retries=0)
        self.assertFalse(r.ok)
        self.assertEqual(len(r.attempts), 1)

    def test_failed_result_keeps_last_draft_and_errors(self):
        r = run_pipeline(Scripted([BAD, BAD, BAD]), small_factset())
        self.assertEqual(r.draft, BAD)
        self.assertTrue(r.errors)

    def test_max_tokens_counts_as_failed_attempt(self):
        m = Scripted([ModelOutput(good_draft(), "max_tokens"), good_draft()])
        r = run_pipeline(m, small_factset())
        self.assertTrue(r.ok)
        self.assertEqual(len(r.attempts), 2)
        self.assertIn("max_tokens", r.attempts[0].errors[0])

    def test_empty_output_counts_as_failed_attempt(self):
        m = Scripted(["   ", good_draft()])
        r = run_pipeline(m, small_factset())
        self.assertEqual(len(r.attempts), 2)
        self.assertIn("empty", r.attempts[0].errors[0])

    def test_all_empty_gives_empty_draft(self):
        r = run_pipeline(Scripted(["", "", ""]), small_factset())
        self.assertFalse(r.ok)
        self.assertEqual(r.draft, "")

    def test_notes_reach_prompt_and_are_masked(self):
        m = Scripted([good_draft()])
        run_pipeline(m, small_factset(), notes="Moved the blog. Contact bo@x.com")
        self.assertIn("Moved the blog", m.prompts[0])
        self.assertNotIn("bo@x.com", m.prompts[0])

    def test_caveat_instruction_in_prompt(self):
        m = Scripted([good_draft()] * 3)
        run_pipeline(m, small_factset(["row_cap"]))
        self.assertIn("REQUIRED CAVEAT", m.prompts[0])


class MockBehaviour(unittest.TestCase):
    def facts(self):
        from ai_report_writer.csvio import read_table
        from ai_report_writer.facts import build_facts
        import os
        from tests.helpers import SAMPLES
        t = lambda n: read_table(os.path.join(SAMPLES, n))
        return build_facts(t("current-Queries.csv"), t("previous-Queries.csv"), t("current-Pages.csv"),
                           t("previous-Pages.csv"), "Example Shoes")

    def test_flaky_fails_then_passes(self):
        fs = self.facts()
        r = run_pipeline(MockModel(fs, "flaky"), fs)
        self.assertTrue(r.ok)
        self.assertEqual(len(r.attempts), 2)
        kinds = " ".join(r.attempts[0].errors)
        self.assertIn("raw_digit", kinds)
        self.assertIn("direction", kinds)

    def test_clean_passes_first_time(self):
        fs = self.facts()
        r = run_pipeline(MockModel(fs, "clean"), fs)
        self.assertEqual(len(r.attempts), 1)

    def test_stubborn_never_passes(self):
        fs = self.facts()
        r = run_pipeline(MockModel(fs, "stubborn"), fs)
        self.assertFalse(r.ok)
        self.assertEqual(len(r.attempts), 3)
        self.assertIn("unknown_id", " ".join(r.errors))

    def test_mock_is_deterministic(self):
        fs = self.facts()
        a = run_pipeline(MockModel(fs, "flaky"), fs)
        b = run_pipeline(MockModel(fs, "flaky"), fs)
        self.assertEqual([x.text for x in a.attempts], [x.text for x in b.attempts])

    def test_mock_rejects_unknown_mode(self):
        with self.assertRaises(ValueError):
            MockModel(small_factset(), "weird")

    def test_mock_includes_caveat_when_flagged(self):
        from ai_report_writer.facts import FactSet
        fs = small_factset(["row_cap"])
        r = run_pipeline(MockModel(fs, "clean"), fs)
        self.assertTrue(r.ok, r.errors)

    def test_mock_survives_sparse_facts(self):
        from ai_report_writer.facts import FactSet
        fs = FactSet()
        fs.add("client.name", "client", "Acme", kind="text")
        r = run_pipeline(MockModel(fs, "clean"), fs)
        self.assertTrue(r.ok, r.errors)


if __name__ == "__main__":
    unittest.main()
