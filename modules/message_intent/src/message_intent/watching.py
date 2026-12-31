"""The process that understands what people wrote in incidents' threads.

It does two things, each repeated apart from the other: ask the incident record for the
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

The process - the record over its pool, the model provider, the chat platform -
is built by its root, `apps.intent_reader`, which hands them to `IntentReader` as
roles and ports and repeats its two looks. Two such processes share the work:
each try is claimed on the record before a model is asked (`PutOff`).
"""

from __future__ import annotations

import logging
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from datetime import datetime
from functools import partial
from typing import Final, Protocol

from agent_runtime import LLMClient, RequestRejected
from conversation_contract import FailedSoFar, ThreadMessage
from core import Now, utc_now
from core.models import IncidentStatus, Reference
from core.replay import Recorder, Replay
from core.telemetry import ARGUS_INCIDENT_ID
from incident_events import IncidentEvent
from incident_record import IncidentConversation, IncidentReads
from narration import build_narration

from message_intent.answering import answer
from message_intent.classifying import classify
from message_intent.retrying import (
    claimed_until,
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
# Stopping trying at one message, and keeping what that leaves it as.
type GiveUp = Callable[[ThreadMessage], None]
# Whether a failure counts against what it was met in.
type Counts = Callable[[BaseException], bool]
# A client for one incident's calls, recording into that incident's replay log.
type ModelFor = Callable[[Replay], LLMClient]


class PutOff(Protocol):
    """Claims a try at a message due at `now`, by keeping that it is not due
    again before `until`, and says how many failures are counted against it - or
    `None` where it is no longer owed the try, or another reader claimed it
    first."""

    def __call__(self,
                 message: Reference,
                 /,
                 *,
                 now: datetime,
                 until: datetime) -> int | None: ...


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
               now: Now = utc_now,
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
                      counts=counted_in_understanding, failing="message not understood",
                      failed_at="understanding")
               for written in not_understood(now(), batch))


def answer_once(awaiting: AwaitingAnAnswer,
                put_off: PutOff,
                answer_one: Answer,
                not_answered_yet: KeepFailure,
                give_up: GiveUp,
                *,
                now: Now = utc_now,
                batch: int = _A_BATCH) -> int:
    """One look: answers each question due to be, oldest first, and says how
    many it is done with - answered, or given up on. Each is put off before it
    is answered, as a message is before it is understood.

    A question that could not be answered is kept as failed and tried again a
    while later, as a message that could not be understood is; no answer
    depends on another's, so it holds back nothing.
    """
    return sum(_tried(question, put_off, answer_one, not_answered_yet, give_up, now,
                      counts=counted_in_answering, failing="question not answered yet",
                      failed_at="answering")
               for question in awaiting(now(), batch))


def _tried(owed: ThreadMessage,
           put_off: PutOff,
           do: Callable[[ThreadMessage], None],
           keep_failure: KeepFailure,
           give_up: GiveUp,
           now: Now,
           *,
           counts: Counts,
           failing: str,
           failed_at: str) -> bool:
    """Does what `owed` is owed, and says whether it is done with: done, or
    failed for long enough to be given up on. `counts` says which failures
    count towards that, `failing` is what a failure is said as, and
    `failed_at` names what was being done where it is given up on.

    Put off first, and raised where that is refused, so doing it is never paid
    for where what became of it could not be kept, or by a reader another is
    ahead of. One already counted out is given up on without being done again:
    giving up on it was refused after its last failure, and may be refused now."""
    said = {ARGUS_INCIDENT_ID: owed.incident_id, "chat_message": owed.message.value}
    at = now()
    counted = put_off(owed.message, now=at, until=claimed_until(at))

    if counted is None:
        return False

    if counted_out(counted):
        give_up(owed)
        logger.error("message given up on",
                     extra={**said, "failed_at": failed_at, "failures": counted})

        return True

    try:
        do(owed)
    except Exception as failure:
        # Anything at all, deliberately: whatever failed, the message is tried
        # again later, or given up on, and never left to stop the reader. A
        # failure that keeps happening keeps being said.
        # An error where the request was rejected: a key, a model or a spending cap is a
        # person's to mend, and anything else may pass.
        level = logging.ERROR if isinstance(failure, RequestRejected) else logging.WARNING
        logger.log(level, failing, exc_info=True, extra=said)

        return _kept_failing(owed, keep_failure, give_up, now(), said,
                             counted=counts(failure), failed_at=failed_at)

    return True


