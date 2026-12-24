"""Generate, validate, retry with the validator errors fed back."""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import List, Optional

from .facts import FactSet
from .prompt import SYSTEM, build_feedback, build_user
from .validator import validate


# Only these count as a finished answer. refusal, pause_turn, max_tokens,
# model_context_window_exceeded, an empty or unknown reason are attempt errors.
SUCCESS_STOP_REASONS = ("end_turn", "stop_sequence")
STOP_HINTS = {"max_tokens": "output was cut off", "refusal": "the model declined to answer",
              "pause_turn": "the turn was paused, not finished",
              "model_context_window_exceeded": "the prompt and output did not fit the context window",
              "": "no stop reason was returned"}


@dataclass
class Attempt:
    number: int
    text: str
    stop_reason: str
    errors: List[str]


@dataclass
class PipelineResult:
    facts: FactSet
    draft: str
    ok: bool
    attempts: List[Attempt] = field(default_factory=list)

    @property
    def errors(self) -> List[str]:
        return self.attempts[-1].errors if self.attempts else []


def run_pipeline(model, facts: FactSet, notes: Optional[str] = None, max_retries: int = 2) -> PipelineResult:
    base_user = build_user(facts, notes)
    user = base_user
    attempts: List[Attempt] = []
    for n in range(1, max_retries + 2):
        out = model.generate(SYSTEM, user)
        if out.stop_reason not in SUCCESS_STOP_REASONS:
            errors = ["attempt_error: model stopped with stop_reason=%r, not a normal end of turn "
                      "(%s)" % (out.stop_reason, STOP_HINTS.get(out.stop_reason, "output not trusted"))]
        elif not out.text.strip():
            errors = ["attempt_error: empty output"]
        else:
            errors = [str(e) for e in validate(out.text, facts)]
        attempts.append(Attempt(n, out.text, out.stop_reason, errors))
        if not errors:
            return PipelineResult(facts, out.text, True, attempts)
        user = base_user + build_feedback(out.text, errors)
    drafts = [a.text for a in attempts if a.text.strip()]
    return PipelineResult(facts, drafts[-1] if drafts else "", False, attempts)
