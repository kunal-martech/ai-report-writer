# ai-report-writer

A command-line tool that turns two Google Search Console exports (this month and last month) into a draft client report. The AI writes the words. Code supplies every number. A person approves the result before it goes anywhere.

It implements the product plan in [ai-feature-case-study](https://github.com/kunal-martech/ai-feature-case-study). Python 3.9 or newer, no dependencies except for real mode (`pip install anthropic`).

## Why the AI never types a number

Language models get numbers wrong in ways that look fine on the page: a rise written as a fall, a 13% drop written as 3%. In a client report that is expensive. So:

1. Code reads the exports and computes the facts: totals, click-through rate, average position, biggest gainers and losers, new and lost queries, queries stuck just off page one. Each fact gets an ID (`F1`, `F2`, ...) and a ready-formatted display value.
2. The model sees the facts table and writes the narrative using placeholders like `{{F12}}`.
3. A validator rejects any draft with a typed digit or number word, an unknown or malformed placeholder, a wrong or unclear direction, wrong structure, bad length, hype words, guarantees, causal claims, links or HTML, a missing export-limit caveat, or an email or phone number (14 failure types). Rejected drafts go back to the model with the errors, up to 2 retries. If it still fails, the report body is a fixed template filled only from the facts, and the rejected AI draft sits in a collapsed appendix.
4. Code swaps the placeholders for the real values and writes Markdown and HTML.

## Quick start (no API key, no cost)

```
python3 -m ai_report_writer --mock --dir samples --client "Example Shoes" --out report-out
```

The mock model deliberately gets attempt 1 wrong, so you see the retry:

```
[MOCK] attempt 1: FAILED (3 errors)
    - raw_digit: digit in '12%' ...
    - direction: {{F6}} is down but the sentence says the opposite ...
[MOCK] attempt 2: passed
```

Open `report-out/report.html` in a browser. A finished example is in [samples/sample-report](samples/sample-report). All sample data is made up.

Your own data: export Queries and Pages from the Search Console Performance report for each month, name the four files `current-Queries.csv`, `previous-Queries.csv`, `current-Pages.csv`, `previous-Pages.csv`, and pass the folder with `--dir`. Or give each file with `--current-queries` and so on. Useful options: `--client`, `--current-label "Nov 2026"`, `--previous-label "Oct 2026"`, `--notes notes.txt` (what the agency did this month).

## Real mode

```
pip install anthropic
export ANTHROPIC_API_KEY=...        # read by the SDK, never by this tool
python3 -m ai_report_writer --dir my-exports --client "Client name"
```

Before the cost prompt it checks that the `anthropic` package is installed and that `ANTHROPIC_API_KEY` (or `ANTHROPIC_AUTH_TOKEN`) is set (exit 3 if not). It then prints the number of API calls and a cost ceiling, and asks y/N (`--yes` skips the question). Answering no, end of input, or no terminal without `--yes` exits 2. The client is created with `max_retries=0`: the SDK's own automatic retries (default 2) would otherwise multiply the call count, so the ceiling would not be exact. The cost is that one transient API error (rate limit, 5xx) ends the run with exit 3 instead of being retried silently. Default model is `claude-sonnet-5-5`, 3000 output tokens per call. The ceiling uses Sonnet 5.5 list prices from the plan (USD 2 input, USD 10 output per million tokens); check current prices before relying on it.

**Real mode was run 11 times on 25 Dec 2026 through the Claude Code CLI (1 run, then 10 repeats; see the last section); otherwise it is covered by tests that use a fake client.** Expect to tune the prompt on first real use.

## Review and approval

Every report carries a "DRAFT — needs human approval" banner. Nothing is sent anywhere. The account manager should:

1. Check `report.html`. Hover any highlighted value to see its fact ID and meaning; the "Facts used" table at the bottom lists all values.
2. Read the prose for claims the validator cannot check: a cause the notes do not support, a tone the client would dislike.
3. Fix the wording, then send it themselves.

If the validator still fails after the retries (exit 1), the report body is an automatic baseline summary built only from the facts, with the errors in a red box and the rejected AI draft in a collapsed appendix marked "rejected". Do not send it. Existing output is never overwritten: if `--out` already holds a report, the next free `-2`, `-3` folder is used.

## Output files

`report.md`, `report.html` (self-contained, strict Content-Security-Policy, all text escaped, no scripts), `facts.json`, `run-log.json` (attempts, stop reasons, errors, input warnings). Mock output is labelled MOCK everywhere.

## Exit codes

| Code | Meaning |
|---|---|
| 0 | Draft passed validation |
| 1 | Validation still failing after retries; draft written with errors listed |
| 2 | Bad input: missing or swapped files, wrong columns, non-numeric or non-finite values, undecodable file, unwritable `--out`, bad flags, cost prompt declined or unanswered |
| 3 | API or authentication failure, missing API key, or the `anthropic` package is missing |

## Offline evals

```
python3 -m ai_report_writer eval
```

Runs the validator over 62 synthetic cases in [evals/cases](evals/cases): 50 deliberately bad drafts covering all 14 failure types and 12 clean drafts that must pass (some are tricky: "one-off", placeholders next to punctuation, relative date phrases, British spelling, phrasal verbs such as "break down"). It prints precision and recall per type. No model, no network, same result every time. The command exits 1 when any case does not match; it currently exits 0.

Cases per type (n) and measured result: raw_digit 15, unknown_id 3, direction 5, direction_unclear 3, missing_section 3, bad_structure 3, length 3, banned_word 3, guarantee 4, unsupported_cause 3, link_or_html 3, malformed_placeholder 3, missing_caveat 2, pii_leak 3. Precision and recall are 1.00 for every type on all 62 cases (direction: 5 true positives, 0 false positives, 0 misses).

**Bug found by this eval set and fixed:** `clean-noun-gain-loss-before-number`. A clean draft was flagged as `direction` because "loss" and "gain" used as nouns ("the {{F10}} click loss, then break down the {{F9}} gain by page ...") were read as direction words and bound to the next number across a comma. The fix stops the scan at "then" and at a comma that starts a new clause (and/but/while/so), and ignores gain/loss-type nouns that directly follow a figure. The case stays as a regression test.

**This is a regression check, not a quality measure.** The cases were written by the same author as the validator (the 15 newest by a model reading the validator code), so a high score shows the checks do what the author intended, not that they catch everything real models do. n is 2 to 5 for most types. The plan called for about 60 cases; this set meets that, but it has no real model output.

## Limitations

- Real mode not run against the Anthropic API directly. Real-model runs were made through the Claude Code CLI (see "Real-model run" below): 11 runs of 1 call each, all passed on the first attempt. That is too few to say anything about retry rates or real failure types.
- Direction check is a heuristic: it matches direction words to the numbers in the same clause. It misses negations ("did not rise") and sentences that mix several facts.
- Digits and number words ("one", "half", "percent") are blocked everywhere, including "Q4" and numbered lists. Dates must also be placeholders.
- Numbers in agency notes cannot be quoted: the model is told not to copy digits from the notes, and the validator rejects any digit outside a placeholder. Put figures you want in the report into the exports, not the notes.
- Totals come from the Pages export. Search Console exports are capped at 1,000 rows per file; when a file reaches the cap the report must say the long tail may be missing. Anonymised queries never appear in the Queries export.
- Average position is weighted by impressions; click-through rate is recomputed from total clicks and impressions.
- Only Search Console exports are read. No GA4 data.
- The tool cannot tell whether a cause is true. It only blocks the model from stating causes the validator can recognise as banned phrasing; the notes file is passed to the model as data and a person must check causes.
- Emails and phone numbers in query text and notes are masked before they reach the model, with stable tokens (`[email_1]`, `[phone_1]`). A phone is a `+` number with 8 or more digits, or 10 or more digits that are not years or dates; bare digit runs count only if they look like an Indian, US or UK number, so order IDs and date-like URLs are left alone. Other personal data (names) is not detected.
- Query, page and period names are pre-filtered before the prompt: control and zero-width characters and newlines removed, `<` and `>` escaped in the prompt, names over 200 characters truncated, and instruction-like text ("ignore previous", "system prompt", "you are now") replaced with `[flagged text]` and noted in the report. This lowers injection risk; it does not remove it.
- Input formats: UTF-8 and UTF-16 (with byte-order mark) are read; other encodings exit 2. Semicolon-delimited files are read with a warning. European decimals in Position ("15,2", "1.234,5") are converted with a warning; in Clicks and Impressions, and for ambiguous values such as "1,234" in Position, the file is rejected. The first column must be Queries or Pages as expected (English export headers only).
- At the 1,000-row cap the caveat also says that the new and lost query counts are partly artefacts of the cap.
- Query text is passed to the model as data inside tags. A hostile query could still try to steer the model; the validator limits the damage but does not prove safety.

## Tests

285 offline unittest tests, passing on python3 3.14.2 and /usr/bin/python3 3.9.6, under a second each run:

```
python3 -m unittest discover -s tests -t .
```

## Layout

`ai_report_writer/` code (`facts.py`, `validator.py`, `prompt.py`, `pipeline.py`, `models.py`, `render.py`, `evals.py`, `cli.py`); `tests/`; `evals/cases/`; `samples/`; [docs/product-notes.md](docs/product-notes.md) (what was built, departures from the plan).

MIT licence. Copyright (c) 2026 Kunal Yadav.

## Real-model run (25 Dec 2026)

`samples/` with `--client "Example Shoes"`: 1 API call, validator passed on attempt 1 (no retries). The report is a draft that needs human review. Files: `samples/real-run-2026-12-25/report/`.

How it was run: through the Claude Code CLI (`claude -p`, Sonnet, Claude Code's system prompt replaced, tools disabled), using a local stand-in for the `anthropic` package, not the Anthropic API directly. Effort, structured output and server-side settings were not applied. The CLI's organization settings injected a memory-file instruction in a first attempt, so the stand-in appends a note telling the model to ignore it; that attempt was discarded and the run repeated. This is one small run: it shows real behaviour, not a benchmark.

Repeat run, 10 times on the same `samples/` with the default settings (files: `samples/real-run-2026-12-25-n10/run-01` to `run-10`, each with a `run-log.json`; `stdout-NN.txt` holds the console output):

| Runs | First-attempt pass | Wilson 95% interval | Retries | Fallbacks | API calls | Error types seen |
|---|---|---|---|---|---|---|
| 10 | 10 of 10 (100%) | 72% to 100% | 0 | 0 | 10 (1 per run) | none |

All 10 runs passed the validator on attempt 1. With 10 runs the true first-attempt pass rate could still be as low as about 72%, and one input set and one model say nothing about other exports; no real failure type has been observed yet, so the validator's real-world retry behaviour is still untested. Outputs were checked for leaked memory-file, build-log and local-path text: none found.
