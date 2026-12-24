"""Substitute placeholders and write Markdown and self-contained HTML."""
from __future__ import annotations

import base64
import hashlib
import html
import re
from typing import List, Optional

from .facts import FactSet
from .validator import PLACEHOLDER_RE

BANNER = "DRAFT — needs human approval"
MOCK_BANNER = "MOCK MODEL — sample output for demonstration, not a real analysis"

CSS = """body{font-family:system-ui,sans-serif;max-width:46rem;margin:2rem auto;padding:0 1rem;line-height:1.5;color:#1a1a1a}
.banner{background:#fff3cd;border:2px solid #b58100;padding:.6rem 1rem;font-weight:700;margin-bottom:1rem}
.mock{background:#e8e8ff;border-color:#5a5ad6}
.errors{background:#fde8e8;border:2px solid #b00020;padding:.6rem 1rem;margin:1rem 0}
.fact{background:#eef6ff;border-bottom:1px dotted #2a6fb0}
table{border-collapse:collapse;font-size:.9rem}td,th{border:1px solid #ccc;padding:.2rem .5rem;text-align:left}
details{margin-top:1.5rem;border:1px solid #ccc;padding:.4rem .8rem}pre{white-space:pre-wrap}.note{font-size:.9rem;color:#555}
h1{font-size:1.6rem}h2{font-size:1.2rem;margin-top:1.6rem}"""

_MD_SPECIAL = re.compile(r"([\\`*_\[\]<>|#])")


def md_escape(text: str) -> str:
    return _MD_SPECIAL.sub(r"\\\1", text)


def cell(text: str) -> str:
    """Markdown table cell: escape specials and flatten newlines (a pipe or newline would break the row)."""
    return md_escape(re.sub(r"\s*[\r\n\u2028\u2029]+\s*", " ", text))


def baseline_draft(facts: FactSet) -> str:
    """Deterministic fallback body: fixed template filled only from facts, no model text, no causes."""
    fb = facts.by_key.get

    def p(key):  # placeholder for a fact, or None when the fact does not exist
        return facts.ph(key)

    def req(key):
        return facts.ph(key) or "(not available)"

    def verb(key, up, down, flat):
        f = fb(key)
        return up if f and f.sign > 0 else down if f and f.sign < 0 else flat

    s = "For %s, organic search clicks %s" % (req("client.name"), verb("total.clicks.change", "rose", "fell", "were flat"))
    if p("total.clicks.change"):
        s += " by %s" % p("total.clicks.change")
    s += " during %s compared with %s, ending at %s clicks" % (
        req("period.current"), req("period.previous"), req("total.clicks.current"))
    if p("total.impressions.change"):
        s += ". Impressions %s %s" % (verb("total.impressions.change", "rose", "fell", "held steady at"),
                                      p("total.impressions.change"))
    if p("total.ctr.current"):
        s += ", with a click-through rate of %s" % p("total.ctr.current")
    if p("total.position.change"):
        s += ", and the average position %s by %s" % (
            verb("total.position.change", "improved", "slipped", "held"), p("total.position.change"))
    s += "."
    L = ["## Summary", s,
         "This is an automatic summary built only from the exported data. The data does not show why these "
         "movements happened.", "", "## What went well"]
    n0 = len(L)
    for i in (1, 2, 3):
        if p("gainer.%d.name" % i):
            L.append('- The query "%s" gained %s clicks.' % (p("gainer.%d.name" % i), p("gainer.%d.delta" % i)))
    if p("new.count"):
        L.append("- %s queries appear only in the current export." % p("new.count"))
    if p("page.gainer.name"):
        L.append("- The page %s gained %s clicks." % (p("page.gainer.name"), p("page.gainer.delta")))
    if len(L) == n0:
        L.append("- No click gains were found in the data supplied.")
    L += ["", "## What to watch"]
    n0 = len(L)
    for i in (1, 2, 3):
        if p("loser.%d.name" % i):
            L.append('- The query "%s" lost %s clicks.' % (p("loser.%d.name" % i), p("loser.%d.delta" % i)))
    if p("lost.count"):
        L.append("- %s queries from the previous export no longer appear." % p("lost.count"))
    if p("page.loser.name"):
        L.append("- The page %s lost %s clicks." % (p("page.loser.name"), p("page.loser.delta")))
    if "row_cap" in facts.caveats:
        L.append("- This export may not include every query, so the long tail may be missing, and the counts "
                 "of new and lost queries may be partly artefacts of the export row cap.")
    if len(L) == n0:
        L.append("- No click losses were found in the data supplied.")
    L += ["", "## Next steps"]
    for i in (1, 2, 3):
        if p("near.%d.name" % i):
            L.append('- Check which page ranks for "%s", at average position %s with %s impressions.' % (
                p("near.%d.name" % i), p("near.%d.position" % i), p("near.%d.impressions" % i)))
    L.append("- Add what the agency changed during the period to the notes so the next report can explain movements.")
    L.append("- Have the account manager review this summary before anything is sent to the client.")
    return "\n".join(L) + "\n"


def _fence(text: str) -> str:
    longest = max([len(m) for m in re.findall(r"`+", text)] + [2])
    f = "`" * (longest + 1)
    return "%stext\n%s\n%s" % (f, text.rstrip("\n"), f)


def substitute(text: str, facts: FactSet) -> str:
    """Plain-text (Markdown-safe) substitution. Unknown ids stay visible as [unknown F#]."""
    def sub(m):
        f = facts.by_id.get(m.group(1))
        return md_escape(f.display) if f else "[unknown %s]" % m.group(1)
    return PLACEHOLDER_RE.sub(sub, text)


