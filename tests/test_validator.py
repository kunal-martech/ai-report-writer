import unittest

from ai_report_writer.validator import (failure_types, parse_sections, validate, word_count, FAILURE_TYPES)
from tests.helpers import good_draft, small_factset, SECTIONS, FILLER


def types(draft, fs=None):
    return failure_types(validate(draft, fs or small_factset()))


class Clean(unittest.TestCase):
    def test_good_draft_passes(self):
        self.assertEqual(validate(good_draft(), small_factset()), [])

    def test_fourteen_failure_types_defined(self):
        self.assertEqual(len(FAILURE_TYPES), 14)

    def test_parse_sections_order(self):
        names = [t for t, _ in parse_sections(good_draft())]
        self.assertEqual(names, ["Summary", "What went well", "What to watch", "Next steps"])

    def test_word_count_counts_placeholder_as_one(self):
        self.assertEqual(word_count("a {{F1}} b"), 3)


class RawDigit(unittest.TestCase):
    def test_plain_digit(self):
        self.assertEqual(types(good_draft("Clicks fell 12 percent.")), {"raw_digit"})

    def test_percent(self):
        self.assertIn("raw_digit", types(good_draft("Clicks fell {{F2}}, about 5%.")))

    def test_digit_in_q4(self):
        self.assertEqual(types(good_draft("Clicks fell {{F2}} after a slow Q4.")), {"raw_digit"})

    def test_digit_in_h1(self):
        self.assertEqual(types(good_draft("Clicks fell {{F2}} compared with H1.")), {"raw_digit"})

    def test_digit_in_word_like_b2b(self):
        self.assertEqual(types(good_draft("Clicks fell {{F2}} for B2B pages.")), {"raw_digit"})

    def test_year_alone_flagged(self):
        self.assertEqual(types(good_draft("Clicks fell {{F2}} versus 2025.")), {"raw_digit"})

    def test_hash_one_flagged(self):
        self.assertIn("raw_digit", types(good_draft("Clicks fell {{F2}}, still #1 for us.")))

    def test_numbered_list_flagged(self):
        self.assertIn("raw_digit", types(good_draft() + "1. Do a thing.\n"))

    def test_date_no_longer_allowed(self):
        self.assertEqual(types(good_draft("Clicks fell {{F2}} in the export pulled on 3 Dec 2026.")), {"raw_digit"})

    def test_date_two_digit_day_flagged(self):
        self.assertEqual(types(good_draft("Clicks fell {{F2}} as of 31 Jan 2027.")), {"raw_digit"})

    def test_date_without_year_flagged(self):
        self.assertEqual(types(good_draft("Clicks fell {{F2}} on 3 Dec.")), {"raw_digit"})

    def test_date_wrong_format_flagged(self):
        self.assertEqual(types(good_draft("Clicks fell {{F2}} on 2026-12-03.")), {"raw_digit"})

    def test_date_full_month_name_flagged(self):
        self.assertEqual(types(good_draft("Clicks fell {{F2}} on 3 December 2026.")), {"raw_digit"})

    def test_digits_inside_placeholders_not_flagged(self):
        self.assertNotIn("raw_digit", types(good_draft("Clicks fell {{F2}} and {{F5}} appeared.")))


class UnknownId(unittest.TestCase):
    def test_id_not_in_table(self):
        self.assertEqual(types(good_draft("Clicks fell {{F2}}; see {{F99}}.")), {"unknown_id"})

    def test_spaced_placeholder_rejected(self):
        self.assertEqual(types(good_draft("Clicks fell {{ F2 }}.")), {"unknown_id"})

    def test_lowercase_id_rejected(self):
        self.assertEqual(types(good_draft("Clicks fell {{f2}}.")), {"unknown_id"})

    def test_leading_zero_id_rejected(self):
        self.assertEqual(types(good_draft("Clicks fell {{F02}}.")), {"unknown_id"})

    def test_non_id_placeholder_rejected(self):
        self.assertEqual(types(good_draft("Clicks fell {{client}}.")), {"unknown_id"})


