"""When the intent reader tries again at a message it failed at, and when it
stops trying.

Failing at one message is never a reason to stop at every other: a message
waiting to be tried again holds back only what is written after it in its own
incident (`incident_record`'s reads say how), and a question holds back
nothing.

The failures are of three kinds, because they say different things about the
message.

- The model's - unreachable, or refusing the request - is most often the
  deployment's: an API overloaded, a key revoked, a model the key may not use,
  the spending cap reached. Every message meets it alike, and none is to blame
  for it, so it is not counted against the message. It is tried again until a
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

Every failure waits the same while before the next try: long enough that a
reader failing at everything is not a reader spinning, short against the
five minutes a walk waits on a person.
"""

from __future__ import annotations

from datetime import datetime, timedelta
from typing import Final

from agent_runtime import ModelUnavailable, RequestRejected
from conversation_contract import FailedSoFar
from core.stored import NewerShape

# How long a message that failed waits before it is tried again.
A_WAIT: Final = timedelta(seconds=30)
# How many failures counted against it a message is given up after.
# More than two or three, so a database that comes and goes for a minute does
# not cost a person their message.
MOST_COUNTED_FAILURES: Final = 5
# How long after its first failure a message is given up on, whatever failed.
LONGEST_TRIED: Final = timedelta(days=1)


def is_the_models(failure: BaseException) -> bool:
    """Whether `failure` is the model's - which counts against no message."""
    return isinstance(failure, ModelUnavailable | RequestRejected)


def counted_in_understanding(failure: BaseException) -> bool:
    """Whether `failure`, met in understanding a message, counts against it."""
    return not is_the_models(failure)


def counted_in_answering(failure: BaseException) -> bool:
    """Whether `failure`, met in answering a question, counts against it.

    A newer row does not, because every read an answer needs comes before the
    model is asked: a question waiting for the release that can read the
    account costs no answer, however often it is tried."""
    return not (is_the_models(failure) or isinstance(failure, NewerShape))


def tried_again_at(failed_at: datetime) -> datetime:
    """When a message that failed at `failed_at` is next tried."""
    return failed_at + A_WAIT


def given_up(so_far: FailedSoFar, now: datetime) -> bool:
    """Whether a message that has failed this way so far is no longer tried."""
    return (so_far.counted >= MOST_COUNTED_FAILURES
            or now - so_far.since >= LONGEST_TRIED)
