"""Deterministic facts layer. Pure Python; every number the report shows comes from here."""
from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass, field, asdict
from typing import Dict, List, Optional

from .csvio import Table

ROW_CAP = 1000
NEAR_MIN_IMPRESSIONS = 500
NEAR_POS_RANGE = (8.0, 20.0)
TOP_N = 3

EMAIL_RE = re.compile(r"[\w.+-]+@[\w-]+\.[\w.-]+")
# Candidate phone-like strings; _is_phone() then applies the shape rules.
PHONE_RE = re.compile(r"(?<![\w-])(?:\+\s?\d[\d\s().-]{6,}\d|\(?\d[\d\s().-]{8,}\d)(?!\w)")
_YEAR = r"(?:19|20)\d\d"
_YEAR_GROUPS_RE = re.compile(r"^%s(?:[\s./-]+%s)*$" % (_YEAR, _YEAR))
_DATE_RES = (
    re.compile(r"(?<!\d)%s[-/.]\d{1,2}[-/.]\d{1,2}(?!\d)" % _YEAR),   # 2024-12-25
    re.compile(r"(?<!\d)\d{1,2}[-/.]\d{1,2}[-/.]%s(?!\d)" % _YEAR),   # 25-12-2024
    re.compile(r"(?<!\d)%s[-/.]\d{1,2}(?!\d)" % _YEAR),               # 2024-12
)
_CONTIGUOUS_PHONE_RE = re.compile(r"^(?:[6-9]\d{9}|(?:91|0)[6-9]\d{9}|1[2-9]\d{9}|44\d{10})$")


def _is_phone(candidate: str) -> bool:
    """Phone-like shape: a + prefix with 8+ digits, or 10+ digits that are not years or dates.

    Contiguous digit runs (no separators) count only when they look like a mobile or country-code
    number (India, US, UK); other long runs are usually order or product IDs.
    """
    text = candidate.strip()
    digits = re.sub(r"\D", "", text)
    if text.startswith("+"):
        return 8 <= len(digits) <= 15 and not any(r.search(text) for r in _DATE_RES)
    if len(digits) < 10 or len(digits) > 15:
        return False
    if _YEAR_GROUPS_RE.match(text) or any(r.search(text) for r in _DATE_RES):
        return False
    if re.fullmatch(r"\d+", text):
        return bool(_CONTIGUOUS_PHONE_RE.match(text))
    return True


class PiiMasker:
    """Replaces emails and phone numbers with stable tokens: the same value always gets the same token."""

    def __init__(self):
        self.emails: Dict[str, str] = {}
        self.phones: Dict[str, str] = {}

    def mask(self, text: str) -> str:
        def email(m):
            key = m.group(0).lower()
            return self.emails.setdefault(key, "[email_%d]" % (len(self.emails) + 1))

        def phone(m):
            if not _is_phone(m.group(0)):
                return m.group(0)
            key = re.sub(r"\D", "", m.group(0))
            return self.phones.setdefault(key, "[phone_%d]" % (len(self.phones) + 1))

        return PHONE_RE.sub(phone, EMAIL_RE.sub(email, text))


def mask_pii(text: str, masker: Optional["PiiMasker"] = None) -> str:
    return (masker or PiiMasker()).mask(text)


# ---- prompt pre-filter: untrusted names (queries, pages) and notes ----
MAX_NAME_CHARS = 200
FLAG_TOKEN = "[flagged text]"
INJECTION_RE = re.compile(
    r"ignore\s+(?:all\s+|any\s+|the\s+)?(?:previous|prior|above|earlier)(?:\s+instructions?)?"
    r"|disregard\s+(?:all\s+|any\s+|the\s+)?(?:previous|prior|above|earlier)(?:\s+instructions?)?"
    r"|system\s+prompt|you\s+are\s+now|new\s+instructions?\s*:", re.I)


def strip_controls(text: str, keep_newlines: bool = False) -> str:
    """Remove control and zero-width (format) characters; newlines become spaces unless kept."""
    out = []
    for ch in text:
        if ch in "\r\n\t  \x0b\x0c\x85":
            out.append("\n" if keep_newlines and ch in "\r\n" else " ")
        elif unicodedata.category(ch) in ("Cc", "Cf", "Cs", "Co", "Cn"):
            continue
        else:
            out.append(ch)
    return "".join(out)


def escape_angle(text: str) -> str:
    return text.replace("<", "&lt;").replace(">", "&gt;")