def _kept_failing(owed: ThreadMessage,
                  keep_failure: KeepFailure,
                  give_up: GiveUp,
                  at: datetime,
                  said: dict[str, str],
                  *,
                  counted: bool,
                  failed_at: str) -> bool:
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
    logger.error("message given up on",
                 extra={**said, "failed_at": failed_at, "failures": so_far.counted,
                        "failing_since": so_far.since.isoformat()})

    return True


def _giving_up_understanding(conversation: IncidentConversation) -> GiveUp:
    """What giving up on a message is, wired to the record."""
    return partial(give_up_understanding, record=conversation)


def _giving_up_answering(conversation: IncidentConversation, reads: IncidentReads) -> GiveUp:
    """What giving up on a question is, wired to the record."""
    return partial(give_up_answering, status_of=status_from(reads), record=conversation)


def _understanding(conversation: IncidentConversation,
                   reads: IncidentReads,
                   recorder: Recorder,
                   model_for: ModelFor,
                   person_named: Callable[[str], str | None]) -> Understand:
    """What understanding one message is, wired to the record and the chat
    platform this process holds, and the model it is handed."""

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
                   record=conversation)

    return understand_one


def _answering(conversation: IncidentConversation,
               reads: IncidentReads,
               recorder: Recorder,
               model_for: ModelFor) -> Answer:
    """What answering one question is, wired to the record this process holds,
    and the model it is handed."""

    def answer_of(question: ThreadMessage, account: Sequence[IncidentEvent]) -> str | None:
        # The account it is handed said as the timeline, and the question told
        # on the platform it was asked on, as `meaning_of` is.
        return answer(question.text, build_narration(account),
                      model_for(Replay(question.incident_id, recorder)),
                      platform=question.message.source)

    def answer_one(question: ThreadMessage) -> None:
        answer_awaiting(question, account_of=reads.account, answer_of=answer_of,
                        status_of=status_from(reads), record=conversation)

    return answer_one


def status_from(reads: IncidentReads) -> Callable[[str], IncidentStatus | None]:
    """Where an incident stands now, or `None` where it cannot be found.

    Its alert is not read, so a person writing about an incident whose alert
    cannot be read is still understood, and still answered."""
    def status_of(incident_id: str) -> IncidentStatus | None:
        standing = reads.standing(incident_id)

        return standing.status if standing is not None else None

    return status_of


@dataclass(frozen=True, kw_only=True)
class IntentReader:
    """What understands what people write in incidents' threads and answers what
    they ask, over the record, the models and the chat platform its root holds.

    `conversation` is what people wrote and what was made of it, `reads` the
    incident a question is answered from, and `recorder` the replay log each call
    to a model is kept in.

    `classifying_for` and `answering_for` are each a client per incident over
    the process's provider, under the model and effort of the call it makes -
    reading what a message meant, and answering a question; `person_named` is
    the chat platform's answer to what a person is called.

    Two looks and not one, for its process to repeat apart: an answer is a whole
    model call, which the next message has no reason to wait behind. Each says
    whether it was done with anything, which is whether to look again at once.
    """

    conversation: IncidentConversation
    reads: IncidentReads
    recorder: Recorder
    classifying_for: ModelFor
    answering_for: ModelFor
    person_named: Callable[[str], str | None]

    def understand(self) -> bool:
        """One look at the messages nobody has understood yet."""
        return watch_once(self.conversation.not_understood,
                          self.conversation.understanding_put_off,
                          _understanding(self.conversation, self.reads, self.recorder,
                                         self.classifying_for, self.person_named),
                          self.conversation.not_understood_yet,
                          _giving_up_understanding(self.conversation)) > 0

    def answer(self) -> bool:
        """One look at the questions understood and not yet answered."""
        return answer_once(self.conversation.awaiting_an_answer,
                           self.conversation.answer_put_off,
                           _answering(self.conversation, self.reads, self.recorder,
                                      self.answering_for),
                           self.conversation.not_answered_yet,
                           _giving_up_answering(self.conversation, self.reads)) > 0
