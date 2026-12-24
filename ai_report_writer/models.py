"""Model backends: a deterministic mock and the real Anthropic SDK (imported lazily)."""
from __future__ import annotations

import os
import re
from dataclasses import dataclass
from typing import List, Optional

from .facts import FactSet

DEFAULT_MODEL = "claude-sonnet-5-5"
MAX_TOKENS = 3000
# Sonnet 5.5 list prices in USD per million tokens (assumption from the plan; re-check before budgeting).
PRICE_IN, PRICE_OUT = 2.00, 10.00


class ApiError(Exception):
    """API or auth failure (CLI exit code 3). The message is already redacted."""


@dataclass
class ModelOutput:
    text: str
    stop_reason: str = "end_turn"


_KEY_RES = [
    re.compile(r"sk-ant-[A-Za-z0-9_\-]+"),
    re.compile(r"\bsk-[A-Za-z0-9_\-]{12,}"),
    re.compile(r"(?i)(x-api-key|authorization)([\'\"]?\s*[:=]\s*[\'\"]?)(bearer\s+)?[^\s,'\"}]+"),
]


def redact(text: str) -> str:
    for var in ("ANTHROPIC_API_KEY", "ANTHROPIC_AUTH_TOKEN"):
        val = os.environ.get(var)
        if val and len(val) >= 8:
            text = text.replace(val, "[redacted]")
    text = _KEY_RES[0].sub("[redacted]", text)
    text = _KEY_RES[1].sub("[redacted]", text)
    return _KEY_RES[2].sub(lambda m: m.group(1) + m.group(2) + "[redacted]", text)


def estimate_cost(system: str, user: str, calls: int, max_tokens: int = MAX_TOKENS) -> float:
    """Ceiling in USD: every call uses max_tokens of output; retries re-send the prompt plus a full draft."""
    in_tokens = (len(system) + len(user)) / 3.0  # conservative: 3 characters per token
    total_in = calls * in_tokens + max(0, calls - 1) * (max_tokens + 600)
    return (total_in * PRICE_IN + calls * max_tokens * PRICE_OUT) / 1_000_000


def check_real_mode_ready() -> None:
    """Fail early (before the cost prompt) if real mode cannot work: SDK missing or no credentials."""
    try:
        import anthropic  # noqa: F401  (lazy: only real mode needs the SDK)
    except ImportError:
        raise ApiError("the 'anthropic' package is not installed (pip install anthropic)")
    if not (os.environ.get("ANTHROPIC_API_KEY") or os.environ.get("ANTHROPIC_AUTH_TOKEN")):
        raise ApiError("no API credentials: set ANTHROPIC_API_KEY (or ANTHROPIC_AUTH_TOKEN), "
                       "or use --mock to run without an API")


class AnthropicModel:
    label = "anthropic"

    def __init__(self, model: str = DEFAULT_MODEL, client=None):
        self.model = model
        if client is None:
            try:
                import anthropic  # lazy: only real mode needs the SDK
            except ImportError:
                raise ApiError("the 'anthropic' package is not installed (pip install anthropic)")
            try:
                # max_retries=0: the SDK default (2) would silently multiply API calls, so the cost
                # ceiling (calls x max_tokens) would no longer be exact. Our own retry loop is the only retry.
                client = anthropic.Anthropic(max_retries=0)
            except Exception as exc:
                raise ApiError("cannot create API client: %s" % redact(str(exc)))
        self.client = client
        self.calls = 0

    def generate(self, system: str, user: str) -> ModelOutput:
        self.calls += 1
        try:
            resp = self.client.messages.create(
                model=self.model, max_tokens=MAX_TOKENS, system=system,
                messages=[{"role": "user", "content": user}])
        except Exception as exc:
            raise ApiError("API call failed (%s): %s" % (type(exc).__name__, redact(str(exc))))
        blocks = getattr(resp, "content", None) or []
        text = "".join(getattr(b, "text", "") or "" for b in blocks if getattr(b, "type", "text") == "text")
        return ModelOutput(text, getattr(resp, "stop_reason", None) or "")