def clean_name(text: str, masker: PiiMasker, flags: List[str], where: str = "name") -> str:
    """Control-strip, mask PII, mask instruction-like text, truncate. Appends notes to flags."""
    s = re.sub(r" {2,}", " ", strip_controls(text)).strip()
    s = masker.mask(s)
    s, n = INJECTION_RE.subn(FLAG_TOKEN, s)
    if n:
        flags.append("instruction-like text in a %s was masked (%d match%s)" % (where, n, "" if n == 1 else "es"))
    if len(s) > MAX_NAME_CHARS:
        s = s[:MAX_NAME_CHARS].rstrip() + "..."
        flags.append("a %s longer than %d characters was truncated" % (where, MAX_NAME_CHARS))
    return s


@dataclass
class Fact:
    id: str
    key: str
    label: str
    display: str
    sign: int = 0  # +1 up/better, -1 down/worse, 0 flat or not directional
    kind: str = "number"  # "number" or "text"


@dataclass
class FactSet:
    facts: List[Fact] = field(default_factory=list)
    caveats: List[str] = field(default_factory=list)  # e.g. ["row_cap"]
    flags: List[str] = field(default_factory=list)  # pre-filter notes for the reviewer
    masker: PiiMasker = field(default_factory=PiiMasker, repr=False, compare=False)

    def __post_init__(self):
        self._reindex()

    def _reindex(self):
        self.by_id: Dict[str, Fact] = {f.id: f for f in self.facts}
        self.by_key: Dict[str, Fact] = {f.key: f for f in self.facts}

    def add(self, key, label, display, sign=0, kind="number") -> Fact:
        fact = Fact("F%d" % (len(self.facts) + 1), key, label, display, sign, kind)
        self.facts.append(fact)
        self._reindex()
        return fact

    def ph(self, key: str) -> Optional[str]:
        """Placeholder text for a fact key, or None if that fact does not exist."""
        fact = self.by_key.get(key)
        return "{{%s}}" % fact.id if fact else None

    def to_dict(self) -> dict:
        return {"facts": [asdict(f) for f in self.facts], "caveats": list(self.caveats), "flags": list(self.flags)}

    @classmethod
    def from_dict(cls, data: dict) -> "FactSet":
        return cls([Fact(**f) for f in data["facts"]], list(data.get("caveats", [])), list(data.get("flags", [])))

    def table_text(self) -> str:
        lines = ["ID | meaning | value inserted by code | direction"]
        for f in self.facts:
            if f.kind == "text":
                direction = "-"
            else:
                direction = {1: "up", -1: "down", 0: "-"}[f.sign]
            cell = lambda t: escape_angle(strip_controls(t)).replace("|", "\\|")
            lines.append("%s | %s | %s | %s" % (f.id, cell(f.label), cell(f.display), direction))
        return "\n".join(lines)


def fmt_int(n: float) -> str:
    return "{:,}".format(int(round(n)))


def _sign(delta: float, decimals: int) -> int:
    r = round(delta, decimals)
    return 0 if r == 0 else (1 if r > 0 else -1)


def _totals(table: Table):
    clicks = sum(r.clicks for r in table.rows.values())
    impr = sum(r.impressions for r in table.rows.values())
    wpos = sum(r.position * r.impressions for r in table.rows.values())
    pos = wpos / impr if impr else None
    ctr = clicks / impr * 100 if impr else 0.0
    return clicks, impr, ctr, pos


def _movers(cur: Table, prev: Table):
    both = [(n, cur.rows[n].clicks - prev.rows[n].clicks) for n in cur.rows if n in prev.rows]
    gainers = sorted([x for x in both if x[1] > 0], key=lambda x: (-x[1], x[0]))[:TOP_N]
    losers = sorted([x for x in both if x[1] < 0], key=lambda x: (x[1], x[0]))[:TOP_N]
    return gainers, losers


