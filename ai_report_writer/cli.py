"""Command-line entry point. Exit codes: 0 ok, 1 validation failing after retries, 2 bad input, 3 API/auth failure."""
from __future__ import annotations

import argparse
import json
import os
import sys
from typing import List, Optional

from . import __version__
from .csvio import InputError, read_table
from .evals import format_report, load_cases, run_eval
from .facts import build_facts
from .models import (DEFAULT_MODEL, MAX_TOKENS, AnthropicModel, ApiError, MockModel, estimate_cost, redact)
from .pipeline import run_pipeline
from .prompt import SYSTEM, build_user
from .render import render_html, render_markdown

EXIT_OK, EXIT_VALIDATION, EXIT_INPUT, EXIT_API = 0, 1, 2, 3
FILES = {"current_queries": "current-Queries.csv", "previous_queries": "previous-Queries.csv",
         "current_pages": "current-Pages.csv", "previous_pages": "previous-Pages.csv"}


class _Parser(argparse.ArgumentParser):
    def error(self, message):
        self.print_usage(sys.stderr)
        sys.stderr.write("error: %s\n" % message)
        raise SystemExit(EXIT_INPUT)


def build_parser() -> argparse.ArgumentParser:
    p = _Parser(prog="python3 -m ai_report_writer",
                description="Turn two Search Console exports into a draft client report. "
                            "The AI writes words only; code inserts every number. Use 'eval' as the first "
                            "argument to run the offline validator evals.")
    p.add_argument("--version", action="version", version=__version__)
    p.add_argument("--dir", help="folder holding current-Queries.csv, previous-Queries.csv, "
                                 "current-Pages.csv and previous-Pages.csv")
    for key, name in FILES.items():
        p.add_argument("--" + key.replace("_", "-"), help="path to %s (overrides --dir)" % name)
    p.add_argument("--client", default="the client", help="client name shown in the report")
    p.add_argument("--current-label", default="this month", help="label for the current period")
    p.add_argument("--previous-label", default="last month", help="label for the previous period")
    p.add_argument("--notes", help="text file of agency notes (what was done this month)")
    p.add_argument("--out", default="report-out", help="output folder (default: report-out)")
    p.add_argument("--mock", action="store_true", help="use the deterministic fake model (no API, no cost)")
    p.add_argument("--mock-mode", choices=["flaky", "clean", "stubborn"], default="flaky",
                   help="mock behaviour: flaky = wrong on attempt 1 (default), clean, stubborn = always wrong")
    p.add_argument("--model", default=DEFAULT_MODEL, help="real mode model (default: %s)" % DEFAULT_MODEL)
    p.add_argument("--max-retries", type=int, default=2, help="retries after a failed attempt (default 2)")
    p.add_argument("--yes", action="store_true", help="real mode: skip the cost confirmation")
    return p


def _resolve_paths(args) -> dict:
    paths = {}
    for key, name in FILES.items():
        explicit = getattr(args, key)
        if explicit:
            paths[key] = explicit
        elif args.dir:
            paths[key] = os.path.join(args.dir, name)
        else:
            raise InputError("give --dir or all four of --current-queries, --previous-queries, "
                             "--current-pages, --previous-pages")
    return paths


def _eval_main(argv: List[str]) -> int:
    here = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    p = _Parser(prog="python3 -m ai_report_writer eval")
    p.add_argument("--cases", default=os.path.join(here, "evals", "cases"))
    args = p.parse_args(argv)
    try:
        cases = load_cases(args.cases)
    except OSError as exc:
        sys.stderr.write("error: cannot read cases: %s\n" % exc)
        return EXIT_INPUT
    if not cases:
        sys.stderr.write("error: no cases found in %s\n" % args.cases)
        return EXIT_INPUT
    stats, mismatches = run_eval(cases)
    print(format_report(cases, stats, mismatches))
    return EXIT_VALIDATION if mismatches else EXIT_OK


def main(argv: Optional[List[str]] = None, client=None, input_fn=input) -> int:
    argv = list(sys.argv[1:] if argv is None else argv)
    if argv and argv[0] == "eval":
        return _eval_main(argv[1:])
    if argv and argv[0] == "run":
        argv = argv[1:]
    args = build_parser().parse_args(argv)
    try:
        return _run(args, client, input_fn)
    except InputError as exc:
        sys.stderr.write("error: %s\n" % redact(str(exc)))
        return EXIT_INPUT
    except ApiError as exc:
        sys.stderr.write("error: %s\n" % redact(str(exc)))
        return EXIT_API


def _run(args, client, input_fn) -> int:
    if args.max_retries < 0 or args.max_retries > 5:
        raise InputError("--max-retries must be between 0 and 5")
    paths = _resolve_paths(args)
    tables = {k: read_table(v) for k, v in paths.items()}
    notes = None
    if args.notes:
        try:
            with open(args.notes, encoding="utf-8") as fh:
                notes = fh.read()
        except OSError as exc:
            raise InputError("cannot read notes file: %s" % (exc.strerror or exc))
    facts = build_facts(tables["current_queries"], tables["previous_queries"], tables["current_pages"],
                        tables["previous_pages"], args.client, args.current_label, args.previous_label)

    calls = args.max_retries + 1
    if args.mock:
        model = MockModel(facts, args.mock_mode)
        print("[MOCK] using the deterministic fake model (mode: %s). No API call is made." % args.mock_mode)
    else:
        ceiling = estimate_cost(SYSTEM, build_user(facts, notes), calls)
        print("Real mode: model %s, up to %d API calls, cost ceiling about $%.2f "
              "(Sonnet 5.5 list prices; actual cost is usually lower)." % (args.model, calls, ceiling))
        if not args.yes:
            try:
                answer = input_fn("Proceed? [y/N] ")
            except EOFError:
                answer = ""
            if answer.strip().lower() not in ("y", "yes"):
                print("Aborted. No API call was made.")
                return EXIT_OK
        model = AnthropicModel(args.model, client=client)

    result = run_pipeline(model, facts, notes, args.max_retries)
    for a in result.attempts:
        status = "passed" if not a.errors else "FAILED (%d errors)" % len(a.errors)
        print("%sattempt %d: %s" % ("[MOCK] " if args.mock else "", a.number, status))
        for e in a.errors:
            print("    - " + e)

    client_display = facts.by_key["client.name"].display
    errors = result.errors
    md = render_markdown(result.draft, facts, client_display, args.mock, result.ok, errors, len(result.attempts))
    page = render_html(result.draft, facts, client_display, args.mock, result.ok, errors, len(result.attempts))
    os.makedirs(args.out, exist_ok=True)
    log = {"mock": args.mock, "mode": args.mock_mode if args.mock else None,
           "model": None if args.mock else args.model, "ok": result.ok,
           "attempts": [{"number": a.number, "stop_reason": a.stop_reason, "errors": a.errors} for a in result.attempts]}
    for name, content in (("report.md", md), ("report.html", page),
                          ("facts.json", json.dumps(facts.to_dict(), indent=2) + "\n"),
                          ("run-log.json", json.dumps(log, indent=2) + "\n")):
        with open(os.path.join(args.out, name), "w", encoding="utf-8") as fh:
            fh.write(content)
    print("%sWrote %s (report.md, report.html, facts.json, run-log.json)" % ("[MOCK] " if args.mock else "", args.out))
    if result.ok:
        print("Validator passed. This is still a DRAFT: a person must review and approve it.")
        return EXIT_OK
    print("Validator still failing after %d attempts. Draft written with errors listed; do not send." % len(result.attempts))
    return EXIT_VALIDATION
