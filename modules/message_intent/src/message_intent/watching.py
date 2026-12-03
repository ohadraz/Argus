"""The process that understands what people wrote in incidents' threads.

It does two things, each in a loop of its own: ask the incident record for the
messages nobody has understood yet, understand each, oldest first, and ask
again; and ask it for the questions understood and not yet answered, and answer
each. Apart, because the walk waits on a message only until it is understood,
and an answer is a whole model call that understanding the next message - and so
the walk - has no reason to wait behind. Nothing calls it and it calls nothing
in the walk - the two share a table and no code, as the relay and the walk do.

It finds its work on the record rather than by following the event log: a
message is the Intent Reader's to understand until the record says what it meant, and
an account that could decide what is done would be a participant
(`core.events`).

A process of its own rather than a part of the worker or the web: the worker
walks incidents for minutes at a time and a message is not a walk, and the web
answers the chat platform within three seconds, which a model does not.

The process - its pool, the model provider, the chat platform - is built by its
root, `apps.intent_reader`, and handed to `watch` as ports.
"""

from __future__ import annotations

import logging
import queue
import threading
import time
from collections.abc import Callable, Sequence
from functools import partial
from typing import Final, NoReturn

from core.events import IncidentEvent
from core.llm import LLMClient
from core.models import (
    IncidentStatus,
    ThreadMessage,
)
from core.replay import Replay
from incident_record import (
    IncidentReads,
    calls_into,
    events_into,
    incident_conversation_over,
    incident_reads_over,
)
from narration import build_narration
from postgres import Connections

from message_intent.answering import answer
from message_intent.classifying import classify
from message_intent.understanding import MeaningOf, answer_awaiting, understand

logger = logging.getLogger(__name__)

# How many messages one look asks for: a few looks to catch up after a
# restart, never an hour of messages in memory at once.
_A_BATCH: Final = 100

# Up to so many messages nobody has understood, oldest first.
type NotUnderstood = Callable[[int], list[ThreadMessage]]
# Understanding one message a person wrote: classifying it, and offering what
# it calls for.
type Understand = Callable[[ThreadMessage], None]
# Up to so many questions understood and not yet answered, oldest first.
type AwaitingAnAnswer = Callable[[int], list[ThreadMessage]]
# Answering one question, and keeping that it was answered.
type Answer = Callable[[ThreadMessage], None]
# One look, saying how many messages it did what it was for.
type Look = Callable[[], int]
# A client for one incident's calls, recording into that incident's replay log.
type ModelFor = Callable[[Replay], LLMClient]


def watch_once(not_understood: NotUnderstood,
               understand_one: Understand,
               batch: int = _A_BATCH) -> int:
    """One look: understands every message nobody has understood yet, oldest
    first, and says how many it understood.

    Which is what the process waits on. A message that could not be understood
    stops the look where it is: the next look finds it again, because a
    person's words skipped are words Argus never took in, and the messages
    behind it wait rather than being understood out of order. It is not
    counted, so a look that only failed waits before trying again rather than
    spinning on it.
    """
    understood = 0

    for written in not_understood(batch):
        try:
            understand_one(written)
        except Exception:
            # Anything at all, deliberately: the model unreachable and the
            # database gone are both reasons to try again, and the next
            # look does. A failure that keeps happening keeps being said.
            logger.warning("message not understood", exc_info=True,
                           extra={"incident_id": written.incident_id,
                                  "chat_message": written.message.value})

            break

        understood += 1

    return understood


def answer_once(awaiting: AwaitingAnAnswer,
                answer_one: Answer,
                batch: int = _A_BATCH) -> int:
    """One look: answers every question understood and not yet answered,
    oldest first, and says how many it answered.

    A question that could not be answered is said and passed over, unlike a
    message that could not be understood: it stays awaiting its answer, and the
    next look tries it again, but no answer depends on another's, so the
    questions behind it are answered rather than kept waiting on it. It is not
    counted, so a look that only failed waits before trying again rather than
    spinning on it.
    """
    answered = 0

    for question in awaiting(batch):
        try:
            answer_one(question)
        except Exception:
            # Anything at all, for `watch_once`'s reason.
            logger.warning("question not answered yet", exc_info=True,
                           extra={"incident_id": question.incident_id,
                                  "chat_message": question.message.value})

            continue

        answered += 1

    return answered