class MockModel:
    """Deterministic fake model. Writes from the facts table; makes scripted mistakes in some modes.

    modes: clean (never wrong), flaky (wrong on attempt 1, fixed on attempt 2), stubborn (always wrong).
    """
    label = "MOCK"

    def __init__(self, facts: FactSet, mode: str = "flaky"):
        if mode not in ("clean", "flaky", "stubborn"):
            raise ValueError("unknown mock mode %r" % mode)
        self.facts, self.mode, self.calls = facts, mode, 0

    def generate(self, system: str, user: str) -> ModelOutput:
        self.calls += 1
        broken = self.mode == "stubborn" or (self.mode == "flaky" and self.calls == 1)
        return ModelOutput(self._draft(broken), "end_turn")

    def _verb(self, key: str, up: str, down: str, flat: str) -> str:
        f = self.facts.by_key.get(key)
        return up if f and f.sign > 0 else down if f and f.sign < 0 else flat

    def _draft(self, broken: bool) -> str:
        p = self.facts.ph
        L: List[str] = []
        clicks_verb = self._verb("total.clicks.change", "rose", "fell", "was flat")
        if broken and clicks_verb == "fell":
            clicks_verb = "rose"  # scripted direction mistake
        elif broken and clicks_verb == "rose":
            clicks_verb = "fell"
        s = "For %s, organic search clicks %s" % (p("client.name"), clicks_verb)
        if p("total.clicks.change"):
            s += " by %s" % p("total.clicks.change")
        s += " during %s compared with %s, ending at %s clicks" % (
            p("period.current"), p("period.previous"), p("total.clicks.current"))
        if p("total.impressions.change"):
            s += ". Impressions %s %s" % (self._verb("total.impressions.change", "rose", "fell", "held steady at"),
                                          p("total.impressions.change"))
        if p("total.position.change"):
            s += ", and the average position %s by %s" % (
                self._verb("total.position.change", "improved", "slipped", "held"), p("total.position.change"))
        s += "."
        L += ["## Summary", s]
        if broken:
            L.append("Overall clicks grew by about 12% on a strong Q4 start.")  # scripted raw digits
            if self.mode == "stubborn":
                L.append("Detail is in {{F999}}.")  # scripted unknown id
        L.append("This is a draft for human review, and the data does not show why these movements happened.")

        L += ["", "## What went well"]
        for i in (1, 2, 3):
            if p("gainer.%d.name" % i):
                L.append('- The query "%s" gained %s clicks.' % (p("gainer.%d.name" % i), p("gainer.%d.delta" % i)))
        if p("new.count"):
            L.append("- %s queries appeared this period that were not in the previous export." % p("new.count"))
        if p("page.gainer.name"):
            L.append("- The page %s gained %s clicks." % (p("page.gainer.name"), p("page.gainer.delta")))
        L.append("- Possible factors to check are content updates and seasonality; worth confirming with the account team.")

        L += ["", "## What to watch"]
        for i in (1, 2, 3):
            if p("loser.%d.name" % i):
                L.append('- The query "%s" lost %s clicks.' % (p("loser.%d.name" % i), p("loser.%d.delta" % i)))
        if p("lost.count"):
            L.append("- %s queries from the previous export no longer appear." % p("lost.count"))
        if p("page.loser.name"):
            L.append("- The page %s lost %s clicks." % (p("page.loser.name"), p("page.loser.delta")))
        if "row_cap" in self.facts.caveats:
            L.append("- Note that this export may not include every query, so the long tail may be missing, and the "
                     "counts of new and lost queries may be partly artefacts of the export row cap.")
        L.append("- Based on the data supplied, the cause of these changes is not known; treat them as questions to check.")

        L += ["", "## Next steps"]
        for i in (1, 2, 3):
            if p("near.%d.name" % i):
                L.append('- Check which page ranks for "%s", which sits at position %s with %s impressions.' % (
                    p("near.%d.name" % i), p("near.%d.position" % i), p("near.%d.impressions" % i)))
        L.append("- Confirm what the agency changed during the period and add it to the notes so the next report can explain movements.")
        L.append("- Review this draft with the account manager before anything is sent to the client.")
        return "\n".join(L) + "\n"
