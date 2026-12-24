# ai-report-writer

A command-line tool that turns two Google Search Console exports (this month and last month) into a draft client report. The AI writes the words. Code supplies every number. A person approves the result before it goes anywhere.

It implements the product plan in [ai-feature-case-study](https://github.com/kunal-martech/ai-feature-case-study). Python 3.9 or newer, no dependencies except for real mode (`pip install anthropic`).

## Why the AI never types a number

Language models get numbers wrong in ways that look fine on the page: a rise written as a fall, a 13% drop written as 3%. In a client report that is expensive. So:

1. Code reads the exports and computes the facts: totals, click-through rate, average position, biggest gainers and losers, new and lost queries, queries stuck just off page one. Each fact gets an ID (`F1`, `F2`, ...) and a ready-formatted display value.
2. The model sees the facts table and writes the narrative using placeholders like `{{F12}}`.
3. A validator rejects any draft with a typed digit, an unknown ID, a wrong direction ("rose" next to a falling number), a missing section, bad length, hype words, guarantees, a missing export-limit caveat, or an email or phone number. Rejected drafts go back to the model with the errors, up to 2 retries.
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

It prints the number of API calls and a cost ceiling, then asks y/N (`--yes` skips the question). Default model is `claude-sonnet-5-5`, 3000 output tokens per call. The ceiling uses Sonnet 5.5 list prices from the plan (USD 2 input, USD 10 output per million tokens); check current prices before relying on it.

**Real mode has not been run for this repository. There was no API key.** It is covered only by tests that use a fake client. Expect to tune the prompt on first real use.

## Review and approval

Every report carries a "DRAFT — needs human approval" banner. Nothing is sent anywhere. The account manager should:

1. Check `report.html`. Hover any highlighted value to see its fact ID and meaning; the "Facts used" table at the bottom lists all values.
2. Read the prose for claims the validator cannot check: a cause the notes do not support, a tone the client would dislike.
3. Fix the wording, then send it themselves.

If the validator still fails after the retries, the draft is still written with a red error box listing the problems. Do not send it.

## Output files

`report.md`, `report.html` (self-contained, strict Content-Security-Policy, all text escaped, no scripts), `facts.json`, `run-log.json` (attempts and errors). Mock output is labelled MOCK everywhere.

## Exit codes

| Code | Meaning |
|---|---|
| 0 | Draft passed validation (or you answered N at the cost prompt) |
| 1 | Validation still failing after retries; draft written with errors listed |
| 2 | Bad input: missing file, wrong columns, non-numeric values, bad flags |
| 3 | API or authentication failure, or the `anthropic` package is missing |

## Offline evals

```
python3 -m ai_report_writer eval
```

Runs the validator over 24 synthetic cases in [evals/cases](evals/cases): good drafts and deliberately bad ones covering all 9 failure types. It prints precision and recall per type. No model, no network, same result every time. The cases were written by the same author as the validator, so a perfect score shows the checks do what the author intended, not that they catch everything real models do.

## Limitations

- Real mode untested against the live API (see above).
- Direction check is a heuristic: it matches direction words to the numbers in the same clause. It misses negations ("did not rise") and sentences that mix several facts.
- Digits are blocked everywhere, including words like "Q4" and "H1" and numbered lists. Dates are allowed only as `3 Dec 2026`.
- Totals come from the Pages export. Search Console exports are capped at 1,000 rows per file; when a file reaches the cap the report must say the long tail may be missing. Anonymised queries never appear in the Queries export.
- Average position is weighted by impressions; click-through rate is recomputed from total clicks and impressions.
- Only Search Console exports are read. No GA4 data.
- The tool cannot tell whether a cause is true. It only blocks the model from stating causes the validator can recognise as banned phrasing; the notes file is passed to the model as data and a person must check causes.
- Emails and phone numbers in query text are masked before they reach the model. Other personal data (names) is not detected.
- Query text is passed to the model as data inside tags. A hostile query could still try to steer the model; the validator limits the damage but does not prove safety.

## Tests

189 offline unittest tests, passing on python3 3.14.2 and /usr/bin/python3 3.9.6, about 0.2 seconds each run:

```
python3 -m unittest discover -s tests -t .
```

## Layout

`ai_report_writer/` code (`facts.py`, `validator.py`, `prompt.py`, `pipeline.py`, `models.py`, `render.py`, `evals.py`, `cli.py`); `tests/`; `evals/cases/`; `samples/`; [docs/product-notes.md](docs/product-notes.md).

MIT licence. Copyright (c) 2026 Kunal Yadav.
