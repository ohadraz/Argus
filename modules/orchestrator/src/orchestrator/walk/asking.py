"""What a step of the walk asks of the world, where no answer is a fact and not a failure.

Each of these is asked over the tier boundary, and a source that does not answer is no
reason to fail the graph: the step goes on without it, and the account says it went
unanswered, so that nobody reads the gap as something nobody thought to ask.
"""

from __future__ import annotations

import logging
from collections.abc import Callable
from typing import Final

from core import said_in_its_words
from evidence_contract import ServiceScaling
from incident_events import Publisher, RetrievalUnanswered, publish

from orchestrator.walk.ports import ReadWhatScales
from orchestrator.walk.state import IncidentState

logger = logging.getLogger(__name__)

WHAT_SCALES_THE_SERVICE: Final = "what scales the service"


def asked[T](read: Callable[[], T],
             *,
             state: IncidentState,
             publisher: Publisher,
             unread: str,
             what_was_asked: str) -> T | None:
    """What `read` answers, or `None` where it could not be read, whatever it failed with:
    said in the log as `unread`, and in the incident's account as `what_was_asked` having
    gone unanswered.
    """
    try:
        return read()
    except Exception as unanswered:
        logger.warning(unread, exc_info=True, extra={"service": state.alert.service})
        # No minute, because there is none to name: this is what the step asked
        # about rather than a minute being judged, and a field filled in to look
        # complete would put a moment on the page that nothing measured.
        publish(
            RetrievalUnanswered(
                incident_id=state.incident_id,
                what_was_asked=what_was_asked,
                because=said_in_its_words(unanswered)
            ),
            publisher
        )

        return None


def what_scales_it(service: str,
                   what_scales: ReadWhatScales,
                   state: IncidentState,
                   publisher: Publisher) -> ServiceScaling | None:
    """How many replicas `service` runs and the most its autoscaler may ask for, or `None`
    where the platform would not say, which is said."""
    return asked(lambda: what_scales(service), state=state, publisher=publisher,
                 unread="what scales the service could not be read",
                 what_was_asked=WHAT_SCALES_THE_SERVICE)
