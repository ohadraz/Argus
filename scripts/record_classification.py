"""Captures one real classification of a person's message, as a recording the
intent reader's double replays.

    uv run python -m scripts.record_classification <name> "<message>" [--incident <id>]

For example `intent-resolve "rolled the flag back by hand, we're fine"`.

With `--incident`, the message is a question and is answered too, from that
incident's timeline as the record holds it once the message is in it: the
intent reader's second call, stored as the recording's second answer, which is
the pair a question's case seeds. The intent reader answers a message the record
has already taken in, so its timeline ends with the person's own words; the
message is added to the timeline here as it would be filed, and never written,
so a held stack's own intent reader finds nothing new to understand. Postgres
has to be up and hold the incident - for free, a replayed walk held open:
`nox -s "record(mode='both')" -- feature-flag-toggle --replay --hold` prints
the incident it drove and keeps the stack up. The message has to be read
as a question, or nothing is kept - a reading that is not one is never
answered, and a case replaying it would wait on an answer that never comes.

A walk's recordings are captured by driving a whole incident through a stack
(`scripts/record_incident.py`). A classification needs none of that: the
intent reader asks the model one question about one message and nothing about the
world, so this starts the Anthropic double on a port of its own, tells it to
record, and asks the question through it with the intent reader's own classifier -
the prompt, the tool and the adapter the intent reader sends, which is what makes
the stored answer one a replay can stand on.

Stored under the name as given, with no mode in front of it. A mode is the set
of tools a walk is offered to find code with, and a classification is offered one tool
whatever the mode - which is also how `guard_recordings` tells the two apart.

One small paid call, and it needs `ANTHROPIC_API_KEY`. Refused, and nothing
kept, where the first answer could not be used: the classifier asks a second time,
and a recording of two answers is one a case seeding a single answer replays
half of.
"""

from __future__ import annotations

import argparse
import json
import os
import sys
import threading
import time
from typing import Any, Final

import httpx2
import uvicorn
from agent_runtime import ModelPolicy, build_llm_client
from anthropic_double.recordings import RECORDINGS_DIR
from anthropic_double.server import app as the_double
from chat_platform.slack_deliveries import SLACK
from conversation_contract import Meaning
from core import utc_now
from core.models import a_chat_message
from incident_events import PersonWrote
from incident_record.repository import events
from llm_anthropic import TOOL_USE_TYPE, AnthropicProvider, AnthropicSettings
from message_intent.answering import answer, answering_policy
from message_intent.classifying import classify
from message_intent.settings import IntentSettings
from narration import NarrationLine, build_narration
from postgres import DatabaseSettings, open_pool

# A port of its own, so this can run while a stack is up: the walk's double and
# the intent reader's are that stack's while it runs.
_PORT: Final = 8099
_BASE_URL: Final = f"http://localhost:{_PORT}"

# Who wrote the question, and which message it was. Never said in the timeline
# - a person's line names nobody and no message - so any will do.
_THE_PERSON: Final = "U-recording"
_THE_MESSAGE: Final = a_chat_message(SLACK, "recording", "0")

_A_MOMENT: Final = 0.05
_LONG_ENOUGH_TO_COME_UP: Final = 10.0