def build_facts(cur_q: Table, prev_q: Table, cur_p: Table, prev_p: Table, client: str = "the client",
                current_label: str = "this month", previous_label: str = "last month") -> FactSet:
    fs = FactSet()

    def nm(text, where="query or page name"):
        return clean_name(text, fs.masker, fs.flags, where)

    fs.add("client.name", "client name", nm(client, "client name"), kind="text")
    fs.add("period.current", "current period label", nm(current_label, "period label"), kind="text")
    fs.add("period.previous", "previous period label", nm(previous_label, "period label"), kind="text")

    c_clicks, c_impr, c_ctr, c_pos = _totals(cur_p)
    p_clicks, p_impr, p_ctr, p_pos = _totals(prev_p)

    fs.add("total.clicks.current", "total clicks, current period", fmt_int(c_clicks))
    fs.add("total.clicks.previous", "total clicks, previous period", fmt_int(p_clicks))
    if p_clicks > 0:
        pct = (c_clicks - p_clicks) / p_clicks * 100
        fs.add("total.clicks.change", "change in total clicks (percent, size only)", "%.1f%%" % abs(pct),
               _sign(pct, 1))
    fs.add("total.impressions.current", "total impressions, current period", fmt_int(c_impr))
    fs.add("total.impressions.previous", "total impressions, previous period", fmt_int(p_impr))
    if p_impr > 0:
        pct = (c_impr - p_impr) / p_impr * 100
        fs.add("total.impressions.change", "change in total impressions (percent, size only)",
               "%.1f%%" % abs(pct), _sign(pct, 1))
    fs.add("total.ctr.current", "click-through rate (clicks / impressions), current period", "%.2f%%" % c_ctr)
    fs.add("total.ctr.previous", "click-through rate, previous period", "%.2f%%" % p_ctr)
    d_ctr = c_ctr - p_ctr
    fs.add("total.ctr.change", "change in click-through rate (percentage points, size only)",
           "%.2f percentage points" % abs(d_ctr), _sign(d_ctr, 2))
    if c_pos is not None and p_pos is not None:
        fs.add("total.position.current", "average position (impression-weighted), current period", "%.1f" % c_pos)
        fs.add("total.position.previous", "average position, previous period", "%.1f" % p_pos)
        d_pos = p_pos - c_pos  # positive = better (lower number)
        fs.add("total.position.change", "change in average position (places, size only; up = better, a lower number)",
               "%.1f places" % abs(d_pos), _sign(d_pos, 1))

    gainers, losers = _movers(cur_q, prev_q)
    for i, (name, d) in enumerate(gainers, 1):
        fs.add("gainer.%d.name" % i, "top gaining query #%d" % i, nm(name), kind="text")
        fs.add("gainer.%d.delta" % i, "clicks gained by query #%d (size only)" % i, fmt_int(d), 1)
    for i, (name, d) in enumerate(losers, 1):
        fs.add("loser.%d.name" % i, "top losing query #%d" % i, nm(name), kind="text")
        fs.add("loser.%d.delta" % i, "clicks lost by query #%d (size only)" % i, fmt_int(-d), -1)

    new = sorted([n for n in cur_q.rows if n not in prev_q.rows], key=lambda n: (-cur_q.rows[n].clicks, n))
    lost = sorted([n for n in prev_q.rows if n not in cur_q.rows], key=lambda n: (-prev_q.rows[n].clicks, n))
    fs.add("new.count", "number of queries that appear only in the current export", fmt_int(len(new)))
    for i, n in enumerate(new[:TOP_N], 1):
        fs.add("new.%d.name" % i, "new query #%d (by clicks)" % i, nm(n), kind="text")
        fs.add("new.%d.clicks" % i, "current clicks for new query #%d" % i, fmt_int(cur_q.rows[n].clicks))
    fs.add("lost.count", "number of queries that appear only in the previous export", fmt_int(len(lost)))
    for i, n in enumerate(lost[:TOP_N], 1):
        fs.add("lost.%d.name" % i, "query missing this period #%d (by previous clicks)" % i, nm(n), kind="text")
        fs.add("lost.%d.clicks" % i, "previous clicks for missing query #%d" % i, fmt_int(prev_q.rows[n].clicks))

    lo, hi = NEAR_POS_RANGE
    near = sorted([n for n, r in cur_q.rows.items() if lo <= r.position <= hi and r.impressions >= NEAR_MIN_IMPRESSIONS],
                  key=lambda n: (-cur_q.rows[n].impressions, n))
    for i, n in enumerate(near[:TOP_N], 1):
        r = cur_q.rows[n]
        fs.add("near.%d.name" % i, "near-page-1 query #%d (position 8-20, high impressions)" % i, nm(n), kind="text")
        fs.add("near.%d.position" % i, "average position of near-page-1 query #%d" % i, "%.1f" % r.position)
        fs.add("near.%d.impressions" % i, "impressions of near-page-1 query #%d" % i, fmt_int(r.impressions))

    pg, pl = _movers(cur_p, prev_p)
    if pg:
        fs.add("page.gainer.name", "page with the largest click gain", nm(pg[0][0]), kind="text")
        fs.add("page.gainer.delta", "clicks gained by that page (size only)", fmt_int(pg[0][1]), 1)
    if pl:
        fs.add("page.loser.name", "page with the largest click loss", nm(pl[0][0]), kind="text")
        fs.add("page.loser.delta", "clicks lost by that page (size only)", fmt_int(-pl[0][1]), -1)

    if any(t.raw_rows >= ROW_CAP for t in (cur_q, prev_q, cur_p, prev_p)):
        fs.caveats.append("row_cap")
        for key in ("new.count", "lost.count"):
            f = fs.by_key[key]
            f.label += " (partly an artefact of the export row cap: a query can be missing only because it fell outside the cap)"
    fs.flags = list(dict.fromkeys(fs.flags))
    return fs
