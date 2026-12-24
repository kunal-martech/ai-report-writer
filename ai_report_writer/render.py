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
h1{font-size:1.6rem}h2{font-size:1.2rem;margin-top:1.6rem}"""

_MD_SPECIAL = re.compile(r"([\\`*_\[\]<>|#])")


def md_escape(text: str) -> str:
    return _MD_SPECIAL.sub(r"\\\1", text)


def substitute(text: str, facts: FactSet) -> str:
    """Plain-text (Markdown-safe) substitution. Unknown ids stay visible as [unknown F#]."""
    def sub(m):
        f = facts.by_id.get(m.group(1))
        return md_escape(f.display) if f else "[unknown %s]" % m.group(1)
    return PLACEHOLDER_RE.sub(sub, text)


def render_markdown(draft: str, facts: FactSet, client_display: str, mock: bool, ok: bool,
                    errors: List[str], attempts: int) -> str:
    out = ["> **%s**" % BANNER]
    if mock:
        out.append("> **%s**" % MOCK_BANNER)
    out += ["", "# Monthly search report: %s" % md_escape(client_display), ""]
    if not ok:
        out += ["> **VALIDATION FAILED after %d attempts. Do not send. Errors:**" % attempts]
        out += ["> - " + md_escape(e) for e in errors] + [""]
    out.append(substitute(draft, facts).strip() if draft.strip() else "_No draft was produced._")
    out += ["", "## Facts used", "", "| ID | Meaning | Value |", "|---|---|---|"]
    for f in facts.facts:
        out.append("| %s | %s | %s |" % (f.id, md_escape(f.label), md_escape(f.display)))
    out += ["", "_Attempts: %d. Validator: %s._" % (attempts, "passed" if ok else "FAILED"), ""]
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
    body = _body_html(draft, facts) if draft.strip() else "<p><em>No draft was produced.</em></p>"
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
</body></html>
""" % (e(csp_for(CSS), quote=True), e(client_display), CSS, banners, e(client_display), err_html, body, rows,
       attempts, "passed" if ok else "FAILED")
