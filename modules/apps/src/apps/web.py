"""The web process's root: its telemetry, then the pages an incident is read on.

`python -m apps.web`. What each route does is `web_app`'s; this hands it the sender
whose alerts it takes unsigned, and serves it. It holds no secret a
delivery is signed with: what other systems deliver is another process's
(`apps.webhooks`).

Its pages ask nobody who they are, and may be opened to the internet all the same.
Security is knowingly left aside in this course project (spec §14): no login, no
identity provider, and nothing here that keeps anybody out.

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
from core import TelemetrySettings, the_clock
from postgres import DatabaseSettings, require_schema_at
from telemetry import start_telemetry
from web_app.pages import a_page_app

from apps.adapters.alerts import the_unsigned_alert_senders
from apps.adapters.trace_backend import TraceBackendSettings, to_the_trace_backend
from apps.starting.database import BETWEEN_ASKS, once_the_database_answers

# What this process is called in its telemetry, and the directory its runs are
# written under.
_SERVICE: Final = "argus-web"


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
    parser = ArgumentParser(description="Serves the pages an incident is read on.")
    parser.add_argument("--host", default="127.0.0.1", help="the interface to listen on")
    parser.add_argument("--port", type=int, default=8000, help="the port to listen on")
    listening = parser.parse_args(argv)

    with start_telemetry(TelemetrySettings(), _SERVICE,
                         also=to_the_trace_backend(TraceBackendSettings())):
        database = DatabaseSettings()

        # Before the application is served, and not where its lifespan opens the
        # pool: a wait there would hold up the event loop, and with it the signal
        # that stops the process.
        once_the_database_answers(lambda: require_schema_at(database), pause=BETWEEN_ASKS,
                                  called="asking the database for its schema")

        app = a_page_app(database=database, alert_sources=the_unsigned_alert_senders())
        uvicorn.run(app, host=listening.host, port=listening.port, log_config=None)


if __name__ == "__main__":
    main()
