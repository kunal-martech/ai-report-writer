import unittest

from ai_report_writer.csvio import InputError, read_table
from ai_report_writer.facts import ROW_CAP, build_facts, fmt_int, mask_pii
from tests.helpers import SAMPLES, TmpDirMixin, table, write_csv
import os


def mk(cq, pq, cp, pp, **kw):
    return build_facts(table(cq), table(pq), table(cp), table(pp), **kw)


PAGES_C = {"/a": (60, 1000, 4.0), "/b": (40, 3000, 10.0)}
PAGES_P = {"/a": (100, 1000, 3.0), "/b": (100, 1000, 10.0)}


class FactsMath(unittest.TestCase):
    def setUp(self):
        self.fs = mk({"q1": (60, 1000, 4.0)}, {"q1": (100, 1000, 3.0)}, PAGES_C, PAGES_P)

    def d(self, key):
        return self.fs.by_key[key].display

    def test_total_clicks(self):
        self.assertEqual(self.d("total.clicks.current"), "100")
        self.assertEqual(self.d("total.clicks.previous"), "200")

    def test_clicks_change_percent_and_sign(self):
        self.assertEqual(self.d("total.clicks.change"), "50.0%")
        self.assertEqual(self.fs.by_key["total.clicks.change"].sign, -1)

    def test_impressions_change(self):
        self.assertEqual(self.d("total.impressions.change"), "100.0%")
        self.assertEqual(self.fs.by_key["total.impressions.change"].sign, 1)

    def test_ctr_recomputed_from_totals_not_averaged(self):
        # page CTRs are 6% and 1.33%; the mean of those would be 3.67%. Totals give 100/4000 = 2.50%.
        self.assertEqual(self.d("total.ctr.current"), "2.50%")
        self.assertEqual(self.d("total.ctr.previous"), "10.00%")

    def test_ctr_change_in_points(self):
        self.assertEqual(self.d("total.ctr.change"), "7.50 percentage points")
        self.assertEqual(self.fs.by_key["total.ctr.change"].sign, -1)

    def test_position_weighted_by_impressions(self):
        # (4*1000 + 10*3000) / 4000 = 8.5 ; a plain mean would be 7.0
        self.assertEqual(self.d("total.position.current"), "8.5")
        self.assertEqual(self.d("total.position.previous"), "6.5")

    def test_position_worse_has_negative_sign(self):
        self.assertEqual(self.d("total.position.change"), "2.0 places")
        self.assertEqual(self.fs.by_key["total.position.change"].sign, -1)

    def test_position_better_has_positive_sign(self):
        fs = mk({"q": (1, 10, 1)}, {"q": (1, 10, 1)}, {"/a": (10, 100, 3.0)}, {"/a": (10, 100, 5.0)})
        self.assertEqual(fs.by_key["total.position.change"].sign, 1)

    def test_flat_change_sign_zero(self):
        fs = mk({"q": (1, 10, 1)}, {"q": (1, 10, 1)}, {"/a": (10, 100, 3.0)}, {"/a": (10, 100, 3.0)})
        self.assertEqual(fs.by_key["total.clicks.change"].sign, 0)
        self.assertEqual(fs.by_key["total.clicks.change"].display, "0.0%")

    def test_no_change_fact_when_previous_zero(self):
        fs = mk({"q": (1, 10, 1)}, {"q": (0, 10, 1)}, {"/a": (5, 100, 3.0)}, {"/a": (0, 100, 3.0)})
        self.assertNotIn("total.clicks.change", fs.by_key)

    def test_ids_sequential_from_f1(self):
        ids = [f.id for f in self.fs.facts]
        self.assertEqual(ids, ["F%d" % i for i in range(1, len(ids) + 1)])

    def test_fmt_int_thousands(self):
        self.assertEqual(fmt_int(1234567.4), "1,234,567")


