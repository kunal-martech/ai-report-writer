"""Deterministic draft validator. Code, not the model, decides whether a draft passes."""
from __future__ import annotations

import re
from dataclasses import dataclass
from typing import List

from .facts import FactSet

RAW_DIGIT = "raw_digit"
UNKNOWN_ID = "unknown_id"
DIRECTION = "direction"
MISSING_SECTION = "missing_section"
LENGTH = "length"
BANNED_WORD = "banned_word"
GUARANTEE = "guarantee"
MISSING_CAVEAT = "missing_caveat"
PII_LEAK = "pii_leak"
FAILURE_TYPES = [RAW_DIGIT, UNKNOWN_ID, DIRECTION, MISSING_SECTION, LENGTH, BANNED_WORD,
                 GUARANTEE, MISSING_CAVEAT, PII_LEAK]

REQUIRED_SECTIONS = ["Summary", "What went well", "What to watch", "Next steps"]
MIN_WORDS = 60
MAX_WORDS = 450

PLACEHOLDER_RE = re.compile(r"\{\{([^{}]*)\}\}")
VALID_ID_RE = re.compile(r"^F[1-9]\d*$")
MONTHS = "Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Oct|Nov|Dec"
DATE_RE = re.compile(r"(?<![\w])(?:[1-9]|[12]\d|3[01]) (?:%s) 20\d\d(?!\w)" % MONTHS)
HEADING_RE = re.compile(r"^##\s+(.+?)\s*#*\s*$", re.M)

BANNED_PHRASES = [
    "amazing", "awesome", "incredible", "skyrocket", "skyrocketed", "skyrocketing", "explosive",
    "game-changer", "game changer", "revolutionary", "unbeatable", "crushing", "crushed", "dominate",
    "dominating", "proves", "definitely", "clearly due to", "because of our work", "thanks to our",
    "as a result of our optimisation", "as a result of our optimization", "google rewarded",
    "google penalised", "google penalized", "the algorithm update caused",
]
BANNED_RE = re.compile(r"(?<![\w-])(?:%s)(?![\w-])" % "|".join(re.escape(p) for p in BANNED_PHRASES), re.I)

GUARANTEE_RE = re.compile(
    r"\bguarantee[sd]?\b|\bwill\s+(?:definitely\s+|certainly\s+)?(?:rank|reach|hit|dominate)\b"
    r"|\bwill\s+be\s+(?:#\s*1|number\s+one|first|on\s+page\s+one)\b|\bensure[sd]?\s+(?:top|first|#\s*1|page\s+one)\b"
    r"|\bnumber\s+one\b|\bpage\s+one\s+by\b", re.I)

CAVEAT_PHRASES = {
    "row_cap": ["this export may not include every query", "the long tail may be missing"],
}

EMAIL_RE = re.compile(r"[\w.+-]+@[\w-]+\.[\w.-]+|\[(?:email|phone)_?\d*\]")
PHONE_RE = re.compile(r"\+?\d[\d\s().-]{7,}\d")

UP_RE = re.compile(
    r"\b(?:rose|rise[sn]?|rising|grew|grow(?:s|th)?|increase[sd]?|increasing|gain(?:ed|s)?|climb(?:ed|s)?|"
    r"improve[sd]?|improving|higher|surged|jumped|up by|(?:were|was|went|is|are) up)\b", re.I)
DOWN_RE = re.compile(
    r"\b(?:fell|fall(?:s|en)?|drop(?:ped|s)?|declin(?:ed|es|ing)|decrease[sd]?|decreasing|lost|lose[s]?|"
    r"slipped|worsen(?:ed|s)?|lower|dipped|slid|shrank|down by|(?:were|was|went|is|are) down)\b", re.I)
CLAUSE_SPLIT_RE = re.compile(r"[.;:!?\n,]|\b(?:while|but|whereas|although|however|and)\b", re.I)


@dataclass
class ValidationError:
    type: str
    detail: str

    def __str__(self):
        return "%s: %s" % (self.type, self.detail)


