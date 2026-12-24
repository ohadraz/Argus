"""The web process's root: its telemetry, its senders and platforms, then the app.

`python -m apps.web`. What each route does is `web_app`'s; this decides whom
the application hears from - each sender's and each platform's adapter, handed
to it as the port - and serves it.

A `main` of its own rather than uvicorn's command line, because the app is
built here, from this deployment's configuration, and because something has
to start this process's telemetry before the first request and close it after
the last - and the app's lifespan is the wrong place for that: every test that
drives the app through a `TestClient` runs the lifespan, and would install the
SDK for the whole test process and write a run directory each time it did.
"""

from __future__ import annotations

from argparse import ArgumentParser
from typing import Final

import uvicorn
from alert_source.grafana import GrafanaAlerts
from core import TelemetrySettings, the_clock
from fastapi import FastAPI
from postgres import DatabaseSettings, require_schema_at
from push_source.github import GitHubPushes, GitHubPushSettings
from target_repository import PYTEST_COLLECTS, RepositorySettings, SuiteNaming
from telemetry import start_telemetry
from web_app import WatchedRepositories, an_app

from apps.adapters.chat import HEARD_AT, ChatDeliverySettings, the_chat_platform_heard
from apps.adapters.code_host import CodeHostRepositorySettings, the_repository_named_in
from apps.adapters.oncall import OnCallDeliverySettings, the_oncall_platform_heard
from apps.adapters.trace_backend import TraceBackendSettings, to_the_trace_backend
from apps.starting.database import BETWEEN_ASKS, once_the_database_answers

# What this process is called in its telemetry, and the directory its runs are
# written under.
_SERVICE: Final = "argus-web"

# The senders of alerts this deployment hears, each at a route of its own,
# `/webhooks/alerts/<name>`, named for the sender. The first is heard at
# `/webhooks/alerts` too, with no name: every sender configured before senders
# had routes of their own posts there.
GRAFANA_ALERTS: Final = "grafana"

# The name the sender of pushes is heard under: `/webhooks/<name>/push`. It is in
# an address somebody configured with the vendor, so renaming it leaves the
# vendor's deliveries unheard until its side is edited too. The chat platform's is
# said beside the choice of it (`apps.adapters.chat.HEARD_AT`).
GITHUB_PUSHES: Final = "github"


def the_app_for(target: RepositorySettings,
                *,
                database: DatabaseSettings,
                repository: CodeHostRepositorySettings,
                pushes: GitHubPushSettings,
                oncall: OnCallDeliverySettings,
                chat: ChatDeliverySettings) -> FastAPI:
    """The application, hearing from what this deployment is configured for.

    Each sender and platform is built here and nowhere else in this process,
    from its own settings, and handed to the application as its port. The push
    source holds the secret the deployment was given for it, and nothing that
    reads a repository; which repository a push must be news of is the code
    host's to name, and read from its settings without a credential. Where the
    deployment has no chat platform none is registered, and where it has no
    on-call platform that one is `None`. Building any of them reaches nothing:
    each asks its vendor only when a delivery arrives.
    """
    chat_platform = the_chat_platform_heard(chat)

    return an_app(
        database=database,
        watched=WatchedRepositories(
            repositories=(
                target.the_repository(name=the_repository_named_in(repository),
                                      suite_naming=SuiteNaming(PYTEST_COLLECTS)),
            ),
            code_search=target.code_search
        ),
        alert_sources={GRAFANA_ALERTS: GrafanaAlerts()},
        the_unnamed_senders_name=GRAFANA_ALERTS,
        push_sources={GITHUB_PUSHES: GitHubPushes(pushes.github_webhook_secret)},
        oncall_platform=the_oncall_platform_heard(oncall),
        chat_platforms={HEARD_AT: chat_platform} if chat_platform is not None else {}
    )


def main(argv: list[str] | None = None) -> None:
    """The process: telemetry started, the database waited for, then serve until
    killed.

    `--host` and `--port` say where to listen, under the names uvicorn's own
    command line gives them.

    Served without uvicorn's own logging config, which would give its loggers
    handlers of their own and stop them propagating to the root, where
    telemetry listens. Without it, uvicorn's records reach the console and
    `logs.jsonl` like every other record.
    """

    the_clock()
    parser = ArgumentParser(description="Serves Argus's dashboard and its webhooks.")
    parser.add_argument("--host", default="127.0.0.1", help="the interface to listen on")
    parser.add_argument("--port", type=int, default=8000, help="the port to listen on")
    listening = parser.parse_args(argv)
    target = RepositorySettings()

    with start_telemetry(TelemetrySettings(), _SERVICE,
                         also=to_the_trace_backend(TraceBackendSettings())):
        database = DatabaseSettings()

        # Before the application is served, and not where its lifespan opens the
        # pool: a wait there would hold up the event loop, and with it the signal
        # that stops the process.
        once_the_database_answers(lambda: require_schema_at(database), pause=BETWEEN_ASKS,
                                  called="asking the database for its schema")

        app = the_app_for(target,
                          database=database,
                          repository=CodeHostRepositorySettings(),
                          pushes=GitHubPushSettings(),
                          oncall=OnCallDeliverySettings(),
                          chat=ChatDeliverySettings())
        uvicorn.run(app, host=listening.host, port=listening.port, log_config=None)


if __name__ == "__main__":
    main()
