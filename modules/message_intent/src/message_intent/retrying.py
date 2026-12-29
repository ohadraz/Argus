"""When the intent reader tries again at a message it failed at, and when it
stops trying.

Failing at one message is never a reason to stop at every other: a message
waiting to be tried again holds back only what is written after it in its own
incident (`incident_record`'s reads say how), and a question holds back
nothing.

The failures are of three kinds, because they say different things about the
message.

- The model's - unreachable, too slow, or refusing the request - is most often
  the deployment's: an API overloaded, a key revoked, a model the key may not use,
  the spending cap reached. Every message meets it alike, and none is to blame
  for it, so it is not counted against the message. Nor is too slow, though the
  provider may bill for it: a slow provider is slow for every message, and a
  minute is far more than an answer needs. The message is tried again until a
  day after its first failure, so a fault fixed within the day loses nothing,
  and a request no retry will mend is still let go.
- A row a newer Argus wrote, met in answering a question, is nobody's fault:
  during an upgrade an intent reader of that release answers it, or this one is
  replaced by it. So it is not counted either. In understanding a message it
  is counted as any other is: where the incident stands is read after the
  model has said what the message meant, so each retry pays for that again.
- Any other - a read or the write after the model's answer, or a fault in
  Argus - is this message's, and a retry is likely to meet it again. One after
  an answer is the dear one: each retry pays for the answer again. So it is
  counted, and given up on after a few.

Every failure is waited after alike, long enough that a reader failing at
everything is not a reader spinning, short against the five minutes a walk waits
on a person.

A try is claimed before it is made, by keeping that the message is not due again
before the claim runs out. A model asked first, and a write refused after it,
would be asked again by the next look, and paid for again, for as long as writes
are refused. The claim outlasts the try, or a second reader would ask the model
beside the first; so the model's time over one message is bounded, and the claim
is that bound and a little more. No longer, since a reader that dies in a try
leaves its message unread until the claim runs out.
"""

from __future__ import annotations

from collections.abc import Callable
from datetime import datetime, timedelta
from typing import Final

from agent_runtime import ModelUnavailable, OutOfTime, RequestRejected
from conversation_contract import FailedSoFar
from core import in_real_time
from core.stored import NewerShape

# How long a message waits after a failure before it is tried again.
A_WAIT: Final = timedelta(seconds=30)
# How long the model may take over one message, asked twice included.
LONGEST_ASKED: Final = timedelta(minutes=1)
# What a try does besides asking: the reads before it, the writer's name asked of
# the chat platform, and the write of what came of it.
_THE_REST_OF_A_TRY: Final = timedelta(seconds=15)
# How long a reader has a message to itself from when its try begins.
A_CLAIM: Final = LONGEST_ASKED + _THE_REST_OF_A_TRY
# How many failures counted against it a message is given up after.
# More than two or three, so a database that comes and goes for a minute does
# not cost a person their message.
MOST_COUNTED_FAILURES: Final = 5
# How long after its first failure a message is given up on, whatever failed.
LONGEST_TRIED: Final = timedelta(days=1)


def is_the_models(failure: BaseException) -> bool:
    """Whether `failure` is the model's - which counts against no message."""
    return isinstance(failure, ModelUnavailable | OutOfTime | RequestRejected)


def counted_in_understanding(failure: BaseException) -> bool:
    """Whether `failure`, met in understanding a message, counts against it."""
    return not is_the_models(failure)


def counted_in_answering(failure: BaseException) -> bool:
    """Whether `failure`, met in answering a question, counts against it.

    A newer row does not, because every read an answer needs comes before the
    model is asked: a question waiting for the release that can read the
    account costs no answer, however often it is tried."""
    return not (is_the_models(failure) or isinstance(failure, NewerShape))


def tried_again_at(at: datetime) -> datetime:
    """When a message that failed at `at` is next tried."""
    return at + A_WAIT


def claimed_until(at: datetime,
                  *,
                  in_real_time: Callable[[float], float] = in_real_time) -> datetime:
    """When the claim of a try that began at `at` runs out, on the stack's clock.

    The model is waited for in real time, whatever rate the stack's clock runs at,
    so the claim is as long in real time: on a clock ten times faster, ten times as
    much of it passes. The five minutes a walk waits on a person are thirty real
    seconds there, so a reader that dies in a try holds its message past them; the
    message is still understood afterwards."""
    return at + A_CLAIM / in_real_time(1.0)


def counted_out(counted: int) -> bool:
    """Whether a message with so many failures counted against it is no longer
    tried, whenever the first of them was."""
    return counted >= MOST_COUNTED_FAILURES


def given_up(so_far: FailedSoFar, now: datetime) -> bool:
    """Whether a message that has failed this way so far is no longer tried."""
    return counted_out(so_far.counted) or now - so_far.since >= LONGEST_TRIED
