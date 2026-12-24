"""The process that understands what people wrote in incidents' threads.

It does two things, each in a loop of its own: ask the incident record for the
messages nobody has understood yet, understand each, oldest first, and ask
again; and ask it for the questions understood and not yet answered, and answer
each. Apart, because the walk waits on a message only until it is understood,
and an answer is a whole model call that understanding the next message - and so
the walk - has no reason to wait behind. A message it fails at is tried again a
while later, and given up on after long enough (`message_intent.retrying`), so
one message never stops it at every other. Nothing calls it and it calls nothing
in the walk - the two share a table and no code, as the relay and the walk do.

It finds its work on the record rather than by following the event log: a
message is the Intent Reader's to understand until the record says what it meant, and
an account that could decide what is done would be a participant
(`incident_events`).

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
from datetime import datetime
from functools import partial
from typing import Final, NoReturn, Protocol

from agent_runtime import LLMClient
from conversation_contract import FailedSoFar, ThreadMessage
from core import utc_now
from core.models import IncidentStatus, Reference
from core.replay import Replay
from incident_events import IncidentEvent
from incident_record import (
    IncidentReads,
    calls_into,
    incident_conversation_over,
    incident_reads_over,
)
from narration import build_narration
from postgres import Connections, StoreUnavailable

from message_intent.answering import answer
from message_intent.classifying import classify
from message_intent.retrying import (
    counted_in_answering,
    counted_in_understanding,
    counted_out,
    given_up,
    tried_again_at,
)
from message_intent.understanding import (
    MeaningOf,
    answer_awaiting,
    give_up_answering,
    give_up_understanding,
    understand,
)

logger = logging.getLogger(__name__)

# How many messages one look asks for: a few looks to catch up after a
# restart, never an hour of messages in memory at once.
_A_BATCH: Final = 100

# Up to so many messages to understand at a moment: each incident's oldest
# nobody has understood, where it is due, oldest first.
type NotUnderstood = Callable[[datetime, int], list[ThreadMessage]]
# Understanding one message a person wrote: classifying it, and offering what
# it calls for.
type Understand = Callable[[ThreadMessage], None]
# Up to so many questions to answer at a moment: understood, not yet answered
# and due, oldest first.
type AwaitingAnAnswer = Callable[[datetime, int], list[ThreadMessage]]
# Answering one question, and keeping that it was answered.
type Answer = Callable[[ThreadMessage], None]
# Keeping that a message is not due before a moment, as a try at it begins,
# and saying how many failures are counted against it - or `None` where it is
# no longer owed the try.
type PutOff = Callable[[Reference, datetime], int | None]
# Stopping trying at one message, and keeping what that leaves it as.
type GiveUp = Callable[[ThreadMessage], None]
# Whether a failure counts against what it was met in.
type Counts = Callable[[BaseException], bool]
# One look, saying how many messages it did what it was for.
type Look = Callable[[], int]
# A client for one incident's calls, recording into that incident's replay log.
type ModelFor = Callable[[Replay], LLMClient]


class KeepFailure(Protocol):
    """Keeps that a message failed and when to try it again, and says how it
    has failed so far, this failure counted - or `None` where it is no longer
    owed what failed."""

    def __call__(self,
                 message: Reference,
                 /,
                 *,
                 counted: bool,
                 now: datetime,
                 retry_at: datetime) -> FailedSoFar | None: ...


def watch_once(not_understood: NotUnderstood,
               put_off: PutOff,
               understand_one: Understand,
               not_understood_yet: KeepFailure,
               give_up: GiveUp,
               *,
               now: Callable[[], datetime] = utc_now,
               batch: int = _A_BATCH) -> int:
    """One look: understands each message due to be, oldest first, and says
    how many it is done with - understood, or given up on.

    Which is what the process waits on. Each is put off before it is
    understood, so that where nothing can be written no model is asked: a write
    refused is raised, and costs nothing. A message that could not be
    understood is kept as failed, to be tried again a while later
    (`message_intent.retrying`), and the look goes on: the record holds back
    the messages written after it in its own incident, so none is understood
    out of order, and nobody else's. It is not counted, so a look that only
    failed waits before trying again rather than spinning on it. One failed
    for long enough is given up on, and counted - it is done with.
    """
    return sum(_tried(written, put_off, understand_one, not_understood_yet, give_up, now,
                      counts=counted_in_understanding, failing="message not understood")
               for written in not_understood(now(), batch))


def answer_once(awaiting: AwaitingAnAnswer,
                put_off: PutOff,
                answer_one: Answer,
                not_answered_yet: KeepFailure,
                give_up: GiveUp,
                *,
                now: Callable[[], datetime] = utc_now,
                batch: int = _A_BATCH) -> int:
    """One look: answers each question due to be, oldest first, and says how
    many it is done with - answered, or given up on. Each is put off before it
    is answered, as a message is before it is understood.

    A question that could not be answered is kept as failed and tried again a
    while later, as a message that could not be understood is; no answer
    depends on another's, so it holds back nothing.
    """
    return sum(_tried(question, put_off, answer_one, not_answered_yet, give_up, now,
                      counts=counted_in_answering, failing="question not answered yet")
               for question in awaiting(now(), batch))


def _tried(owed: ThreadMessage,
           put_off: PutOff,
           do: Callable[[ThreadMessage], None],
           keep_failure: KeepFailure,
           give_up: GiveUp,
           now: Callable[[], datetime],
           *,
           counts: Counts,
           failing: str) -> bool:
    """Does what `owed` is owed, and says whether it is done with: done, or
    failed for long enough to be given up on. `counts` says which failures
    count towards that, and `failing` is what a failure is said as.

    Put off first, and raised where that is refused, so doing it is never paid
    for where what became of it could not be kept. One already counted out is
    given up on without being done again: giving up on it was refused after its
    last failure, and may be refused now."""
    said = {"incident_id": owed.incident_id, "chat_message": owed.message.value}
    counted = put_off(owed.message, tried_again_at(now()))

    if counted is None:
        return False

    if counted_out(counted):
        give_up(owed)
        logger.warning("given up", extra={**said, "failures": counted})

        return True

    try:
        do(owed)
    except Exception as failure:
        # Anything at all, deliberately: whatever failed, the message is tried
        # again later, or given up on, and never left to stop the reader. A
        # failure that keeps happening keeps being said.
        logger.warning(failing, exc_info=True, extra=said)

        return _kept_failing(owed, keep_failure, give_up, now(), said,
                             counted=counts(failure))

    return True


def _kept_failing(owed: ThreadMessage,
                  keep_failure: KeepFailure,
                  give_up: GiveUp,
                  at: datetime,
                  said: dict[str, str],
                  *,
                  counted: bool) -> bool:
    """Keeps that `owed` failed, `counted` against it or not, and gives up on
    it where it has failed for long enough; says whether it was given up on.

    A failure that cannot be kept is raised, and ends the look: nothing here
    can mend it, and what it was met in is already put off."""
    so_far = keep_failure(owed.message,
                          counted=counted,
                          now=at,
                          retry_at=tried_again_at(at))

    if so_far is None or not given_up(so_far, at):
        return False

    give_up(owed)
    logger.warning("given up", extra={**said, "failures": so_far.counted,
                                      "failing_since": so_far.since.isoformat()})

    return True


def look_forever(look: Look,
                 pause: float,
                 *,
                 sleep: Callable[[float], None] = time.sleep) -> NoReturn:
    """Looks for as long as the process lives: again at once after a look that
    did anything, and after `pause` seconds after one that did nothing.

    A look the database failed - a deadlock, a restart under the reader - is
    logged and slept off like one that did nothing: what it did not do is still
    on the record, so a later look finds it. A reader that died of one would
    leave every message after it ununderstood until something restarted it,
    and in the e2e stack nothing does. A warning, because nobody has to act.
    Only the database failing to answer for now (`StoreUnavailable`):
    anything else is a fault, and ends the process where somebody will see
    it.

    `sleep` is how the pause is spent, injected so that a test can end a loop
    that never returns.
    """
    while True:
        try:
            did = look()
        except StoreUnavailable:
            logger.warning("looking failed", exc_info=True)
            did = 0

        if not did:
            sleep(pause)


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


def _giving_up_understanding(connections: Connections) -> GiveUp:
    """What giving up on a message is, wired to the record."""
    return partial(give_up_understanding,
                   record=incident_conversation_over(connections))


def _giving_up_answering(connections: Connections) -> GiveUp:
    """What giving up on a question is, wired to the record."""
    return partial(give_up_answering,
                   status_of=status_from(incident_reads_over(connections)),
                   record=incident_conversation_over(connections))


def _understanding(connections: Connections,
                   model_for: ModelFor,
                   person_named: Callable[[str], str | None]) -> Understand:
    """What understanding one message is, wired to the database and the chat
    platform this process holds, and the model it is handed."""
    recorder = calls_into(connections)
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
                   status_of=status_from(reads),
                   person_named=person_named,
                   record=record)

    return understand_one


def _answering(connections: Connections, model_for: ModelFor) -> Answer:
    """What answering one question is, wired to the database this process
    holds, and the model it is handed."""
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
                        status_of=status_from(reads), record=record)

    return answer_one


def status_from(reads: IncidentReads) -> Callable[[str], IncidentStatus | None]:
    """Where an incident stands now, or `None` where it cannot be found.

    Its alert is not read, so a person writing about an incident whose alert
    cannot be read is still understood, and still answered."""
    def status_of(incident_id: str) -> IncidentStatus | None:
        standing = reads.standing(incident_id)

        return standing.status if standing is not None else None

    return status_of


def watch(connections: Connections,
          classifying_for: ModelFor,
          answering_for: ModelFor,
          person_named: Callable[[str], str | None],
          *,
          pause: float) -> NoReturn:
    """Understands what people write in incidents' threads, and answers what
    they ask, for as long as the process lives, over the connections, the
    models and the chat platform its root holds.

    `classifying_for` and `answering_for` are each a client per incident over
    the process's provider, under the model and effort of the call it makes -
    reading what a message meant, and answering a question; `person_named` is
    the chat platform's answer to what a person is called.
    """
    record = incident_conversation_over(connections)
    understanding = partial(watch_once, record.not_understood,
                            record.understanding_put_off,
                            _understanding(connections, classifying_for, person_named),
                            record.not_understood_yet,
                            _giving_up_understanding(connections))
    answering = partial(answer_once, record.awaiting_an_answer,
                        record.answer_put_off,
                        _answering(connections, answering_for),
                        record.not_answered_yet,
                        _giving_up_answering(connections))

    side_by_side(partial(look_forever, understanding, pause),
                 partial(look_forever, answering, pause))
