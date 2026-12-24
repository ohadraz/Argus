"""What a person meant by what they wrote about an incident (spec §7).

The Communicator's counterpart. The Communicator says what happened, where
people are; the Intent Reader understands what people say back. It finds on the
incident record every message a person wrote in an incident's thread that
nobody has understood, asks the model to classify it - what did they mean - and
records the answer. Where the answer is that the incident is over, it offers
that person the chance to confirm it; where it is a question, it answers it
from the incident's record, apart from understanding, so nothing waits on the
answer.

It never posts. What it decides reaches the thread as an event, through the
relay, like everything else Argus says.

Offered here is what its process repeats (`IntentReader`) and what that is built from:
the settings, the policy a question is answered under, and how a client is got
for one incident (`ModelFor`). Beside them the two calls it makes, `classify` and
`answer`, each with what it asks the model and what it may be answered with, for
whoever measures or records them, and the words it says where it has no answer
(`THE_RECORD_IS_SILENT`, `COULD_NOT_ANSWER`).
"""

from __future__ import annotations

from message_intent.answering import (
    ANSWERING_BRIEF,
    SUBMIT_ANSWER,
    THE_RECORD_IS_SILENT,
    answer,
    answering_policy,
    the_question_asked,
)
from message_intent.classifying import classify
from message_intent.prompting import SUBMIT_MEANING, opening_ask
from message_intent.settings import IntentSettings
from message_intent.understanding import COULD_NOT_ANSWER
from message_intent.watching import IntentReader, ModelFor

__all__ = [
    "ANSWERING_BRIEF",
    "COULD_NOT_ANSWER",
    "SUBMIT_ANSWER",
    "SUBMIT_MEANING",
    "THE_RECORD_IS_SILENT",
    "IntentReader",
    "IntentSettings",
    "ModelFor",
    "answer",
    "answering_policy",
    "classify",
    "opening_ask",
    "the_question_asked"
]
