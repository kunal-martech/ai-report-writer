"""Deterministic draft validator. Code, not the model, decides whether a draft passes."""
from __future__ import annotations

import re
import unicodedata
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
DIRECTION_UNCLEAR = "direction_unclear"
BAD_STRUCTURE = "bad_structure"
UNSUPPORTED_CAUSE = "unsupported_cause"
LINK_OR_HTML = "link_or_html"
MALFORMED_PLACEHOLDER = "malformed_placeholder"
FAILURE_TYPES = [RAW_DIGIT, UNKNOWN_ID, DIRECTION, DIRECTION_UNCLEAR, MISSING_SECTION, BAD_STRUCTURE,
                 LENGTH, BANNED_WORD, GUARANTEE, UNSUPPORTED_CAUSE, LINK_OR_HTML, MALFORMED_PLACEHOLDER,
                 MISSING_CAVEAT, PII_LEAK]

REQUIRED_SECTIONS = ["Summary", "What went well", "What to watch", "Next steps"]
MIN_WORDS = 60
MAX_WORDS = 450

PLACEHOLDER_RE = re.compile(r"\{\{([^{}]*)\}\}")
VALID_ID_RE = re.compile(r"^F[1-9]\d*$")
HEADING_RE = re.compile(r"^##\s+(.+?)\s*#*\s*$", re.M)
ANY_HEADING_RE = re.compile(r"^[ \t]{0,3}#{1,6}(?:\s.*)?$", re.M)
LINK_RE = re.compile(r"https?://|\bwww\.|\]\(|[<>]", re.I)

# Number words. "one" is handled separately: allowed only in "one of ..." and "no one".
NUMBER_WORDS = (
    "zero two three four five six seven eight nine ten eleven twelve thirteen fourteen fifteen sixteen "
    "seventeen eighteen nineteen twenty thirty forty fifty sixty seventy eighty ninety "
    "hundred hundreds thousand thousands million millions billion billions dozen dozens half halves "
    "double doubled doubles doubling triple tripled triples tripling percent").split()
NUMBER_WORD_RE = re.compile(r"(?<![\w'-])(?:%s|per\s+cent)(?![\w'-])" % "|".join(NUMBER_WORDS), re.I)
ONE_RE = re.compile(r"(?<![\w'-])one(?![\w'-])", re.I)
ONE_OK_AFTER_RE = re.compile(r"\s+of\b", re.I)
ONE_OK_BEFORE_RE = re.compile(r"\bno\s+$", re.I)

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
    r"|\bnumber\s+one\b|\bpage\s+one\s+by\b"
    r"|\bwill\s+(?:definitely\s+|certainly\s+|soon\s+|likely\s+)?(?:increase|grow|improve|rise|rank|double|recover)\b"
    r"|\bexpected\s+to\b|\bpromis(?:e[sd]?|ing)\b|\bshould\s+reach\b|\bset\s+to\b", re.I)
CAUSE_RE = re.compile(r"\b(?:because\s+of|due\s+to|caused\s+by|thanks\s+to|as\s+a\s+result\s+of)\b", re.I)

CAVEAT_PHRASES = {
    "row_cap": ["this export may not include every query", "the long tail may be missing"],
}

EMAIL_RE = re.compile(r"[\w.+-]+@[\w-]+\.[\w.-]+|\[(?:email|phone)_?\d*\]")
PHONE_RE = re.compile(r"\+?\d[\d\s().-]{7,}\d")

UP_WORDS = set("""rose rise rises risen rising grew grow grows growing growth increase increased increases increasing
gain gains gained gaining climb climbed climbs improve improved improves improving higher up surged surge surges
jumped soared soar soars""".split())
DOWN_WORDS = set("""fell fall falls fallen falling drop dropped drops dropping decline declined declines declining
decrease decreased decreases decreasing lost lose loses losing loss slipped slip slips worsen worsened worsens lower
dipped dip slid shrank shrink down plummeted slumped slump""".split())
# "follow up", "break down" etc. are not direction words.
PHRASAL_PRECEDING = {"up": {"follow", "set", "back", "make", "sign", "wrap", "pick", "catch", "line", "mix", "speed",
                            "ramp", "clean", "keep", "check", "look", "line"},
                     "down": {"break", "write", "slow", "narrow", "drill", "settle", "note", "track", "shut", "cut",
                              "calm", "close", "look"}}
NEGATIONS = {"not", "no", "never", "without", "neither", "nor", "cannot", "hardly", "barely"}
TOKEN_RE = re.compile(r"\{\{[^{}]*\}\}|[A-Za-z][A-Za-z'\u2019]*|,")
CLAUSE_BREAKS = {"then"}
CLAUSE_STARTERS = {"then", "and", "but", "while", "so", "whereas", "which"}  # after a comma these start a new clause
# Words that are direction claims only as verbs; after a placeholder they are nouns ("{{F10}} click loss").
NOUN_PRONE = {"gain", "gains", "loss", "growth", "increase", "decrease", "decline", "drop", "rise", "fall"}
SENTENCE_SPLIT_RE = re.compile(r"[.!?;\n]+")
DIRECTION_WINDOW = 8
NEGATION_WINDOW = 3
DOUBLE_PCT_RE = re.compile(r"\{\{F[1-9]\d*\}\}[ \t]*%")
STRAY_BRACE_RE = re.compile(r"[{}]")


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