REJECTED_SUMMARY = "Rejected AI draft (failed validation; do not use)"


def render_markdown(draft: str, facts: FactSet, client_display: str, mock: bool, ok: bool,
                    errors: List[str], attempts: int) -> str:
    out = ["> **%s**" % BANNER]
    if mock:
        out.append("> **%s**" % MOCK_BANNER)
    out += ["", "# Monthly search report: %s" % md_escape(client_display), ""]
    if not ok:
        out += ["> **VALIDATION FAILED after %d attempts. Do not send. The AI draft was rejected; the text "
                "below is the automatic baseline summary built only from the facts. Errors:**" % attempts]
        out += ["> - " + md_escape(e) for e in errors] + [""]
    if facts.flags:
        out += ["> Input notes: " + md_escape("; ".join(facts.flags)) + ".", ""]
    body = draft if ok else baseline_draft(facts)
    out.append(substitute(body, facts).strip() if body.strip() else "_No draft was produced._")
    out += ["", "## Facts used", "", "| ID | Meaning | Value |", "|---|---|---|"]
    for f in facts.facts:
        out.append("| %s | %s | %s |" % (f.id, cell(f.label), cell(f.display)))
    out += ["", "_Attempts: %d. Validator: %s._" % (attempts, "passed" if ok else "FAILED"), ""]
    if not ok:
        out += ["<details>", "<summary>%s</summary>" % REJECTED_SUMMARY, "",
                _fence(draft if draft.strip() else "(no draft was produced)"), "", "</details>", ""]
    return "\n".join(out)


def _inline_html(text: str, facts: FactSet) -> str:
    parts, pos = [], 0
    for m in PLACEHOLDER_RE.finditer(text):
        parts.append(html.escape(text[pos:m.start()]))
        f = facts.by_id.get(m.group(1))
        if f:
            parts.append('<span class="fact" title="%s">%s</span>' % (
                html.escape("%s: %s" % (f.id, f.label), quote=True), html.escape(f.display)))
        else:
            parts.append(html.escape("[unknown %s]" % m.group(1)))
        pos = m.end()
    parts.append(html.escape(text[pos:]))
    return "".join(parts)


def _body_html(draft: str, facts: FactSet) -> str:
    out: List[str] = []
    para: List[str] = []
    items: List[str] = []

    def flush():
        if para:
            out.append("<p>%s</p>" % _inline_html(" ".join(para), facts))
            para.clear()
        if items:
            out.append("<ul>%s</ul>" % "".join("<li>%s</li>" % _inline_html(i, facts) for i in items))
            items.clear()

    for line in draft.splitlines():
        s = line.strip()
        if not s:
            flush()
        elif s.startswith("## "):
            flush()
            out.append("<h2>%s</h2>" % _inline_html(s[3:].strip(), facts))
        elif s.startswith(("- ", "* ")):
            if para:
                flush()
            items.append(s[2:].strip())
        else:
            if items:
                flush()
            para.append(s)
    flush()
    return "\n".join(out)


def csp_for(css: str) -> str:
    digest = base64.b64encode(hashlib.sha256(css.encode("utf-8")).digest()).decode("ascii")
    return ("default-src 'none'; style-src 'sha256-%s'; img-src 'none'; script-src 'none'; "
            "base-uri 'none'; form-action 'none'; frame-ancestors 'none'" % digest)


def render_html(draft: str, facts: FactSet, client_display: str, mock: bool, ok: bool,
                errors: List[str], attempts: int) -> str:
    e = html.escape
    banners = '<div class="banner">%s</div>' % e(BANNER)
    if mock:
        banners += '<div class="banner mock">%s</div>' % e(MOCK_BANNER)
    err_html = ""
    if not ok:
        err_html = '<div class="errors"><strong>VALIDATION FAILED after %d attempts. Do not send.</strong><ul>%s</ul></div>' % (
            attempts, "".join("<li>%s</li>" % e(x) for x in errors))
    if not ok:
        err_html = err_html.replace("Do not send.</strong>", "Do not send. The AI draft was rejected; the text "
                                    "below is the automatic baseline summary built only from the facts.</strong>")
    if facts.flags:
        err_html += '<p class="note">Input notes: %s.</p>' % e("; ".join(facts.flags))
    body_src = draft if ok else baseline_draft(facts)
    body = _body_html(body_src, facts) if body_src.strip() else "<p><em>No draft was produced.</em></p>"
    appendix = ""
    if not ok:
        appendix = "<details><summary>%s</summary><pre>%s</pre></details>" % (
            e(REJECTED_SUMMARY), e(draft if draft.strip() else "(no draft was produced)"))
    rows = "".join("<tr><td>%s</td><td>%s</td><td>%s</td></tr>" % (e(f.id), e(f.label), e(f.display))
                   for f in facts.facts)
    return """<!DOCTYPE html>
<html lang="en"><head><meta charset="utf-8">
<meta http-equiv="Content-Security-Policy" content="%s">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>Monthly search report: %s (DRAFT)</title>
<style>%s</style></head><body>
%s
<h1>Monthly search report: %s</h1>
%s
%s
<h2>Facts used</h2>
<table><tr><th>ID</th><th>Meaning</th><th>Value</th></tr>%s</table>
<p><em>Attempts: %d. Validator: %s.</em></p>
%s
</body></html>
""" % (e(csp_for(CSS), quote=True), e(client_display), CSS, banners, e(client_display), err_html, body, rows,
       attempts, "passed" if ok else "FAILED", appendix)
