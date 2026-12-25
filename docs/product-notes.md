# Product notes

The plan this tool implements is [ai-feature-case-study](https://github.com/kunal-martech/ai-feature-case-study) (PRD, evals, guardrails, metrics, unit economics). This file records what was built, where the build departs from the plan, and what is still unproven. Nothing here is a measured result about real users or real model output.

## Built from the plan

| Plan element | In this repo |
|---|---|
| Facts table with IDs, model writes `{{F#}}` | `facts.py`, `prompt.py` |
| Deterministic validator, failure types | `validator.py`, 14 types: `raw_digit`, `unknown_id`, `direction`, `direction_unclear`, `missing_section`, `bad_structure`, `length`, `banned_word`, `guarantee`, `unsupported_cause`, `link_or_html`, `malformed_placeholder`, `missing_caveat`, `pii_leak` |
| Retry with errors passed back as data | `pipeline.py`, 2 retries, so at most 3 calls (the plan says 1 retry; see departures). Only `end_turn` and `stop_sequence` count as a finished answer |
| Human approval, nothing auto-sent | DRAFT banner; the tool only writes files |
| Sentence-to-fact links for fast review | HTML values carry their fact ID on hover, plus a facts table |
| Sonnet 5.5 default, cost visible | `claude-sonnet-5-5`, call count and cost ceiling before the call |
| Golden set with deliberately bad drafts | `evals/cases/`, 62 cases (50 bad, 12 clean), validator-only, offline |

## Departures from the plan (scope set for this build)

- **Retries: 2, not 1.** The plan retries once then falls back. This build allows 2 retries (3 calls) before the fallback, to give the model one more chance; the ceiling shown to the user is for 3 calls. `--max-retries` changes it.
- **Eval set: 62 cases, about the 60 the plan asked for.** Per-type n is 2 to 15 (raw_digit 15, direction 5, guarantee 4, most others 3, missing_caveat 2). Perfect precision and recall on this set is a regression check on the validator, not a measure of quality. No case comes from real model output.
- **Only small live runs.** Real mode has not been called with an API key directly. It was run 11 times on 25 Dec 2026 through the Claude Code CLI (all passed on attempt 1; see the README). The mock model's mistakes are scripted. Stop-reason handling, the `max_retries=0` client and the cost ceiling are tested with fake clients only.
- **Hard-failure fallback is built, but narrower than the plan.** After failed retries the body is a fixed template filled from facts (no model text), with the rejected draft in a collapsed appendix. There is no separate soft-failure path (flagged draft with highlighted spans); every validation failure takes the same path. Exit code stays 1.
- **Not built:** the plan's LLM-judge and Haiku tone screen, Batch API, the GA4 input, `missing_must_mention`, an analyst-note cause source (so any causal phrase is rejected, `unsupported_cause`), the other four caveat triggers, a name-entity check for personal data, and an adversarial prompt-injection golden set run against a real model.
- **Prompt pre-filter is partial.** Control and zero-width characters, newlines, `<` `>`, length over 200 and instruction-like phrases are handled. URLs inside titles are not flagged, and flagged text is masked as `[flagged text]` rather than hashed.
- **Numbers in agency notes cannot be quoted** (stricter than the plan, which allows verbatim quoted notes).
- **Locale limits.** Only English Search Console headers are recognised (first column must contain "quer" or "page"). European decimals are handled only where unambiguous.
- **API retries are off** (`max_retries=0`) so the call count is exact; a transient API error ends the run with exit 3.
- No GA4 input, no analyst-note cause checking (`unsupported_cause`), no `missing_must_mention` check, no Haiku tone screen, no Opus judge, no Batch API. These need real model output to be worth building.
- Plan sections were "summary, what changed, likely drivers, next steps". This build uses Summary, What went well, What to watch, Next steps, so a draft does not need a "drivers" section the data cannot support.
- Plan allows digits inside verbatim quoted user text. This build is stricter: query and page text also goes through placeholders, so the rule is "no digit outside a placeholder or a `D Mon YYYY` date".
- Only one caveat is enforced: the 1,000-row export cap. The other plan triggers (small volume, partial month, anonymised queries, no notes) are not implemented.

## Design decisions

- **Direction is attached to the fact, not the word.** Each change fact stores the sign of the change; the display value is the size only (for example "13.0%"). For average position, "up" means better (a lower number), so the validator checks "improved" and "slipped", not "rose" and "fell".
- **Position and click-through rate are recomputed from totals.** Averaging per-row rates would be wrong; position is weighted by impressions.
- **Fail loud.** A draft that still fails after retries is never shown as the report: the body is the facts-only baseline, the errors are on top, and the rejected draft is in a collapsed appendix.
- **Strict HTML.** Content-Security-Policy with `default-src 'none'`, the inline style allowed by hash only, no script, all text escaped.

## Unproven

- How often a real model needs a retry, or fails all three attempts. The mock model's mistakes are scripted.
- Whether account managers find the draft faster to review than writing from scratch. No user has used it.
- Real per-report cost. The ceiling is an upper bound from list prices, not a measurement.
- Validator recall on real model output. The 62 eval cases were written alongside the validator by the same author, with small n per type.
- Whether the phone mask has false negatives on real queries (formats beyond India, US and UK shapes), and whether the injection patterns are enough.

## Next steps if this goes further

1. Run real mode on a few synthetic data sets with a real key; record retries, failures and actual cost.
2. Add the plan's remaining caveat triggers and an analyst-note cause source.
3. Collect real failure examples and add them as eval cases.