def _direction_of(tok: str, prev):
    """Return +1/-1 if tok is an up/down word in context, else 0."""
    t = tok.lower().replace("\u2019", "'")
    if t in UP_WORDS and not (t == "up" and prev in PHRASAL_PRECEDING["up"]):
        return 1
    if t in DOWN_WORDS and not (t == "down" and prev in PHRASAL_PRECEDING["down"]):
        return -1
    return 0


def _check_direction(draft: str, facts: FactSet, errs: List[ValidationError]) -> None:
    """Each placeholder is checked against the nearest direction word up to DIRECTION_WINDOW tokens before it,
    in the same sentence ("then", or a comma followed by and/but/while/so, ends the clause). A directional placeholder between them stops the scan,
    so a verb binds to the first number after it. Negated direction words give direction_unclear."""
    for sentence in SENTENCE_SPLIT_RE.split(draft):
        toks = TOKEN_RE.findall(sentence)
        for idx, tok in enumerate(toks):
            if not tok.startswith("{{"):
                continue
            fid = tok[2:-2]
            fact = facts.by_id.get(fid)
            if fact is None or fact.kind != "number":
                continue
            found = None
            for k in range(idx - 1, max(-1, idx - 1 - DIRECTION_WINDOW), -1):
                if toks[k] in CLAUSE_BREAKS or (toks[k] == "," and k + 1 < idx
                                                and toks[k + 1].lower() in CLAUSE_STARTERS):
                    break
                if toks[k].startswith("{{"):
                    prev_fact = facts.by_id.get(toks[k][2:-2])
                    if prev_fact is not None and prev_fact.kind == "number":
                        break
                    continue
                prev = toks[k - 1].lower() if k > 0 else None
                d = _direction_of(toks[k], prev)
                if d and toks[k].lower() in NOUN_PRONE and any(
                        t.startswith("{{") for t in toks[max(0, k - 2):k]):
                    continue  # noun use right after a figure: "{{F10}} click loss"
                if d:
                    found = (k, d)
                    break
            if not found:
                continue
            k, d = found
            context = " ".join(toks[max(0, k - NEGATION_WINDOW):idx + 1])[:80]
            if any(t.lower().replace("\u2019", "'") in NEGATIONS or t.lower().endswith("n't")
                   for t in toks[max(0, k - NEGATION_WINDOW):k]):
                errs.append(ValidationError(
                    DIRECTION_UNCLEAR, "negated direction word before {{%s}}; state the movement positively: %r"
                    % (fid, context)))
            elif fact.sign == 0:
                errs.append(ValidationError(
                    DIRECTION, "{{%s}} has no direction but the sentence says it %s: %r"
                    % (fid, "rose" if d > 0 else "fell", context)))
            elif fact.sign != d:
                errs.append(ValidationError(
                    DIRECTION, "{{%s}} is %s but the sentence says the opposite: %r"
                    % (fid, "down" if fact.sign < 0 else "up", context)))


def _check_structure(draft: str, errs: List[ValidationError]) -> None:
    required = [s.lower() for s in REQUIRED_SECTIONS]
    lines = [m.group(0).strip() for m in ANY_HEADING_RE.finditer(draft)]
    first = ANY_HEADING_RE.search(draft)
    if first is None or draft[:first.start()].strip():
        errs.append(ValidationError(BAD_STRUCTURE, "draft must start with the heading '## %s'" % REQUIRED_SECTIONS[0]))
    else:
        m = HEADING_RE.match(first.group(0).strip())
        if not m or m.group(1).strip().lower() != required[0]:
            errs.append(ValidationError(BAD_STRUCTURE, "first heading must be '## %s'" % REQUIRED_SECTIONS[0]))
    seen = []
    for h in lines:
        m = HEADING_RE.match(h)
        title = m.group(1).strip().lower() if m else None
        if title is None or title not in required:
            errs.append(ValidationError(BAD_STRUCTURE, "unexpected heading %r; use only: %s"
                                        % (h[:40], ", ".join("## " + r for r in REQUIRED_SECTIONS))))
        elif title in seen:
            errs.append(ValidationError(BAD_STRUCTURE, "duplicate heading '## %s'" % h[3:].strip()))
        else:
            seen.append(title)
    expected_order = [r for r in required if r in seen]
    if seen != expected_order:
        errs.append(ValidationError(BAD_STRUCTURE, "headings out of order; required order: %s"
                                    % ", ".join(REQUIRED_SECTIONS)))
    for r, name in zip(required, REQUIRED_SECTIONS):
        if r not in seen:
            errs.append(ValidationError(MISSING_SECTION, "missing section '## %s'" % name))


