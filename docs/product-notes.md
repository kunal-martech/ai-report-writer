# Product notes

The plan this tool implements is [ai-feature-case-study](https://github.com/kunal-martech/ai-feature-case-study) (PRD, evals, guardrails, metrics, unit economics). This file records what was built, where the build departs from the plan, and what is still unproven. Nothing here is a measured result about real users or real model output.

## Built from the plan

| Plan element | In this repo |
|---|---|
| Facts table with IDs, model writes `{{F#}}` | `facts.py`, `prompt.py` |
| Deterministic validator, failure types | `validator.py`: `raw_digit`, `unknown_id`, `direction`, `missing_section`, `length`, `banned_word`, `guarantee`, `missing_caveat`, `pii_leak` |
| Retry with errors passed back as data | `pipeline.py`, 2 retries, so at most 3 calls |
| Human approval, nothing auto-sent | DRAFT banner; the tool only writes files |
| Sentence-to-fact links for fast review | HTML values carry their fact ID on hover, plus a facts table |
| Sonnet 5.5 default, cost visible | `claude-sonnet-5-5`, call count and cost ceiling before the call |
| Golden set with deliberately bad drafts | `evals/cases/`, validator-only, offline |

## Departures from the plan (scope set for this build)

- No GA4 input, no analyst-note cause checking (`unsupported_cause`), no `missing_must_mention` check, no Haiku tone screen, no Opus judge, no Batch API. These need real model output to be worth building.
- Plan sections were "summary, what changed, likely drivers, next steps". This build uses Summary, What went well, What to watch, Next steps, so a draft does not need a "drivers" section the data cannot support.
- Plan allows digits inside verbatim quoted user text. This build is stricter: query and page text also goes through placeholders, so the rule is "no digit outside a placeholder or a `D Mon YYYY` date".
- Only one caveat is enforced: the 1,000-row export cap. The other plan triggers (small volume, partial month, anonymised queries, no notes) are not implemented.

## Design decisions

- **Direction is attached to the fact, not the word.** Each change fact stores the sign of the change; the display value is the size only (for example "13.0%"). For average position, "up" means better (a lower number), so the validator checks "improved" and "slipped", not "rose" and "fell".
- **Position and click-through rate are recomputed from totals.** Averaging per-row rates would be wrong; position is weighted by impressions.
- **Fail loud.** A draft that still fails after retries is written with the errors on top, never hidden.
- **Strict HTML.** Content-Security-Policy with `default-src 'none'`, the inline style allowed by hash only, no script, all text escaped.

## Unproven

- How often a real model needs a retry, or fails all three attempts. The mock model's mistakes are scripted.
- Whether account managers find the draft faster to review than writing from scratch. No user has used it.
- Real per-report cost. The ceiling is an upper bound from list prices, not a measurement.
- Validator recall on real model output. The 24 eval cases were written alongside the validator.

## Next steps if this goes further

1. Run real mode on a few synthetic data sets with a real key; record retries, failures and actual cost.
2. Add the plan's remaining caveat triggers and the `unsupported_cause` check.
3. Collect real failure examples and add them as eval cases.