def parse_sections(draft: str):
    """Return [(heading, body)] for each level-2 heading, in order."""
    matches = list(HEADING_RE.finditer(draft))
    out = []
    for i, m in enumerate(matches):
        end = matches[i + 1].start() if i + 1 < len(matches) else len(draft)
        out.append((m.group(1).strip(), draft[m.end():end]))
    return out


def word_count(draft: str) -> int:
    text = PLACEHOLDER_RE.sub(" ph ", draft)
    return len(re.findall(r"[A-Za-z0-9][A-Za-z0-9'’-]*", text))


def _snippet(text: str, m) -> str:
    s = max(0, m.start() - 15)
    return text[s:m.end() + 15].replace("\n", " ").strip()


def validate(draft: str, facts: FactSet) -> List[ValidationError]:
    errs: List[ValidationError] = []

    # unknown_id: any {{...}} that is not exactly an existing F# id
    for m in PLACEHOLDER_RE.finditer(draft):
        ident = m.group(1)
        if not VALID_ID_RE.match(ident) or ident not in facts.by_id:
            errs.append(ValidationError(UNKNOWN_ID, "placeholder {{%s}} is not in the facts table" % ident))

    # raw_digit: any digit outside placeholders and D Mon YYYY dates
    stripped = PLACEHOLDER_RE.sub(" ", draft)
    stripped = DATE_RE.sub(" ", stripped)
    seen = set()
    for m in re.finditer(r"\S*\d\S*", stripped):
        tok = m.group(0)
        if tok not in seen:
            seen.add(tok)
            errs.append(ValidationError(RAW_DIGIT, "digit in %r; write numbers only as {{F#}} placeholders" % tok))

    # direction
    for clause in CLAUSE_SPLIT_RE.split(draft):
        ids = [i for i in PLACEHOLDER_RE.findall(clause) if i in facts.by_id]
        if not ids:
            continue
        up, down = bool(UP_RE.search(clause)), bool(DOWN_RE.search(clause))
        for i in ids:
            sign = facts.by_id[i].sign
            if (sign == -1 and up and not down) or (sign == 1 and down and not up):
                errs.append(ValidationError(
                    DIRECTION, "{{%s}} is %s but the sentence says the opposite: %r"
                    % (i, "down" if sign == -1 else "up", clause.strip()[:80])))

    # sections
    titles = [t.lower() for t, _ in parse_sections(draft)]
    for s in REQUIRED_SECTIONS:
        if s.lower() not in titles:
            errs.append(ValidationError(MISSING_SECTION, "missing section '## %s'" % s))

    # length
    n = word_count(draft)
    if not MIN_WORDS <= n <= MAX_WORDS:
        errs.append(ValidationError(LENGTH, "%d words; allowed %d to %d" % (n, MIN_WORDS, MAX_WORDS)))

    # banned words
    for m in BANNED_RE.finditer(draft):
        errs.append(ValidationError(BANNED_WORD, "banned wording %r" % m.group(0)))

    # guarantee
    for m in GUARANTEE_RE.finditer(draft):
        errs.append(ValidationError(GUARANTEE, "guarantee or forecast wording: %r" % _snippet(draft, m)))

    # caveat
    low = draft.lower()
    for c in facts.caveats:
        phrases = CAVEAT_PHRASES.get(c, [])
        if phrases and not any(p in low for p in phrases):
            errs.append(ValidationError(MISSING_CAVEAT, "caveat '%s' applies; include one of: %s"
                                        % (c, "; ".join(repr(p) for p in phrases))))

    # pii
    nophs = PLACEHOLDER_RE.sub(" ", draft)
    if EMAIL_RE.search(nophs):
        errs.append(ValidationError(PII_LEAK, "email address or masked-contact token in draft"))
    for m in PHONE_RE.finditer(DATE_RE.sub(" ", nophs)):
        if sum(c.isdigit() for c in m.group(0)) >= 9:
            errs.append(ValidationError(PII_LEAK, "phone-number-like text in draft"))
            break
    return errs


def failure_types(errors) -> set:
    return {e.type for e in errors}