def validate(draft: str, facts: FactSet) -> List[ValidationError]:
    errs: List[ValidationError] = []

    # unknown_id: any {{...}} that is not exactly an existing F# id
    for m in PLACEHOLDER_RE.finditer(draft):
        ident = m.group(1)
        if not VALID_ID_RE.match(ident) or ident not in facts.by_id:
            errs.append(ValidationError(UNKNOWN_ID, "placeholder {{%s}} is not in the facts table" % ident))

    nophs = PLACEHOLDER_RE.sub(" ", draft)

    # malformed_placeholder: stray braces outside any {{...}}, and {{F#}}% (the value already carries its unit)
    if STRAY_BRACE_RE.search(nophs):
        errs.append(ValidationError(MALFORMED_PLACEHOLDER, "stray '{' or '}' outside a valid {{F#}} placeholder"))

    # raw_digit: any digit, number word or '%' outside placeholders. No date exception: dates are placeholders.
    seen = set()
    for m in re.finditer(r"\S*\d\S*", nophs):
        tok = m.group(0)
        if tok not in seen:
            seen.add(tok)
            errs.append(ValidationError(RAW_DIGIT, "digit in %r; write numbers only as {{F#}} placeholders" % tok))
    for m in NUMBER_WORD_RE.finditer(nophs):
        w = m.group(0).lower()
        if w not in seen:
            seen.add(w)
            errs.append(ValidationError(RAW_DIGIT, "number word %r; write numbers only as {{F#}} placeholders" % m.group(0)))
    for m in ONE_RE.finditer(nophs):
        if ONE_OK_AFTER_RE.match(nophs, m.end()) or ONE_OK_BEFORE_RE.search(nophs[:m.start()]):
            continue
        if "one" not in seen:
            seen.add("one")
            errs.append(ValidationError(RAW_DIGIT, "number word 'one' (only 'one of' and 'no one' are allowed)"))
    for c in sorted({c for c in nophs if ord(c) > 127 and unicodedata.numeric(c, None) is not None}):
        errs.append(ValidationError(RAW_DIGIT, "numeric character %r; write numbers only as {{F#}} placeholders" % c))
    if "%" in DOUBLE_PCT_RE.sub(" ", draft).replace("{{", "").replace("}}", "") and not any(
            "%" in e.detail for e in errs if e.type == RAW_DIGIT):
        errs.append(ValidationError(RAW_DIGIT, "'%' sign outside a placeholder; the fact value already carries its unit"))
    for m in DOUBLE_PCT_RE.finditer(draft):
        errs.append(ValidationError(MALFORMED_PLACEHOLDER, "%r: the fact value already includes its unit" % m.group(0)))

    # direction and direction_unclear
    _check_direction(draft, facts, errs)

    # structure and sections
    _check_structure(draft, errs)

    # length
    n = word_count(draft)
    if not MIN_WORDS <= n <= MAX_WORDS:
        errs.append(ValidationError(LENGTH, "%d words; allowed %d to %d" % (n, MIN_WORDS, MAX_WORDS)))

    # banned words
    for m in BANNED_RE.finditer(draft):
        errs.append(ValidationError(BANNED_WORD, "banned wording %r" % m.group(0)))

    # guarantee and forecasts
    for m in GUARANTEE_RE.finditer(draft):
        errs.append(ValidationError(GUARANTEE, "guarantee or forecast wording: %r" % _snippet(draft, m)))

    # unsupported cause (the report has no source for causes, so any causal phrase fails)
    for m in CAUSE_RE.finditer(draft):
        errs.append(ValidationError(UNSUPPORTED_CAUSE, "causal wording needs a source: %r" % _snippet(draft, m)))

    # links and html
    for m in LINK_RE.finditer(nophs):
        errs.append(ValidationError(LINK_OR_HTML, "link or HTML outside a placeholder: %r" % _snippet(nophs, m)))

    # caveat
    low = draft.lower()
    for c in facts.caveats:
        phrases = CAVEAT_PHRASES.get(c, [])
        if phrases and not any(p in low for p in phrases):
            errs.append(ValidationError(MISSING_CAVEAT, "caveat '%s' applies; include one of: %s"
                                        % (c, "; ".join(repr(p) for p in phrases))))

    # pii
    if EMAIL_RE.search(nophs):
        errs.append(ValidationError(PII_LEAK, "email address or masked-contact token in draft"))
    for m in PHONE_RE.finditer(nophs):
        if sum(c.isdigit() for c in m.group(0)) >= 9:
            errs.append(ValidationError(PII_LEAK, "phone-number-like text in draft"))
            break
    return errs


def failure_types(errors) -> set:
    return {e.type for e in errors}
