"""Offline eval: run the validator over synthetic cases, report precision/recall per failure type."""
from __future__ import annotations

import json
import os
from typing import Dict, List, Tuple

from .facts import FactSet
from .validator import FAILURE_TYPES, failure_types, validate


def load_cases(cases_dir: str) -> List[dict]:
    names = sorted(n for n in os.listdir(cases_dir) if n.endswith(".json"))
    cases = []
    for n in names:
        with open(os.path.join(cases_dir, n), encoding="utf-8") as fh:
            case = json.load(fh)
        case["file"] = n
        cases.append(case)
    return cases


def run_eval(cases: List[dict]):
    stats: Dict[str, Dict[str, int]] = {t: {"tp": 0, "fp": 0, "fn": 0} for t in FAILURE_TYPES}
    mismatches: List[Tuple[str, set, set]] = []
    for case in cases:
        fs = FactSet.from_dict(case["facts"])
        got = failure_types(validate(case["draft"], fs))
        want = set(case["expected"])
        for t in FAILURE_TYPES:
            if t in got and t in want:
                stats[t]["tp"] += 1
            elif t in got:
                stats[t]["fp"] += 1
            elif t in want:
                stats[t]["fn"] += 1
        if got != want:
            mismatches.append((case["id"], want, got))
    return stats, mismatches


def _ratio(num: int, den: int) -> str:
    return "n/a" if den == 0 else "%.2f" % (num / den)


def format_report(cases: List[dict], stats, mismatches) -> str:
    lines = ["Offline eval: %d cases (validator only, no model)" % len(cases), "",
             "%-17s %4s %4s %4s %10s %7s" % ("failure type", "TP", "FP", "FN", "precision", "recall")]
    for t in FAILURE_TYPES:
        s = stats[t]
        lines.append("%-17s %4d %4d %4d %10s %7s" % (
            t, s["tp"], s["fp"], s["fn"], _ratio(s["tp"], s["tp"] + s["fp"]), _ratio(s["tp"], s["tp"] + s["fn"])))
    clean = sum(1 for c in cases if not c["expected"])
    lines += ["", "Cases with no expected failure (must stay clean): %d" % clean]
    if mismatches:
        lines.append("MISMATCHES:")
        for cid, want, got in mismatches:
            lines.append("  %s: expected %s, got %s" % (cid, sorted(want), sorted(got)))
    else:
        lines.append("All %d cases matched their expected failure types." % len(cases))
    return "\n".join(lines)
