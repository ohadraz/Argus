from __future__ import annotations

from functools import lru_cache
from typing import Self

from pydantic import Field, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

from core.models.code_search import CodeSearch


class DeclaredSettings(BaseSettings):
    """What one module reads from the environment, declared by that module.

    Every setting Argus has is declared once, on a class built on this base,
    in the package that owns it - the package every process reading it
    installs. A deployment configures one flat surface of variables, each named
    for its field (`RUN_LEASE_SECONDS` for `run_lease_seconds`), and which
    class declares a variable is a fact about the code rather than about the
    deployment. A value one package owns reaches another as a parameter of
    whatever uses it, never as a second field: two declarations of one variable
    are two places to default it, constrain it and describe it, and the day they
    disagree nothing says which one a process read.

    Only a process's root (`apps`) builds one, once, where the process starts,
    and hands it to the library that declared it - a library that built its own
    would read what the root cannot see, and a test wanting another value would
    have to change the environment to say so.

    Read from `.env` as well as the environment, ignoring every variable another
    class declares, and frozen: configuration is read at the top of a process,
    and a value that could be edited on the way down would be a second way to
    configure Argus.
    """

    model_config = SettingsConfigDict(env_file=".env", extra="ignore", frozen=True)


class AdapterSettings(DeclaredSettings):
    """What one vendor's adapter needs, declared by that adapter.

    No setting of Argus's own names a vendor; each adapter declares its own
    settings on this base - the address it reaches, the credential it holds, the
    names in its vendor's catalogue - and a process's root reads them, once,
    beside every other module's. So swapping a vendor is an adapter and its
    roots edited, and never a setting of Argus's own.

    A field is read from the variable named for it, as every declared setting's
    is - a deployment configures `SLACK_BOT_TOKEN` whichever class declares it -
    unless the adapter's settings say a prefix of their own, as Unleash's do
    (`UNLEASH_BASE_URL` for `base_url`).
    """


class TelemetrySettings(DeclaredSettings):
    """Where a process's traces, metrics and logs go.

    The directory every signal is written under, the general OTLP backend that
    may receive them as well, and the level below which nothing is logged.
    Handed to `telemetry` at the top of each process, which is the only reader:
    instrumented code speaks the OTel API and never learns where what it
    emitted ended up. A vendor's backend is that vendor's settings, read by the
    process's root beside these.
    """

    # Where every process writes its traces, metrics and logs, as OTLP JSON
    # lines - always, whether or not a backend below is configured. The files
    # are for a person debugging, and a directory that only filled when someone
    # remembered to stand up a collector would be empty the day it was needed.
    # Relative paths resolve against the process's working directory, which is
    # the repository root for everything nox starts; the repository ignores it.
    telemetry_directory: str = Field(default=".telemetry")

    # A general OTLP backend, which receives all three signals over HTTP beside
    # the files. Named as OTel names them everywhere else, so whoever configures
    # a collector already knows these. Empty sends nothing anywhere: the
    # default is a deployment that keeps its telemetry to itself.
    #
    # The headers are OTel's own format - comma-separated `key=value` pairs -
    # and are where a backend's credential goes.
    otel_exporter_otlp_endpoint: str = Field(default="")
    otel_exporter_otlp_headers: str = Field(default="")

    # The lowest level a process logs at, by the stdlib's own names. INFO is a
    # production's audit trail; DEBUG is for the incident somebody is chasing,
    # and is switched on by restarting the process with this lowered.
    log_level: str = Field(default="INFO")


