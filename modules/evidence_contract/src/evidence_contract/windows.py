from __future__ import annotations

from datetime import timedelta
from typing import Self

from core import DeclaredSettings
from pydantic import Field, model_validator

from evidence_contract.window import Window


class EvidenceWindows(DeclaredSettings):
    """How wide a window of evidence is, by default and at most, and how late its
    last minute is reported.

    The log windows a read derives for itself and the ceiling on any, the one
    span metrics are summarised over with how long after a minute ends its source
    reports it, and how far back changes are looked for.
    The read tier serves them and the Investigator asks for them, so they are
    the contract between the two, with the one rule for what is served of a log
    window too wide (`the_log_window_served`). The three relationships between them
    (`_windows_must_be_consistent`) are checked in one place, since no field can
    check them alone. A reader of these is handed this class, by its process's
    root, as a parameter of whatever uses it.
    """

    log_initial_lookback_minutes: int = Field(default=30)
    log_initial_lookahead_minutes: int = Field(default=10)
    # Ceiling on any log window. Widening is how a reasoning caller reaches an
    # onset that predates its window; this stops that widening from degenerating
    # into a full-log dump.
    log_max_window_minutes: int = Field(default=180)

    # Metrics are pre-aggregated - one minute is one row - so the summary
    # is fetched at one fixed, wide span rather than iterating. Expected to be
    # wider than the log ceiling: seeing an onset Argus cannot afford to read
    # logs for is a useful answer ("onset predates my log budget"), where not
    # seeing it at all is a silent miss.
    metrics_window_minutes: int = Field(default=360)

    # How many minutes after a minute ends the metrics source reports it. One for a
    # real Prometheus, which answers a minute once it is over. Zero where the source
    # also reports the minute in progress, as the Target Environment's stand-in does
    # by default. A wait for a minute that ends without it ends before that minute can
    # be read, and a recovery is dated by it.
    metrics_reporting_lag_minutes: int = Field(default=1, ge=0)

    # How far back to look for changes. Wide on purpose, and far wider than
    # any log window: a cause precedes its symptoms by an unbounded lag - a
    # flag toggled at 09:00 that only breaks under the 14:00 peak - and
    # changes are sparse, so a day of them is a handful of rows where a day of
    # logs is millions of lines.
    change_lookback_minutes: int = Field(default=1440, gt=0)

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

    def the_log_window_served(self, asked: Window) -> Window:
        """What is served of the log window `asked` for: all of it, or its last
        `log_max_window_minutes` where it is wider. The end is kept, since it is the
        half certainly inside the incident."""
        the_widest_served = timedelta(minutes=self.log_max_window_minutes)

        return Window(start=max(asked.start, asked.end - the_widest_served), end=asked.end)