class MoversAndLists(unittest.TestCase):
    def setUp(self):
        cur = {"up1": (200, 900, 3.0), "up2": (150, 900, 3.0), "dn1": (10, 900, 3.0), "dn2": (50, 900, 3.0),
               "same": (5, 50, 3.0), "newbig": (80, 900, 4.0), "newsmall": (2, 50, 4.0),
               "near": (5, 2000, 12.0), "nearlow": (1, 100, 12.0), "toofar": (1, 5000, 25.0), "top": (1, 5000, 2.0)}
        prev = {"up1": (100, 900, 3.0), "up2": (140, 900, 3.0), "dn1": (100, 900, 3.0), "dn2": (60, 900, 3.0),
                "same": (5, 50, 3.0), "gone": (70, 500, 5.0), "gone2": (9, 50, 5.0)}
        pc = {"/p1": (30, 100, 3.0), "/p2": (5, 100, 3.0)}
        pp = {"/p1": (10, 100, 3.0), "/p2": (25, 100, 3.0)}
        self.fs = mk(cur, prev, pc, pp)

    def d(self, key):
        return self.fs.by_key[key].display

    def test_gainers_ordered_by_delta(self):
        self.assertEqual((self.d("gainer.1.name"), self.d("gainer.1.delta")), ("up1", "100"))
        self.assertEqual((self.d("gainer.2.name"), self.d("gainer.2.delta")), ("up2", "10"))
        self.assertNotIn("gainer.3.name", self.fs.by_key)

    def test_losers_ordered_by_most_negative(self):
        self.assertEqual((self.d("loser.1.name"), self.d("loser.1.delta")), ("dn1", "90"))
        self.assertEqual(self.d("loser.2.name"), "dn2")

    def test_loser_delta_has_negative_sign_and_gainer_positive(self):
        self.assertEqual(self.fs.by_key["loser.1.delta"].sign, -1)
        self.assertEqual(self.fs.by_key["gainer.1.delta"].sign, 1)

    def test_new_and_lost_counts(self):
        # only in current: newbig, newsmall, near, nearlow, toofar, top
        self.assertEqual(self.d("new.count"), "6")

    def test_new_and_lost_lists(self):
        self.assertEqual(self.d("lost.count"), "2")
        self.assertEqual(self.d("lost.1.name"), "gone")
        self.assertEqual(self.d("lost.1.clicks"), "70")

    def test_new_sorted_by_clicks(self):
        self.assertEqual(self.d("new.1.name"), "newbig")

    def test_near_page_one_rules(self):
        self.assertEqual(self.d("near.1.name"), "near")
        self.assertEqual(self.d("near.1.position"), "12.0")
        self.assertEqual(self.d("near.1.impressions"), "2,000")
        self.assertNotIn("near.2.name", self.fs.by_key)  # nearlow too few impressions, toofar and top out of range

    def test_page_movers(self):
        self.assertEqual((self.d("page.gainer.name"), self.d("page.gainer.delta")), ("/p1", "20"))
        self.assertEqual((self.d("page.loser.name"), self.d("page.loser.delta")), ("/p2", "20"))


class CapAndPii(unittest.TestCase):
    def test_row_cap_flag(self):
        rows = {"q%d" % i: (1, 10, 5.0) for i in range(ROW_CAP)}
        fs = mk(rows, {"q0": (1, 10, 5.0)}, PAGES_C, PAGES_P)
        self.assertEqual(fs.caveats, ["row_cap"])

    def test_no_cap_flag_below_limit(self):
        fs = mk({"q": (1, 10, 5.0)}, {"q": (1, 10, 5.0)}, PAGES_C, PAGES_P)
        self.assertEqual(fs.caveats, [])

    def test_mask_email_and_phone(self):
        self.assertEqual(mask_pii("mail jo@x.com now"), "mail [email removed] now")
        self.assertIn("[phone removed]", mask_pii("call +91 98765 43210"))

    def test_short_digit_runs_not_masked(self):
        self.assertEqual(mask_pii("top 10 shoes 2026"), "top 10 shoes 2026")

    def test_query_email_masked_in_facts(self):
        fs = mk({"a@b.co shoes": (9, 100, 3.0)}, {"a@b.co shoes": (1, 100, 3.0)}, PAGES_C, PAGES_P)
        self.assertEqual(fs.by_key["gainer.1.name"].display, "[email removed] shoes")


class CsvReading(TmpDirMixin, unittest.TestCase):
    def test_reads_sample_with_thousands_commas(self):
        t = read_table(os.path.join(SAMPLES, "current-Queries.csv"))
        self.assertEqual(t.rows["blue running shoes"].impressions, 9800)
        self.assertEqual(t.raw_rows, 51)

    def test_missing_file(self):
        with self.assertRaises(InputError):
            read_table(os.path.join(self.tmp, "nope.csv"))

    def test_missing_column(self):
        p = write_csv(self.tmp, "a.csv", ["x,1,2"], header="Top queries,Clicks,Impressions")
        with self.assertRaises(InputError):
            read_table(p)

    def test_non_numeric_value(self):
        p = write_csv(self.tmp, "a.csv", ["x,abc,2,1%,3"])
        with self.assertRaises(InputError):
            read_table(p)

    def test_header_only(self):
        p = write_csv(self.tmp, "a.csv", [])
        with self.assertRaises(InputError):
            read_table(p)

    def test_duplicate_rows_merged(self):
        p = write_csv(self.tmp, "a.csv", ["x,1,100,1%,2", "x,3,300,1%,6"])
        r = read_table(p).rows["x"]
        self.assertEqual((r.clicks, r.impressions, r.position), (4, 400, 5.0))

    def test_negative_rejected(self):
        p = write_csv(self.tmp, "a.csv", ["x,-1,100,1%,2"])
        with self.assertRaises(InputError):
            read_table(p)

    def test_bom_header_ok(self):
        p = os.path.join(self.tmp, "b.csv")
        with open(p, "w", encoding="utf-8-sig") as fh:
            fh.write("Top queries,Clicks,Impressions,CTR,Position\nx,1,10,10%,2\n")
        self.assertIn("x", read_table(p).rows)


if __name__ == "__main__":
    unittest.main()
