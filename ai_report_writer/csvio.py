"""Read Search Console Performance exports (Queries.csv / Pages.csv)."""
from __future__ import annotations

import codecs
import csv
import io
import math
import re
from dataclasses import dataclass, field
from typing import Dict, List, Optional, Tuple


class InputError(Exception):
    """Bad or missing input data (CLI exit code 2)."""


@dataclass
class Row:
    clicks: float
    impressions: float
    position: float


@dataclass
class Table:
    rows: Dict[str, Row]
    raw_rows: int
    first_header: str = ""
    warnings: List[str] = field(default_factory=list)


_EU_THOUSANDS_DOT = re.compile(r"^\d{1,3}(?:\.\d{3})+$")          # 1.234 or 1.234.567
_EU_BOTH = re.compile(r"^\d{1,3}(?:\.\d{3})+,\d+$")               # 1.234,5
_COMMA_DECIMAL = re.compile(r"^\d+,\d+$")                          # 15,2  or 1234,5
_US_THOUSANDS = re.compile(r"^\d{1,3}(?:,\d{3})+(?:\.\d+)?$")      # 1,234 or 1,234.5


def parse_number(text: str, what: str = "number", integer: bool = False,
                 warnings: Optional[List[str]] = None) -> float:
    """Parse one cell.

    integer=True is for clicks and impressions (whole numbers). European formats are handled
    conservatively: a comma decimal is parsed only when it cannot be a US thousands separator
    (position column), otherwise the cell is rejected with a clear message. Never guesses on
    ambiguous values such as "1,234" in the position column.
    """
    raw = text.strip()
    cleaned = raw[:-1] if raw.endswith("%") else raw
    cleaned = cleaned.strip()
    if _EU_BOTH.match(cleaned) or (_COMMA_DECIMAL.match(cleaned) and not _US_THOUSANDS.match(cleaned)) \
            or (integer and _EU_THOUSANDS_DOT.match(cleaned)):
        if integer:
            raise InputError("%s %r looks like European number formatting (dot thousands or comma decimal); "
                             "re-export with English (US/UK) locale or convert the file" % (what, text))
        value = _eu_to_float(cleaned)
        if warnings is not None:
            warnings.append("%s value %r read as a European decimal (%s)" % (what, text, value))
        return _finite(value, what, text)
    if _COMMA_DECIMAL.match(cleaned) and _US_THOUSANDS.match(cleaned) and not integer:
        raise InputError("%s %r is ambiguous (1.234 or 1,234?); re-export with English locale" % (what, text))
    cleaned = cleaned.replace(",", "")
    try:
        value = float(cleaned)
    except ValueError:
        raise InputError("cannot read %s from %r" % (what, text))
    return _finite(value, what, text)


def _eu_to_float(cleaned: str) -> float:
    return float(cleaned.replace(".", "").replace(",", "."))


def _finite(value: float, what: str, text: str) -> float:
    if not math.isfinite(value):
        raise InputError("%s %r is not a finite number" % (what, text))
    return value


def read_text(path: str, what: str = "file") -> str:
    """Read a text file as UTF-8 (BOM allowed) or UTF-16 (when it has a BOM). Raises InputError."""
    try:
        with open(path, "rb") as fh:
            data = fh.read()
    except OSError as exc:
        raise InputError("cannot open %s: %s" % (path, exc.strerror or exc))
    try:
        if data.startswith((codecs.BOM_UTF16_LE, codecs.BOM_UTF16_BE)):
            return data.decode("utf-16")
        return data.decode("utf-8-sig")
    except UnicodeDecodeError:
        raise InputError("%s is not valid UTF-8 (or UTF-16 with a byte-order mark), so the %s cannot be "
                         "read. Re-save it as UTF-8, for example 'CSV UTF-8' in Excel" % (path, what))


def _first_line(text: str) -> str:
    return text.split("\n", 1)[0]


def read_table(path: str, expect: Optional[str] = None) -> Table:
    """Read one export. expect is 'quer' or 'page': the first header must contain it (catches swapped files)."""
    text = read_text(path, "CSV")
    first = _first_line(text)
    warnings: List[str] = []
    delim = ","
    if ";" in first and "," not in first:
        delim = ";"
        warnings.append("%s uses semicolons as the delimiter (typical of European Excel); read as such" % path)
    try:
        return _parse(io.StringIO(text, newline=""), path, delim, expect, warnings)
    except csv.Error as exc:
        raise InputError("%s is not a readable CSV: %s" % (path, exc))


def _parse(fh, path: str, delim: str, expect: Optional[str], warnings: List[str]) -> Table:
    reader = csv.reader(fh, delimiter=delim)
    try:
        header = [h.strip().lower() for h in next(reader)]
    except StopIteration:
        raise InputError("%s is empty" % path)
    if expect and expect not in header[0]:
        other = {"quer": "page", "page": "quer"}[expect]
        hint = " It looks like the other export (swapped files?)." if other in header[0] else ""
        raise InputError("%s: the first column should be %s, but it is %r.%s" % (
            path, "Queries" if expect == "quer" else "Pages", header[0], hint))
    needed = {}
    for col in ("clicks", "impressions", "position"):
        if col not in header:
            raise InputError("%s: missing column %r (found %s)" % (path, col, ", ".join(header)))
        needed[col] = header.index(col)
    rows: Dict[str, Row] = {}
    raw = 0
    cell_warnings: List[str] = []
    for line in reader:
        if not line or not any(c.strip() for c in line):
            continue
        raw += 1
        if len(line) < len(header):
            raise InputError("%s: row %d has too few columns" % (path, raw + 1))
        name = line[0].strip()
        if not name:
            raise InputError("%s: row %d has no name" % (path, raw + 1))
        try:
            clicks = parse_number(line[needed["clicks"]], "clicks", True)
            impr = parse_number(line[needed["impressions"]], "impressions", True)
            pos = parse_number(line[needed["position"]], "position", False, cell_warnings)
        except InputError as exc:
            raise InputError("%s: row %d: %s" % (path, raw + 1, exc))
        if clicks < 0 or impr < 0 or pos < 0:
            raise InputError("%s: row %d has a negative value" % (path, raw + 1))
        if name in rows:  # merge duplicates, position weighted by impressions
            old = rows[name]
            tot = old.impressions + impr
            wpos = (old.position * old.impressions + pos * impr) / tot if tot else pos
            rows[name] = Row(old.clicks + clicks, tot, wpos)
        else:
            rows[name] = Row(clicks, impr, pos)
    if not rows:
        raise InputError("%s has no data rows" % path)
    if cell_warnings:
        warnings.append("%s: %d position value(s) used a comma as the decimal mark and were converted "
                        "(first: %s). Check the export locale." % (path, len(cell_warnings), cell_warnings[0]))
    return Table(rows, raw, header[0], warnings)