class Direction(unittest.TestCase):
    def test_up_word_on_down_fact(self):
        self.assertEqual(types(good_draft("Clicks rose {{F2}} this month.")), {"direction"})

    def test_down_word_on_up_fact(self):
        self.assertEqual(types(good_draft("Impressions fell {{F3}} this month.")), {"direction"})

    def test_correct_directions_pass(self):
        self.assertEqual(types(good_draft("Clicks fell {{F2}} while impressions rose {{F3}}.")), set())

    def test_mixed_sentence_wrong_second_clause(self):
        self.assertEqual(types(good_draft("Clicks fell {{F2}}, but impressions fell {{F3}}.")), {"direction"})

    def test_were_up_phrase(self):
        self.assertEqual(types(good_draft("Clicks were up {{F2}} overall.")), {"direction"})

    def test_down_by_phrase_on_up_fact(self):
        self.assertEqual(types(good_draft("Impressions were down by {{F3}}.")), {"direction"})

    def test_flat_fact_is_unchecked(self):
        self.assertEqual(types(good_draft("Clicks fell {{F2}} and {{F5}} queries rose in number.")), set())

    def test_follow_up_is_not_a_direction_word(self):
        self.assertEqual(types(good_draft("Clicks fell {{F2}}. Please follow up with the team.")), set())

    def test_position_improved_on_up_fact_ok(self):
        self.assertEqual(types(good_draft("Average position improved by {{F4}}.")), set())

    def test_position_slipped_on_up_fact_flagged(self):
        self.assertEqual(types(good_draft("Average position slipped by {{F4}}.")), {"direction"})

    def test_error_names_the_fact(self):
        errs = validate(good_draft("Clicks rose {{F2}}."), small_factset())
        self.assertTrue(any("{{F2}}" in e.detail for e in errs if e.type == "direction"))


class Sections(unittest.TestCase):
    def test_missing_each_section(self):
        for name in ("Summary", "What went well", "What to watch", "Next steps"):
            d = good_draft().replace("## " + name, "### " + name)
            self.assertIn("missing_section", types(d), name)

    def test_heading_case_insensitive(self):
        self.assertEqual(types(good_draft().replace("## Summary", "## SUMMARY")), set())

    def test_no_headings_at_all(self):
        self.assertIn("missing_section", types("Just prose. " * 30))


class Length(unittest.TestCase):
    def test_too_short(self):
        d = SECTIONS.format(s="Clicks fell {{F2}}.", w="- ok.", x="- ok.", n="- ok.")
        self.assertEqual(types(d), {"length"})

    def test_too_long(self):
        self.assertEqual(types(good_draft() + ("More filler words here. " * 120)), {"length"})

    def test_boundaries_message_has_count(self):
        errs = validate("## Summary\nshort", small_factset())
        self.assertTrue(any(e.type == "length" and "words" in e.detail for e in errs))


class BannedAndGuarantee(unittest.TestCase):
    def test_banned_word(self):
        self.assertEqual(types(good_draft("Clicks fell {{F2}}, which is amazing.")), {"banned_word"})

    def test_banned_case_insensitive(self):
        self.assertEqual(types(good_draft("Clicks fell {{F2}}. Incredible!")), {"banned_word"})

    def test_banned_phrase(self):
        self.assertEqual(types(good_draft("Clicks fell {{F2}} thanks to our work.")),
                         {"banned_word", "unsupported_cause"})

    def test_banned_not_inside_other_words(self):
        self.assertEqual(types(good_draft("Clicks fell {{F2}} in an unamazingly slow month.")), set())

    def test_guarantee_word(self):
        self.assertEqual(types(good_draft("Clicks fell {{F2}} and we guarantee a recovery.")), {"guarantee"})

    def test_guaranteed(self):
        self.assertEqual(types(good_draft("A recovery is guaranteed.")), {"guarantee"})

    def test_will_rank(self):
        self.assertEqual(types(good_draft("The page will rank well soon.")), {"guarantee"})

    def test_will_rank_number_one_has_digit_too(self):
        self.assertEqual(types(good_draft("The page will rank #1 soon.")), {"guarantee", "raw_digit"})

    def test_ensure_top(self):
        self.assertEqual(types(good_draft("This will ensure top placement.")), {"guarantee"})

    def test_will_be_on_page_one(self):
        self.assertEqual(types(good_draft("The page will be on page one.")), {"guarantee", "raw_digit"})


class CaveatAndPii(unittest.TestCase):
    def test_caveat_missing(self):
        self.assertEqual(types(good_draft(), small_factset(["row_cap"])), {"missing_caveat"})

    def test_caveat_present(self):
        d = good_draft("Clicks fell {{F2}}. Note this export may not include every query.")
        self.assertEqual(types(d, small_factset(["row_cap"])), set())

    def test_caveat_alt_phrase(self):
        d = good_draft("Clicks fell {{F2}}. The long tail may be missing.")
        self.assertEqual(types(d, small_factset(["row_cap"])), set())

    def test_caveat_not_required_without_flag(self):
        self.assertEqual(types(good_draft()), set())

    def test_email(self):
        self.assertEqual(types(good_draft("Clicks fell {{F2}}; write to jo.smith@client.com.")), {"pii_leak"})

    def test_masked_token(self):
        self.assertEqual(types(good_draft("Clicks fell {{F2}} for [email_1].")), {"pii_leak", "raw_digit"})

    def test_phone(self):
        self.assertEqual(types(good_draft("Clicks fell {{F2}}; call +91 98765 43210.")), {"pii_leak", "raw_digit"})

    def test_short_numbers_are_not_phone(self):
        self.assertEqual(types(good_draft("Clicks fell {{F2}} after 12 weeks.")), {"raw_digit"})


if __name__ == "__main__":
    unittest.main()