def look_forever(look: Look, pause: float) -> NoReturn:
    """Looks for as long as the process lives: again at once after a look that
    did anything, and after `pause` seconds after one that did nothing."""
    while True:
        if not look():
            time.sleep(pause)


def side_by_side(*running: Callable[[], NoReturn]) -> NoReturn:
    """Runs each of `running` on a thread of its own, and raises what the first
    to stop raised.

    None of them returns, so one that stops has failed, and the process goes
    down with it rather than living on doing half its work - a process that
    understands and no longer answers says nothing about the questions it
    leaves unanswered. The threads are daemons, so the ones still running do
    not hold the process up as it exits.
    """
    stopped: queue.Queue[BaseException] = queue.Queue()

    def until_it_stops(run: Callable[[], NoReturn]) -> None:
        try:
            run()
        except BaseException as failure:
            stopped.put(failure)

    for run in running:
        threading.Thread(target=until_it_stops, args=(run,), daemon=True).start()

    raise stopped.get()


def _not_understood(connections: Connections) -> NotUnderstood:
    """What a look asks, wired to the record."""
    return incident_conversation_over(connections).not_understood


def _awaiting_an_answer(connections: Connections) -> AwaitingAnAnswer:
    """What an answering look asks, wired to the record."""
    return incident_conversation_over(connections).awaiting_an_answer


def _understanding(connections: Connections,
                   model_for: ModelFor,
                   person_named: Callable[[str], str | None]) -> Understand:
    """What understanding one message is, wired to the database, the model and
    the chat platform this process holds."""
    recorder = calls_into(connections)
    publisher = events_into(connections)
    record = incident_conversation_over(connections)
    reads = incident_reads_over(connections)

    # Where a message was written is the platform its reference is filed under -
    # the name the chat platform's adapter gave it, which is the name a person
    # knows it by - so the model is told the platform the person used, as a
    # postmortem is told where a report came from, and nothing here names one.
    def meaning_of(incident_id: str, platform: str) -> MeaningOf:
        # A client per message, recording into that incident's replay log, as
        # the postmortem's is built per incident.
        return partial(classify,
                       llm=model_for(Replay(incident_id, recorder)),
                       platform=platform)

    def understand_one(written: ThreadMessage) -> None:
        understand(written,
                   meaning_of=meaning_of(written.incident_id, written.message.source),
                   status_of=_status_of(reads),
                   person_named=person_named,
                   record=record,
                   publisher=publisher)

    return understand_one


def _answering(connections: Connections, model_for: ModelFor) -> Answer:
    """What answering one question is, wired to the database and the model this
    process holds."""
    recorder = calls_into(connections)
    record = incident_conversation_over(connections)
    reads = incident_reads_over(connections)

    def answer_of(question: ThreadMessage, account: Sequence[IncidentEvent]) -> str | None:
        # The account it is handed said as the timeline, and the question told
        # on the platform it was asked on, as `meaning_of` is.
        return answer(question.text, build_narration(account),
                      model_for(Replay(question.incident_id, recorder)),
                      platform=question.message.source)

    def answer_one(question: ThreadMessage) -> None:
        answer_awaiting(question, account_of=reads.account, answer_of=answer_of,
                        status_of=_status_of(reads), record=record)

    return answer_one


def _status_of(reads: IncidentReads) -> Callable[[str], IncidentStatus | None]:
    """Where an incident stands now, or `None` where it cannot be found."""
    def status_of(incident_id: str) -> IncidentStatus | None:
        incident = reads.incident(incident_id)

        return incident.status if incident is not None else None

    return status_of


def watch(connections: Connections,
          model_for: ModelFor,
          person_named: Callable[[str], str | None],
          *,
          pause: float) -> NoReturn:
    """Understands what people write in incidents' threads, and answers what
    they ask, for as long as the process lives, over the connections, the model
    and the chat platform its root holds.

    `model_for` is a client per incident over the process's provider, under
    the Intent Reader's own model and effort; `person_named` is the chat
    platform's answer to what a person is called.
    """
    understanding = partial(watch_once, _not_understood(connections),
                            _understanding(connections, model_for, person_named))
    answering = partial(answer_once, _awaiting_an_answer(connections),
                        _answering(connections, model_for))

    side_by_side(partial(look_forever, understanding, pause),
                 partial(look_forever, answering, pause))
