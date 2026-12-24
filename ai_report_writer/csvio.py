"""Read Search Console Performance exports (Queries.csv / Pages.csv)."""
from __future__ import annotations

import csv
from dataclasses import dataclass
from typing import Dict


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


def parse_number(text: str, what: str = "number") -> float:
    cleaned = text.strip().replace(",", "")
    if cleaned.endswith("%"):
        cleaned = cleaned[:-1]
    try:
        return float(cleaned)
    except ValueError:
        raise InputError("cannot read %s from %r" % (what, text))


def read_table(path: str) -> Table:
    try:
        fh = open(path, newline="", encoding="utf-8-sig")
    except OSError as exc:
        raise InputError("cannot open %s: %s" % (path, exc.strerror or exc))
    with fh:
        reader = csv.reader(fh)
        try:
            header = [h.strip().lower() for h in next(reader)]
        except StopIteration:
            raise InputError("%s is empty" % path)
        needed = {}
        for col in ("clicks", "impressions", "position"):
            if col not in header:
                raise InputError("%s: missing column %r (found %s)" % (path, col, ", ".join(header)))
            needed[col] = header.index(col)
        rows: Dict[str, Row] = {}
        raw = 0
        for line in reader:
            if not line or not any(c.strip() for c in line):
                continue
            raw += 1
            if len(line) < len(header):
                raise InputError("%s: row %d has too few columns" % (path, raw + 1))
            name = line[0].strip()
            if not name:
                raise InputError("%s: row %d has no name" % (path, raw + 1))
            clicks = parse_number(line[needed["clicks"]], "clicks")
            impr = parse_number(line[needed["impressions"]], "impressions")
            pos = parse_number(line[needed["position"]], "position")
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
        return Table(rows, raw)
