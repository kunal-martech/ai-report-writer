"""Tests for the validator QA fixes: number words, no date exception, direction window, links/HTML,
forecasts and causes, structure, zero facts. Eval per-type counts are pinned at the bottom."""
import os
import unittest

from ai_report_writer.evals import load_cases, run_eval
from ai_report_writer.validator import FAILURE_TYPES, failure_types, validate
from tests.helpers import ROOT, SECTIONS, good_draft, small_factset


def types(draft, fs=None):
    return failure_types(validate(draft, fs or small_factset()))


def with_sentence(s):
    return good_draft("Clicks fell {{F2}} and impressions rose {{F3}}. " + s)


class NumberWords(unittest.TestCase):
    def test_each_word_flagged(self):
        words = ("zero two three seven ten twelve twenty thirty ninety hundred thousand million dozen half double "
                 "triple percent").split()
        for w in words:
            self.assertEqual(types(with_sentence("About %s of it moved." % w)), {"raw_digit"}, w)

    def test_per_cent_two_words(self):
        self.assertEqual(types(with_sentence("About a per cent of it moved.")), {"raw_digit"})

    def test_case_insensitive_and_plurals(self):
        self.assertEqual(types(with_sentence("Hundreds of pages moved.")), {"raw_digit"})
        self.assertEqual(types(with_sentence("Doubled in size.")), {"raw_digit"})

    def test_unicode_fraction(self):
        self.assertEqual(types(with_sentence("About ½ of it moved.")), {"raw_digit"})

    def test_unicode_digit_and_roman_numeral(self):
        self.assertIn("raw_digit", types(with_sentence("About ٥ of it moved.")))
        self.assertIn("raw_digit", types(with_sentence("About Ⅷ of it moved.")))

    def test_no_false_positives_on_substrings(self):
        self.assertEqual(types(with_sentence("Someone often checks the tone, the stone and the bone.")), set())
        self.assertEqual(types(with_sentence("Halfway through, the tenth and the tenet were fine.")), set())

    def test_one_alone_flagged(self):
        self.assertEqual(types(with_sentence("One query moved.")), {"raw_digit"})
        self.assertEqual(types(with_sentence("The page is on page one.")), {"raw_digit"})

    def test_one_of_and_no_one_allowed(self):
        self.assertEqual(types(with_sentence("One of the pages moved and no one is sure why.")), set())
        self.assertEqual(types(with_sentence("We checked one of them.")), set())

    def test_percent_sign_without_digit(self):
        self.assertEqual(types(with_sentence("A small % move.")), {"raw_digit"})

    def test_placeholders_still_fine(self):
        self.assertEqual(types(good_draft()), set())


class DateException(unittest.TestCase):
    def test_dates_are_raw_digits(self):
        for d in ("on 3 Dec 2026", "on 31 Jan 2027", "on 3 Dec"):
            self.assertEqual(types(with_sentence("Pulled " + d + ".")), {"raw_digit"}, d)


class DirectionWords(unittest.TestCase):
    def test_up_words_on_down_fact(self):
        for w in ("soared", "surged", "up", "growth in", "gaining", "an increase of"):
            self.assertEqual(types(good_draft("Clicks %s {{F2}} this month." % w)), {"direction"}, w)

    def test_down_words_on_up_fact(self):
        for w in ("plummeted", "slumped", "down", "a loss of", "losing", "a decline of", "a drop of",
                  "a decrease of"):
            self.assertEqual(types(good_draft("Impressions %s {{F3}} this month." % w)), {"direction"}, w)

    def test_matching_new_words_pass(self):
        self.assertEqual(types(good_draft("Clicks plummeted {{F2}} while impressions soared {{F3}}.")), set())
        self.assertEqual(types(good_draft("There was a decline of {{F2}} and growth of {{F3}}.")), set())

    def test_nearest_word_wins_across_comma(self):
        # 'rose' is a distant up word; 'fell' is nearest to {{F2}}
        self.assertEqual(types(good_draft("Impressions rose, and clicks fell, which is {{F2}}.")), set())
        # nearest word to {{F2}} is 'rose' even though a comma intervenes
        self.assertEqual(types(good_draft("Clicks fell earlier but then rose, as shown by {{F2}}.")), {"direction"})

    def test_window_limit_eight_tokens(self):
        near = "Clicks rose a b c d e f g {{F2}}."      # 'rose' is 8 tokens before
        far = "Clicks rose a b c d e f g h {{F2}}."     # 9 tokens before: out of range
        self.assertEqual(types(good_draft(near)), {"direction"})
        self.assertEqual(types(good_draft(far)), set())

    def test_does_not_cross_sentence(self):
        self.assertEqual(types(good_draft("Clicks rose. The change was {{F2}}.")), set())

    def test_follow_up_and_break_down_ignored(self):
        self.assertEqual(types(good_draft("Please follow up on {{F2}}, and break down {{F3}} by page.")), set())

    def test_negation_is_unclear(self):
        for s in ("Clicks did not rise {{F2}}.", "There was no increase of {{F3}}.", "Clicks never fell by {{F3}}.",
                  "Clicks didn't drop by {{F2}}."):
            self.assertEqual(types(good_draft(s)), {"direction_unclear"}, s)

    def test_negation_far_from_verb_is_not_unclear(self):
        self.assertEqual(types(good_draft("Not all is lost, but clicks fell {{F2}}.")), set())

    def test_zero_fact_with_direction_word(self):
        self.assertEqual(types(good_draft("Queries rose by {{F5}}.")), {"direction"})
        self.assertEqual(types(good_draft("Queries fell by {{F5}}.")), {"direction"})

    def test_zero_fact_text_kind_not_checked(self):
        self.assertEqual(types(good_draft("Clicks fell {{F2}} for {{F1}}.")), set())

    def test_verb_binds_to_first_number_after_it(self):
        self.assertEqual(types(good_draft("Clicks fell {{F2}} and {{F5}} queries appeared.")), set())


