"""The webhook process's root: its telemetry, its senders and platforms, then the
application other systems deliver to.

`python -m apps.webhooks`. What each route does is `web_deliveries`'s; this decides whom the
application hears from - each sender's and each platform's adapter, handed to it as the
port - and serves it. It is the one process that holds a secret a delivery is signed
with. The pages are another process's (`apps.web`), on a port of its own. Both may be
opened to the internet: who may reach either is knowingly left aside in this course
project (spec §14).

A `main` of its own rather than uvicorn's command line, for the web process's reasons.
"""

from __future__ import annotations

from argparse import ArgumentParser
from typing import Final

import uvicorn
from core import TelemetrySettings, the_clock
from fastapi import FastAPI
from postgres import DatabaseSettings, require_schema_at
from push_source.github import GitHubPushes, GitHubPushSettings
from target_repository import RepositorySettings
from telemetry import start_telemetry
from web_deliveries import HeardChat, HeardOnCall, WatchedRepositories, a_webhook_app

from apps.adapters.alerts import AlertDeliverySettings, the_signed_alert_senders
from apps.adapters.chat import (
    HEARD_AT,
    ChatDeliverySettings,
    the_chat_deliveries,
    the_chat_platform_read,
)
from apps.adapters.oncall import (
    OnCallDeliverySettings,
    the_oncall_deliveries,
    the_oncall_platform_read,
)
from apps.adapters.trace_backend import TraceBackendSettings, to_the_trace_backend
from apps.starting.database import BETWEEN_ASKS, once_the_database_answers

# What this process is called in its telemetry, and the directory its runs are
# written under.
_SERVICE: Final = "argus-webhooks"

# The name the sender of pushes is heard under: `/webhooks/<name>/push`. It is in
# an address somebody configured with the vendor, so renaming it leaves the
# vendor's deliveries unheard until its side is edited too. The alerts' and the chat
# platform's are said beside the choice of each (`apps.adapters`).
GITHUB_PUSHES: Final = "github"


def the_app_for(target: RepositorySettings,
                *,
                database: DatabaseSettings,
                alerts: AlertDeliverySettings,
                pushes: GitHubPushSettings,
                oncall: OnCallDeliverySettings,
                chat: ChatDeliverySettings) -> FastAPI:
    """The application, hearing from what this deployment is configured for.

    Each sender and platform is built from its own settings and handed to the
    application as its port. The push source holds the secret the deployment was
    given for it, and nothing that reads a repository; which repositories a push may
    be news of is what `target` declares, and it holds no credential. The on-call and
    the chat platform are each handed as what they deliver beside what they are asked.
    Where the deployment has no chat platform, or no secret for its alerts, none is
    registered, and where it has no on-call platform that one is `None`. One that is
    configured without a secret is registered and refuses every delivery, in the log:
    answered as though it did not exist, nobody would learn why. Building any of them
    reaches nothing: each asks its vendor only when a delivery arrives.
    """
    oncall_platform = the_oncall_platform_read(oncall)
    chat_platform = the_chat_platform_read(chat)

    return a_webhook_app(
        database=database,
        watched=WatchedRepositories(
            repositories=target.repositories,
            code_search=target.code_search
        ),
        alert_sources=the_signed_alert_senders(alerts),
        push_sources={GITHUB_PUSHES: GitHubPushes(pushes.github_webhook_secret)},
        oncall_platform=(
            HeardOnCall(deliveries=the_oncall_deliveries(oncall), platform=oncall_platform)
            if oncall_platform is not None else None
        ),
        chat_platforms=(
            {HEARD_AT: HeardChat(deliveries=the_chat_deliveries(chat), platform=chat_platform)}
            if chat_platform is not None else {}
        )
    )


def main(argv: list[str] | None = None) -> None:
    """The process: telemetry started, the database waited for, then serve until
    killed.

    `--host` and `--port` say where to listen, under the names uvicorn's own
    command line gives them. The loopback unless told otherwise, as the
    web process's is.

    Served without uvicorn's own logging config, for the web process's reason.
    """

    the_clock()
    parser = ArgumentParser(description="Serves the webhooks Argus is reached at from outside.")
    parser.add_argument("--host", default="127.0.0.1", help="the interface to listen on")
    parser.add_argument("--port", type=int, default=8001, help="the port to listen on")
    listening = parser.parse_args(argv)
    target = RepositorySettings()

    with start_telemetry(TelemetrySettings(), _SERVICE,
                         also=to_the_trace_backend(TraceBackendSettings())):
        database = DatabaseSettings()

        # Before the application is served, for the web process's reason.
        once_the_database_answers(lambda: require_schema_at(database), pause=BETWEEN_ASKS,
                                  called="asking the database for its schema")

        app = the_app_for(target,
                          database=database,
                          alerts=AlertDeliverySettings(),
                          pushes=GitHubPushSettings(),
                          oncall=OnCallDeliverySettings(),
                          chat=ChatDeliverySettings())
        uvicorn.run(app, host=listening.host, port=listening.port, log_config=None)


if __name__ == "__main__":
    main()
