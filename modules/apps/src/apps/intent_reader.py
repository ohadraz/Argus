"""The Intent Reader's root: what understands people's words in an incident's
thread (spec §7.5a).

`python -m apps.intent_reader`. What a message means and what it calls for is
`message_intent`'s; this hands it who answers its model calls and the chat
platform it asks about people, and starts its two loops.
"""

from __future__ import annotations

import logging
import time
from collections.abc import Callable
from typing import Final, NoReturn

from agent_runtime import ModelPolicy, ModelProvider, build_llm_client
from background_loop import once_it_answers, pass_forever, side_by_side
from core import TelemetrySettings, the_clock
from message_intent import IntentReader, IntentSettings, ModelFor, answering_policy
from postgres import DatabaseSettings, Pool, StoreUnavailable, open_pool
from telemetry import start_telemetry

from apps.adapters.chat import ChatSettings, the_chat_platform_read
from apps.adapters.model_provider import ModelSettings, the_model_provider_at
from apps.adapters.trace_backend import TraceBackendSettings, to_the_trace_backend

logger = logging.getLogger(__name__)

# What this process is called in its telemetry.
_SERVICE: Final = "argus-intent"


def the_models_for(settings: IntentSettings,
                   models: ModelSettings,
                   provider: ModelProvider) -> tuple[ModelFor, ModelFor]:
    """How this process gets a client for one incident, one for each of its two
    calls: classifying a message, then answering a question. Both over
    `provider`, each under its own model - named in the provider's catalogue, and
    so in the provider's settings, `models` - and its own effort, which is Argus's.

    Two, because the two calls are not alike: a classification is one short
    question with five answers, and a quick model reads it as well; an answer
    is prose read from the incident's whole account.

    The provider is opened where the process starts and handed down as the port,
    so every message's clients talk through the SDK client it holds. Which vendor
    answers is chosen in `apps.adapters.model_provider`.
    """
    # Built here, once, and not inside what builds a client under it: a policy
    # its own rules refuse is refused as the process starts, never at a message.
    classifying = ModelPolicy(model=models.classifying_model,
                              effort=settings.classifying_effort)
    answering = answering_policy(models.answering_model,
                                 settings.answering_effort)

    # Each a lambda rather than a `partial`: mypy checks the call a lambda
    # makes, and says nothing of a `partial` that leaves an argument out.
    return (lambda replay: build_llm_client(provider, replay, classifying),
            lambda replay: build_llm_client(provider, replay, answering))


def main() -> None:
    """The process itself: a pool, two models, a chat platform, then understand
    and answer until killed.

    The two models share one provider, opened here and closed here, so every
    message's clients talk through the one SDK client it holds.

    An intent reader with no chat platform is not started at all: nothing would
    ever be written for it to understand, and a process idling on a record it
    can never act on is a process somebody has to wonder about.

    A database out of reach is waited for, as it is once the reader is running.
    """

    the_clock()
    settings = IntentSettings()

    with start_telemetry(TelemetrySettings(), _SERVICE,
                         also=to_the_trace_backend(TraceBackendSettings())):
        platform = the_chat_platform_read(ChatSettings())

        if platform is None:
            logger.warning("no chat platform configured")
            return

        models = ModelSettings()

        database = DatabaseSettings()

        with (the_pool_once_it_opens(lambda: open_pool(database, holding=None),
                                     pause=settings.intent_poll_seconds) as pool,
              the_model_provider_at(models) as provider):
            logger.info("intent reader started")

            classifying_for, answering_for = the_models_for(settings, models, provider)
            reader = IntentReader(connections=pool.connection,
                                  classifying_for=classifying_for,
                                  answering_for=answering_for,
                                  person_named=platform.person_named)

            side_by_side(
                lambda: keep_looking(reader.understand, called="understanding",
                                     pause=settings.intent_poll_seconds),
                lambda: keep_looking(reader.answer, called="answering",
                                     pause=settings.intent_poll_seconds)
            )


def the_pool_once_it_opens(opens: Callable[[], Pool],
                           *,
                           pause: float,
                           sleep: Callable[[float], None] = time.sleep) -> Pool:
    """The process's pool, asked of `opens` again every `pause` seconds while the
    database is out of reach. Nothing else is waited for: a database with no
    schema ends the process as it starts."""
    return once_it_answers(opens, called="opening the database", pause=pause,
                           transient=(StoreUnavailable,), sleep=sleep)


def keep_looking(pass_once: Callable[[], bool],
                 *,
                 called: str,
                 pause: float,
                 sleep: Callable[[float], None] = time.sleep) -> NoReturn:
    """Repeats one of the reader's two looks, said as `called`, for as long as the
    process lives. The database out of reach is waited out, and nothing else
    is: a model's failure stays with the message it was met in."""
    pass_forever(pass_once, called=called, pause=pause, transient=(StoreUnavailable,),
                 sleep=sleep)


if __name__ == "__main__":
    main()