def main() -> None:
    """Classifies the message once - and answers it, given an incident - through
    the double in record mode, and says what was stored."""
    asked = _the_arguments()

    # Before anything reads a setting: the adapter is built from them, and this
    # is the one that points it at the double rather than at the API itself.
    os.environ["ANTHROPIC_BASE_URL"] = _BASE_URL
    settings = IntentSettings()
    model_settings = AnthropicSettings()

    if not model_settings.anthropic_api_key:
        sys.exit("ANTHROPIC_API_KEY is not set, so there is no model to record.")

    # Read before anything is recorded, so an incident the record does not hold
    # costs nothing and leaves nothing behind.
    story = (_the_timeline_of(asked.incident, asked.message)
             if asked.incident is not None else None)

    server = uvicorn.Server(uvicorn.Config(the_double, host="localhost", port=_PORT,
                                           log_level="warning"))
    serving = threading.Thread(target=server.run, daemon=True)
    serving.start()

    try:
        _once_it_answers()
        httpx2.post(f"{_BASE_URL}/double-control/reset").raise_for_status()
        httpx2.post(f"{_BASE_URL}/double-control/record",
                    json={"name": asked.name}).raise_for_status()

        # Each call under its own model and effort, as the Intent Reader asks it.
        provider = AnthropicProvider(model_settings)
        classifying = build_llm_client(provider, None,
                                       ModelPolicy(model=model_settings.classifying_model,
                                                   effort=settings.classifying_effort))
        answering = build_llm_client(provider, None,
                                     answering_policy(model_settings.answering_model,
                                                      settings.answering_effort))
        meaning = classify(asked.message, llm=classifying, platform=SLACK)
        answered = (answer(asked.message, story, answering, platform=SLACK)
                    if story is not None and meaning is Meaning.QUESTION else None)
        answers = int(_the_double_holds()["recorded"])
    finally:
        server.should_exit = True
        serving.join(timeout=_LONG_ENOUGH_TO_COME_UP)

    if story is None:
        if answers != 1:
            _throw_away(asked.name, answers)
            sys.exit(f"The model was asked {answers} times, so nothing was kept: a "
                     f"classification is one answer. Run it again.")

        print(f"Stored [{asked.name}]: the message classified as [{meaning}].")
        return

    if meaning is not Meaning.QUESTION:
        _throw_away(asked.name, answers)
        sys.exit(f"The message was classified as [{meaning}], not as a question, so "
                 f"nothing was kept: only a question is answered.")

    if answers != 2:
        _throw_away(asked.name, answers)
        sys.exit(f"The model was asked {answers} times, so nothing was kept: a "
                 f"question is one classification and one answer. Run it again.")

    print(f"Stored [{asked.name}]: the message classified as [{meaning}] and "
          f"answered: {answered}")


def _the_arguments() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=(__doc__ or "").strip().partition("\n")[0])
    parser.add_argument("name", help="what the recording is stored as, e.g. intent-resolve")
    parser.add_argument("message", help="what the person wrote, exactly")
    parser.add_argument("--incident", help="the incident whose timeline answers the "
                                           "message, which must be a question")

    return parser.parse_args()


def _the_timeline_of(incident_id: str, message: str) -> list[NarrationLine]:
    """The incident's timeline, read as the intent reader reads it when it
    answers: the record's events, then the message as it would be filed."""
    with open_pool(DatabaseSettings()) as pool, pool.connection() as conn:
        recorded = events.get_by_incident(conn, incident_id)

    if not recorded:
        sys.exit(f"The record holds nothing for incident [{incident_id}], so there "
                 f"is no timeline to answer from.")

    return build_narration([*recorded, PersonWrote(incident_id=incident_id,
                                                   message=_THE_MESSAGE,
                                                   person_id=_THE_PERSON,
                                                   text=message,
                                                   at=utc_now())])


def _the_double_holds() -> dict[str, Any]:
    held: dict[str, Any] = httpx2.get(f"{_BASE_URL}/double-control/state").json()

    return held


def _throw_away(name: str, answers: int) -> None:
    """Removes every answer the run stored, so a refused run leaves nothing that
    reads as a recording - saying first what each tool call submitted, since a
    refusal nobody can read is a run nobody can learn from."""
    for count in range(1, answers + 1):
        stem = name if count == 1 else f"{name}-{count}"
        stored = RECORDINGS_DIR / f"{stem}.json"
        # And what it was asked: a request with no answer beside it is one a
        # later run of fewer calls leaves standing.
        (RECORDINGS_DIR / f"{stem}.request.json").unlink(missing_ok=True)
        if stored.exists():
            for block in json.loads(stored.read_text(encoding="utf-8")).get("content", []):
                if block.get("type") == TOOL_USE_TYPE:
                    print(f"discarded [{stored.stem}] {block.get('name')}: "
                          f"{json.dumps(block.get('input'), ensure_ascii=False)}")

        stored.unlink(missing_ok=True)


def _once_it_answers() -> None:
    """Waits for the port, rather than guessing at how long a thread takes."""
    giving_up_at = time.monotonic() + _LONG_ENOUGH_TO_COME_UP
    while time.monotonic() < giving_up_at:
        try:
            httpx2.get(f"{_BASE_URL}/health", timeout=_A_MOMENT).raise_for_status()
            return
        except (httpx2.HTTPError, OSError):
            time.sleep(_A_MOMENT)

    raise RuntimeError(f"the anthropic double did not answer on {_BASE_URL} within "
                       f"{_LONG_ENOUGH_TO_COME_UP:.0f}s")


if __name__ == "__main__":
    main()
