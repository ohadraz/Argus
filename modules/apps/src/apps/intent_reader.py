"""The Intent Reader's root: what understands people's words in an incident's
thread (spec §7.5a).

`python -m apps.intent_reader`. What a message means and what it calls for is
`message_intent`'s; this decides who answers its model calls and which chat
platform it asks about people, and starts the loop.
"""

from __future__ import annotations

import logging
from functools import partial
from typing import Final

from chat_platform.slack import SlackSettings, slack_from
from core import DatabaseSettings, Settings, TelemetrySettings, get_settings, the_clock
from core.llm import build_llm_client
from core.models import ModelPolicy
from llm_anthropic import AnthropicProvider, AnthropicSettings
from message_intent.answering import answering_policy
from message_intent.watching import ModelFor, watch
from postgres import Connections, open_pool
from telemetry import start_telemetry
from telemetry.langfuse import LangfuseSettings, to_langfuse

logger = logging.getLogger(__name__)

# What this process is called in its telemetry.
_SERVICE: Final = "argus-intent"


def the_models_for(settings: Settings,
                   model_settings: AnthropicSettings) -> tuple[ModelFor, ModelFor]:
    """How this process gets a client for one incident, one for each of its two
    calls: classifying a message, then answering a question. Both over the
    provider its settings point at, each under its own model - the provider's
    to name - and its own effort, which is Argus's.

    Two, because the two calls are not alike: a classification is one short
    question with five answers, and a quick model reads it as well; an answer
    is prose read from the incident's whole account.

    The one place this process names a model vendor. The provider is built here
    and handed down as the port. Its adapter is imported at the top, as every
    adapter a root builds is: nothing imports a root, so the SDK it loads is
    loaded for this process alone.
    """
    provider = AnthropicProvider(model_settings)

    return (partial(build_llm_client, provider,
                    policy=ModelPolicy(model=model_settings.classifying_model,
                                       effort=settings.classifying_effort)),
            partial(build_llm_client, provider,
                    policy=answering_policy(model_settings.answering_model,
                                            settings.answering_effort)))


def main() -> None:
    """The process itself: a pool, two models, a chat platform, then watch
    until killed.

    An intent reader with no chat platform is not started at all: nothing would
    ever be written for it to understand, and a process idling on a record it
    can never act on is a process somebody has to wonder about.
    """

    the_clock()
    settings = get_settings()

    with start_telemetry(TelemetrySettings.of(settings), _SERVICE,
                         also=to_langfuse(LangfuseSettings())):
        platform = slack_from(SlackSettings())

        if platform is None:
            logger.warning("no chat platform configured")
            return

        with open_pool(DatabaseSettings.of(settings)) as pool:
            connections: Connections = pool.connection

            logger.info("intent reader started")

            classifying_for, answering_for = the_models_for(settings, AnthropicSettings())
            watch(connections, classifying_for, answering_for, platform.person_named,
                  pause=settings.intent_poll_seconds)


if __name__ == "__main__":
    main()
