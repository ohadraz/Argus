"""The Intent Reader's root: what understands people's words in an incident's
thread (spec §7.5a).

`python -m apps.intent_reader`. What a message means and what it calls for is
`message_intent`'s; this decides who answers its model calls and which chat
platform it asks about people, and starts the loop.
"""

from __future__ import annotations

import logging
from typing import Final

from agent_runtime import ModelPolicy, build_llm_client
from chat_platform.slack import SlackSettings, slack_from
from core import TelemetrySettings, the_clock
from llm_anthropic import AnthropicProvider, AnthropicSettings, a_provider_at
from message_intent import IntentSettings, ModelFor, answering_policy, watch
from postgres import Connections, DatabaseSettings, open_pool
from telemetry import start_telemetry
from telemetry.langfuse import LangfuseSettings, to_langfuse

logger = logging.getLogger(__name__)

# What this process is called in its telemetry.
_SERVICE: Final = "argus-intent"


def the_models_for(settings: IntentSettings,
                   provider: AnthropicProvider) -> tuple[ModelFor, ModelFor]:
    """How this process gets a client for one incident, one for each of its two
    calls: classifying a message, then answering a question. Both over
    `provider`, each under its own model - the provider's to name, read from
    its settings - and its own effort, which is Argus's.

    Two, because the two calls are not alike: a classification is one short
    question with five answers, and a quick model reads it as well; an answer
    is prose read from the incident's whole account.

    The one place this process names a model vendor. The provider is opened
    where the process starts and handed down as the port, so every message's
    clients talk through the SDK client it holds. Its adapter is imported at
    the top, as every adapter a root builds is: nothing imports a root, so the
    SDK it loads is loaded for this process alone.
    """
    # Built here, once, and not inside what builds a client under it: a policy
    # its own rules refuse is refused as the process starts, never at a message.
    classifying = ModelPolicy(model=provider.settings.classifying_model,
                              effort=settings.classifying_effort)
    answering = answering_policy(provider.settings.answering_model,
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
                         also=to_langfuse(LangfuseSettings())):
        platform = slack_from(SlackSettings())

        if platform is None:
            logger.warning("no chat platform configured")
            return

        with (open_pool(DatabaseSettings(), holding=None) as pool,
              a_provider_at(AnthropicSettings()) as provider):
            connections: Connections = pool.connection

            logger.info("intent reader started")

            classifying_for, answering_for = the_models_for(settings, provider)
            watch(connections, classifying_for, answering_for, platform.person_named,
                  pause=settings.intent_poll_seconds)


if __name__ == "__main__":
    main()
