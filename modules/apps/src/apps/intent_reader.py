"""The Intent Reader's root: what understands people's words in an incident's
thread (spec §7.5a).

`python -m apps.intent_reader`. What a message means and what it calls for is
`message_intent`'s; this hands it who answers its model calls and the chat
platform it asks about people, and starts the loop.
"""

from __future__ import annotations

import logging
from typing import Final

from agent_runtime import ModelPolicy, ModelProvider, build_llm_client
from core import TelemetrySettings, the_clock
from message_intent import IntentSettings, ModelFor, answering_policy, watch
from postgres import Connections, DatabaseSettings, open_pool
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
    """The process itself: a pool, two models, a chat platform, then watch
    until killed.

    The two models share one provider, opened here and closed here, so every
    message's clients talk through the one SDK client it holds.

    An intent reader with no chat platform is not started at all: nothing would
    ever be written for it to understand, and a process idling on a record it
    can never act on is a process somebody has to wonder about.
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

        with (open_pool(DatabaseSettings(), holding=None) as pool,
              the_model_provider_at(models) as provider):
            connections: Connections = pool.connection

            logger.info("intent reader started")

            classifying_for, answering_for = the_models_for(settings, models, provider)
            watch(connections, classifying_for, answering_for, platform.person_named,
                  pause=settings.intent_poll_seconds)


if __name__ == "__main__":
    main()
