import re
import unittest

from ai_report_writer.facts import FactSet
from ai_report_writer.render import (BANNER, CSS, csp_for, md_escape, render_html, render_markdown, substitute)
from tests.helpers import good_draft, small_factset


def html_of(draft, fs=None, mock=False, ok=True, errors=()):
    return render_html(draft, fs or small_factset(), "Acme", mock, ok, list(errors), 1)


class Substitution(unittest.TestCase):
    def test_placeholders_replaced(self):
        out = substitute("Clicks fell {{F2}} and {{F5}} new.", small_factset())
        self.assertEqual(out, "Clicks fell 10.0% and 4 new.")

    def test_no_placeholder_left_after_render(self):
        md = render_markdown(good_draft(), small_factset(), "Acme", False, True, [], 1)
        self.assertNotIn("{{", md)

    def test_unknown_id_is_visible_not_silent(self):
        self.assertIn("[unknown F99]", substitute("see {{F99}}", small_factset()))

    def test_markdown_special_chars_escaped_in_values(self):
        fs = FactSet()
        fs.add("x", "x", "a*b_[c]", kind="text")
        self.assertEqual(substitute("{{F1}}", fs), "a\\*b\\_\\[c\\]")

    def test_md_escape_pipe_for_tables(self):
        self.assertEqual(md_escape("a|b"), "a\\|b")


class Markdown(unittest.TestCase):
    def test_draft_banner_first(self):
        md = render_markdown(good_draft(), small_factset(), "Acme", False, True, [], 1)
        self.assertIn(BANNER, md.splitlines()[0])

    def test_mock_label(self):
        md = render_markdown(good_draft(), small_factset(), "Acme", True, True, [], 2)
        self.assertIn("MOCK", md)

    def test_no_mock_label_in_real(self):
        md = render_markdown(good_draft(), small_factset(), "Acme", False, True, [], 1)
        self.assertNotIn("MOCK", md)

    def test_failed_lists_errors(self):
        md = render_markdown(good_draft(), small_factset(), "Acme", False, False, ["raw_digit: digit in '5'"], 3)
        self.assertIn("VALIDATION FAILED", md)
        self.assertIn("raw\\_digit", md)

    def test_facts_table_included(self):
        md = render_markdown(good_draft(), small_factset(), "Acme", False, True, [], 1)
        self.assertIn("| F2 | clicks change | 10.0% |", md)

    def test_empty_draft_message(self):
        md = render_markdown("", small_factset(), "Acme", False, False, ["attempt_error: empty output"], 3)
        self.assertIn("no draft was produced", md)


class Html(unittest.TestCase):
    def test_banner_present(self):
        self.assertIn("DRAFT — needs human approval", html_of(good_draft()))

    def test_mock_banner(self):
        self.assertIn("MOCK MODEL", html_of(good_draft(), mock=True))
        self.assertNotIn("MOCK MODEL", html_of(good_draft(), mock=False))

    def test_csp_meta_present_and_strict(self):
        page = html_of(good_draft())
        csp = re.search(r'http-equiv="Content-Security-Policy" content="([^"]+)"', page).group(1)
        self.assertIn("default-src &#x27;none&#x27;", csp)
        self.assertIn("script-src &#x27;none&#x27;", csp)
        self.assertNotIn("unsafe-inline", csp)

    def test_style_hash_matches_inline_style(self):
        self.assertIn(csp_for(CSS).split("style-src ")[1].split(";")[0], csp_for(CSS))
        page = html_of(good_draft())
        style = re.search(r"<style>(.*?)</style>", page, re.S).group(1)
        self.assertEqual(style, CSS)

    def test_no_script_or_external_resources(self):
        page = html_of(good_draft())
        self.assertNotIn("<script", page.lower())
        self.assertNotIn("http://", page)
        self.assertNotIn("https://", page)

    def test_fact_values_escaped(self):
        fs = FactSet()
        fs.add("x", "label <b>", '<script>alert("x")</script>', kind="text")
        page = html_of("## Summary\nSee {{F1}}.", fs)
        self.assertNotIn("<script>alert", page)
        self.assertIn("&lt;script&gt;alert(&quot;x&quot;)&lt;/script&gt;", page)

    def test_draft_text_escaped(self):
        page = html_of("## Summary\nHello <img src=x onerror=alert(1)> & more")
        self.assertNotIn("<img", page)
        self.assertIn("&lt;img", page)
        self.assertIn("&amp; more", page)

    def test_client_name_escaped_in_title_and_h1(self):
        page = render_html(good_draft(), small_factset(), '<i>"x"</i>', False, True, [], 1)
        self.assertNotIn("<i>", page)

    def test_error_messages_escaped(self):
        page = html_of(good_draft(), ok=False, errors=["raw_digit: digit in '<b>5'"])
        self.assertIn("VALIDATION FAILED", page)
        self.assertNotIn("<b>5", page)

    def test_title_attribute_escaped(self):
        fs = FactSet()
        fs.add("x", 'a" onclick="bad', "v")
        page = html_of("## Summary\n{{F1}}", fs)
        self.assertNotIn('onclick="bad"', page)

    def test_lists_and_headings_rendered(self):
        page = html_of(good_draft())
        self.assertIn("<h2>Summary</h2>", page)
        self.assertIn("<ul><li>", page)

    def test_fact_spans_link_to_ids(self):
        self.assertIn('title="F2: clicks change"', html_of(good_draft()))

    def test_html_has_no_unresolved_placeholders(self):
        self.assertNotIn("{{", html_of(good_draft()))


if __name__ == "__main__":
    unittest.main()