class LinksAndHtml(unittest.TestCase):
    def test_each_form(self):
        for s in ("See https://x.com now.", "See http://x.com now.", "Visit www.x.com today.",
                  "See [report](page).", "A <b>bold</b> claim.", "Clicks -> up.", "a > b"):
            self.assertIn("link_or_html", types(with_sentence(s)), s)

    def test_plain_text_ok(self):
        self.assertEqual(types(with_sentence("Visit the website for the report.")), set())


class ForecastsAndCauses(unittest.TestCase):
    def test_forecasts(self):
        for s in ("Clicks will increase.", "Traffic will grow.", "Rankings will improve.", "Clicks will rise.",
                  "Pages will rank.", "Clicks will double.", "Clicks are expected to recover.", "We promise a lift.",
                  "Clicks should reach a new high.", "The site is set to climb."):
            self.assertIn("guarantee", types(with_sentence(s)), s)   # 'double' is also a number word

    def test_plain_will_is_fine(self):
        self.assertEqual(types(with_sentence("We will review this with you.")), set())

    def test_causes(self):
        for s in ("It happened because of seasonality.", "It is due to a change.", "It was caused by an update.",
                  "Thanks to the team it moved.", "As a result of the audit it moved."):
            self.assertEqual(types(with_sentence(s)), {"unsupported_cause"}, s)

    def test_cause_questions_ok(self):
        self.assertEqual(types(with_sentence("Possible factors to check are content updates.")), set())


class Structure(unittest.TestCase):
    def test_stray_braces(self):
        for s in ("See {oops here.", "See oops} here.", "See {{F2} here.", "See {{{F2}}} here."):
            self.assertIn("malformed_placeholder", types(with_sentence(s)), s)

    def test_double_percent(self):
        self.assertEqual(types(good_draft("Clicks fell {{F2}}% this month.")), {"malformed_placeholder"})

    def test_preamble_rejected(self):
        self.assertEqual(types("Here is the report:\n\n" + good_draft()), {"bad_structure"})

    def test_must_start_with_first_heading(self):
        d = good_draft().replace("## Summary", "## What to watch", 1)
        self.assertIn("bad_structure", types(d))

    def test_order(self):
        d = good_draft().replace("## What went well", "## TMP").replace("## What to watch", "## What went well") \
            .replace("## TMP", "## What to watch")
        self.assertEqual(types(d), {"bad_structure"})

    def test_unknown_heading(self):
        d = good_draft().replace("## Next steps", "## Extras\n- None.\n\n## Next steps")
        self.assertEqual(types(d), {"bad_structure"})

    def test_other_level_heading_rejected(self):
        self.assertIn("bad_structure", types(good_draft().replace("## Next steps", "# Next steps")))

    def test_duplicate_heading(self):
        self.assertIn("bad_structure", types(good_draft() + "\n## Summary\n- again.\n"))

    def test_missing_section_still_reported(self):
        d = good_draft().replace("## What to watch", "### What to watch")
        self.assertIn("missing_section", types(d))

    def test_clean_draft_has_clean_structure(self):
        self.assertEqual(types(good_draft()), set())

    def test_leading_blank_lines_ok(self):
        self.assertEqual(types("\n\n" + good_draft()), set())


class DirectionNounAndClause(unittest.TestCase):
    def test_noun_gain_loss_after_figure_passes(self):
        d = good_draft() + "- Follow up on the {{F1}} click loss, then break down the {{F2}} gain by page and drill down into {{F3}}.\n"
        self.assertNotIn("direction", types(d))

    def test_real_direction_claim_near_comma_still_fails(self):
        fs = small_factset()
        ids = [f.id for f in fs.facts if f.kind == "number" and f.sign != 0]
        self.assertTrue(ids)
        d = good_draft() + "- Overall, clicks rose by {{%s}} in the period.\n" % ids[0]
        f = fs.by_id[ids[0]]
        if f.sign > 0:
            d = d.replace("rose by", "fell by")
        self.assertIn("direction", types(d))


class EvalCounts(unittest.TestCase):
    """Expected case count per failure type in evals/cases (positives = TP + FN)."""
    EXPECTED_N = {
        "raw_digit": 15, "unknown_id": 3, "direction": 5, "direction_unclear": 3, "missing_section": 3,
        "bad_structure": 3, "length": 3, "banned_word": 3, "guarantee": 4, "unsupported_cause": 3,
        "link_or_html": 3, "malformed_placeholder": 3, "missing_caveat": 2, "pii_leak": 3,
    }

    def test_per_type_counts(self):
        cases = load_cases(os.path.join(ROOT, "evals", "cases"))
        stats, mism = run_eval(cases)
        self.assertEqual(mism, [])
        self.assertEqual(set(self.EXPECTED_N), set(FAILURE_TYPES))
        got = {t: s["tp"] + s["fn"] for t, s in stats.items()}
        self.assertEqual(got, self.EXPECTED_N)
        self.assertEqual(len(cases), 62)


if __name__ == "__main__":
    unittest.main()
