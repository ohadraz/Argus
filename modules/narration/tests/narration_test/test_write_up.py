"""What is said of the write-up, as its lines read.

Asked through `build_narration`: what a context answers is not yet a line. The
minute, the address, the aside and what a read rules out are laid beside it
elsewhere, and are the subjects of `test_laying_out` and `test_ruling_out`.
"""

from __future__ import annotations

import pytest
from argus_testkit import Scenario, all_of
from core import new_id
from incident_events import ExecutiveSynopsisWithheld, ExecutiveSynopsisWritten, PostmortemWritten
from narration.narrating import build_narration

from narration_test.framework.assertions import (
    the_lines_are_credited_to,
    the_only_line_does_not_mention,
    the_only_line_marks,
    the_only_line_reads,
    the_only_line_says,
)
from narration_test.framework.values import POSTMORTEM_WRITER


@pytest.mark.unit
def test_a_postmortem_line_is_its_summary_with_the_cause_marked() -> None:
    # The write-up in the few lines somebody reads first. The summary already
    # says the cause in plain words, and what customers lost as the page says
    # it - a floor so far where the service was not seen back - so the root
    # cause and the loss said again beside it were the cause twice and the loss
    # twice, the second as a final figure. The cause is the marked part: it is
    # what a reader scanning a channel of endings is looking for.
    the_cause = "A flag change turned off the fallback checkout relies on."
    the_summary = f"The service broke at 12:00 UTC. {the_cause} What Argus did: reverted it."
    some_engineer_minutes = 34

    a_write_up = PostmortemWritten(
        incident_id=new_id(),
        cause_in_plain_words=the_cause,
        executive_summary=the_summary,
        engineer_minutes=some_engineer_minutes
    )

    Scenario() \
        .given(a_write_up) \
        .when(lambda: build_narration([a_write_up])) \
        .then(all_of(the_only_line_marks(the_cause),
                     the_only_line_says(f"Wrote the postmortem - {the_summary}",
                                         f"{some_engineer_minutes} engineer minutes"),
                     the_lines_are_credited_to([POSTMORTEM_WRITER])))


@pytest.mark.unit
def test_a_postmortem_with_no_summary_is_said_to_have_been_written_and_no_more() -> None:
    # "Naming no cause" spoke of a root cause the line no longer carries, and a
    # summary nobody wrote is nothing to say.
    a_write_up = PostmortemWritten(incident_id=new_id())

    Scenario() \
        .given(a_write_up) \
        .when(lambda: build_narration([a_write_up])) \
        .then(the_only_line_reads("Wrote the postmortem"))


@pytest.mark.unit
def test_a_postmortem_line_says_nothing_of_minutes_nobody_spent() -> None:
    # Nobody paged, or nobody engaged: the page says "none" and why, and a
    # line in a channel saying so tells a reader nothing.
    no_engineer_minutes = 0
    a_write_up = PostmortemWritten(incident_id=new_id(), engineer_minutes=no_engineer_minutes)

    Scenario() \
        .given(a_write_up) \
        .when(lambda: build_narration([a_write_up])) \
        .then(the_only_line_does_not_mention("engineer minutes"))


@pytest.mark.unit
def test_a_synopsis_written_is_said_without_a_word_of_it() -> None:
    # What it says shows pay, and is for the people it is sent to: the
    # timeline is for everyone.
    a_synopsis = ExecutiveSynopsisWritten(incident_id=new_id())

    Scenario() \
        .given(a_synopsis) \
        .when(lambda: build_narration([a_synopsis])) \
        .then(all_of(the_only_line_reads("Wrote the executive synopsis"),
                     the_lines_are_credited_to([POSTMORTEM_WRITER])))


@pytest.mark.unit
def test_a_synopsis_withheld_is_said_with_why() -> None:
    # Nothing is sent for it, and the timeline is where anybody waiting for one
    # finds out why.
    some_reason = "the overview was refused twice"
    a_synopsis = ExecutiveSynopsisWithheld(incident_id=new_id(), reason=some_reason)

    Scenario() \
        .given(a_synopsis) \
        .when(lambda: build_narration([a_synopsis])) \
        .then(the_only_line_reads(f"Withheld the executive synopsis - {some_reason}"))
