"""How often an answer is refused, by the check that refused it.

A check that refuses an answer has the model asked again, and the second answer is
usually right - so one that refuses too often reads, incident by incident, as a
check doing its work. Only a count over many incidents tells the two apart.
"""

from __future__ import annotations

from collections.abc import Iterable
from typing import Final, Protocol

from core.telemetry import (
    ARGUS_AGENT,
    ARGUS_ANSWER,
    ARGUS_ANSWER_REJECTIONS,
    ARGUS_CHECK,
    UNIT_REJECTIONS,
)
from opentelemetry import baggage, metrics
from opentelemetry.metrics import Meter

# The instrumentation scope the counter is reported under.
_SCOPE: Final = __name__


class CountsRejections(Protocol):
    """How an agent says that an answer of its model's was refused."""

    def __call__(self, answer: str, checks: Iterable[str], /) -> None: ...


def count_rejections(answer: str, checks: Iterable[str], /, *, meter: Meter | None = None) -> None:
    """Counts one answer refused: a point for each of `checks`, the names of those
    that refused it, so an answer two of them refused is two points.

    `answer` is which of Argus's answers it was. The agent is read off the baggage
    its step set, as a model call's is, and does not say it alone: one step's agent
    writes the postmortem and the overview both. A name is a check's own and never
    what it found, since each new one is a series on the metrics' backend.

    `meter` defaults to the process's own.
    """
    measured_by = meter if meter is not None else metrics.get_meter(_SCOPE)
    rejections = measured_by.create_counter(
        ARGUS_ANSWER_REJECTIONS, unit=UNIT_REJECTIONS,
        description="Answers of a model's refused, by the check that refused them."
    )
    agent = baggage.get_baggage(ARGUS_AGENT)
    whose = {} if agent is None else {ARGUS_AGENT: str(agent)}

    for check in checks:
        rejections.add(1, {**whose, ARGUS_ANSWER: answer, ARGUS_CHECK: check})
