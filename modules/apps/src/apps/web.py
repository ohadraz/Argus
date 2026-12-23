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
from chat_platform.slack import SlackSettings, slack_from
from code_host.github import GitHubRepositorySettings
from core import TelemetrySettings, the_clock
from fastapi import FastAPI
from oncall_source.pagerduty_adapter import pagerduty_from
from oncall_source.pagerduty_settings import PagerDutyDeliverySettings
from postgres import DatabaseSettings
from push_source.github import GitHubPushes, GitHubPushSettings
from target_repository import RepositorySettings
from telemetry import start_telemetry
from telemetry.langfuse import LangfuseSettings, to_langfuse
from web_app import WatchedRepository, an_app

# What this process is called in its telemetry, and the directory its runs are
# written under.
_SERVICE: Final = "argus-web"

# The senders of alerts this deployment hears, each at a route of its own,
# `/webhooks/alerts/<name>`, named for the sender. The first is heard at
# `/webhooks/alerts` too, with no name: every sender configured before senders
# had routes of their own posts there.
GRAFANA_ALERTS: Final = "grafana"

# The names the sender of pushes and the chat platform are heard under:
# `/webhooks/<name>/push`, and `/webhooks/<name>/events` and
# `/webhooks/<name>/interactions`. Each is in an address somebody configured
# with the vendor, so renaming one leaves that vendor's deliveries unheard
# until its side is edited too.
GITHUB_PUSHES: Final = "github"
SLACK_CHAT: Final = "slack"


def the_app_for(target: RepositorySettings,
                *,
                database: DatabaseSettings,
                repository: GitHubRepositorySettings,
                pushes: GitHubPushSettings,
                oncall: PagerDutyDeliverySettings,
                chat: SlackSettings) -> FastAPI:
    """The application, hearing from what this deployment is configured for.

    Each sender's and platform's adapter is built here and nowhere else, from
    its own settings, and handed to the application as its port. The push
    source holds the secret the deployment was given for it, and nothing that
    reads a repository; which repository a push must be news of is the code
    host's to name, and read from its settings without a credential. Where the
    deployment has no chat platform none is registered, and where it has no
    on-call platform that one is `None`. Building any of them reaches nothing:
    each asks its vendor only when a delivery arrives.
    """
    chat_platform = slack_from(chat)

    return an_app(
        database=database,
        watched=WatchedRepository(repository=repository.github_repository,
                                  target=target),
        alert_sources={GRAFANA_ALERTS: GrafanaAlerts()},
        the_unnamed_senders_name=GRAFANA_ALERTS,
        push_sources={GITHUB_PUSHES: GitHubPushes(pushes.github_webhook_secret)},
        oncall_platform=pagerduty_from(oncall, webhook_secret=oncall.pagerduty_webhook_secret),
        chat_platforms={SLACK_CHAT: chat_platform} if chat_platform is not None else {}
    )


def main(argv: list[str] | None = None) -> None:
    """The process: telemetry started, then serve until killed.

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
                         also=to_langfuse(LangfuseSettings())):
        app = the_app_for(target,
                          database=DatabaseSettings(),
                          repository=GitHubRepositorySettings(),
                          pushes=GitHubPushSettings(),
                          oncall=PagerDutyDeliverySettings(),
                          chat=SlackSettings())
        uvicorn.run(app, host=listening.host, port=listening.port, log_config=None)


if __name__ == "__main__":
    main()