class Settings(DeclaredSettings):
    """The settings of Argus's own that no one package declares yet: the Target
    Service's repository as Argus reads it, and how wide a window of evidence
    is, by default and at most.

    The repository's are the branch that is deployed, the directories that hold
    the service and the ways its code is searched - read by Code-Fix in the
    worker, the index in its own process, the read tier and the web process,
    which agree on them only by reading the same declaration. The windows are
    the log windows a read derives for itself and the ceiling on any, the one
    span metrics are summarised over, and how far back changes are looked for:
    the read tier serves them and the Investigator asks for them, and the three
    relationships between them (`_windows_must_be_consistent`) are checked in
    one place, since no field can check them alone.

    Every other setting is declared by the package that owns it, on
    `DeclaredSettings`. A reader of these is handed this class, by its
    process's root, as a parameter of whatever uses it.
    """

    # The branch a fix is cut from and proposed onto - the one that is actually
    # deployed, since a fix against anything else patches a repository nobody
    # is running. So it is also the branch the index describes and the one a
    # push to is a push of what is deployed.
    deployed_branch: str = Field(default="main")
    # Which ways of finding code this deployment has: `grep`, `meaning` or
    # `both`. It decides more than what Code-Fix is offered - `grep` builds no
    # index, opens no vector store and registers no retrieval tool, so a
    # deployment that will not use RAG does none of that work rather than
    # doing it for nobody.
    #
    # `both` is the production setting. The model is handed both tools and
    # picks per question, which is the choice it is best placed to make: a
    # cause with a name is found faster by grep, and one that only has a
    # description is found at all by meaning.
    #
    # The single channels are for the benchmark (§21). Comparing two
    # retrievers means running each alone over the same incidents, which is
    # only a comparison if the choice can be taken away from the model.
    code_search: CodeSearch = Field(default=CodeSearch.BOTH)
    # Which directories of the service's repository hold the service itself, comma
    # separated. Empty is the whole repository, and is right whenever the
    # repository is nothing but the service.
    #
    # The demo's is not: `Argus-Demo-Target-App` ships the shop beside the rig
    # that stages incidents against it, and a fix agent reading the rig is
    # reading how its own incidents are generated. A real deployment points
    # Argus at a service repository and leaves this empty.
    service_source_paths: str = Field(default="")

    log_initial_lookback_minutes: int = Field(default=30)
    log_initial_lookahead_minutes: int = Field(default=10)
    # Ceiling on any log window. Widening is how a reasoning caller reaches an
    # onset that predates its window; this stops that widening from degenerating
    # into a full-log dump.
    log_max_window_minutes: int = Field(default=180)

    # Metrics are pre-aggregated - one minute is four numbers - so the summary
    # is fetched at one fixed, wide span rather than iterating. Expected to be
    # wider than the log ceiling: seeing an onset Argus cannot afford to read
    # logs for is a useful answer ("onset predates my log budget"), where not
    # seeing it at all is a silent miss.
    metrics_window_minutes: int = Field(default=360)

    # How far back to look for changes. Wide on purpose, and far wider than
    # any log window: a cause precedes its symptoms by an unbounded lag - a
    # flag toggled at 09:00 that only breaks under the 14:00 peak - and
    # changes are sparse, so a day of them is a handful of rows where a day of
    # logs is millions of lines.
    change_lookback_minutes: int = Field(default=1440, gt=0)

    @property
    def searches_by_meaning(self) -> bool:
        """Whether this deployment keeps an index and offers a search by
        meaning - `meaning` or `both`."""
        return self.code_search is not CodeSearch.GREP

    @model_validator(mode="after")
    def _windows_must_be_consistent(self) -> Self:
        """Rejects a configuration whose windows contradict each other.

        Three relationships have to hold for retrieval to make sense, and
        none of them is enforced by the individual fields:

        - The log ceiling must admit the window the server derives itself.
          Otherwise `get_log_lines` hands out a 40-minute derived window while
          refusing a 40-minute explicit one - the derived path does no
          clamping, so nothing else would catch it.
        - The metrics span must exceed that ceiling. Metrics exist to locate an
          onset the log budget may not reach; a metrics window no wider than
          the logs' can only ever confirm what the logs already showed.
        - The change lookback must exceed it too, for the same reason. The
          change channel exists to surface a cause the log window cannot
          reach; no wider than the ceiling, it can only repeat what the logs
          already carried.
        """
        derived_log_window_minutes = (
            self.log_initial_lookback_minutes + self.log_initial_lookahead_minutes
        )

        if self.log_max_window_minutes < derived_log_window_minutes:
            raise ValueError(
                f"log_max_window_minutes ({self.log_max_window_minutes}) must be at least the "
                f"derived log window of {derived_log_window_minutes} minutes "
                f"(log_initial_lookback_minutes + log_initial_lookahead_minutes)"
            )

        if self.metrics_window_minutes <= self.log_max_window_minutes:
            raise ValueError(
                f"metrics_window_minutes ({self.metrics_window_minutes}) must be wider than "
                f"log_max_window_minutes ({self.log_max_window_minutes})"
            )

        if self.change_lookback_minutes <= self.log_max_window_minutes:
            raise ValueError(
                f"change_lookback_minutes ({self.change_lookback_minutes}) must be wider than "
                f"log_max_window_minutes ({self.log_max_window_minutes})"
            )

        return self


@lru_cache
def get_settings() -> Settings:
    """The kernel's settings, read from the environment once per process.

    Called by a process's root (`apps`), and otherwise only where the layering
    guard allows it with its reason. Everything below a root is handed what it
    reads.
    """
    return Settings()
