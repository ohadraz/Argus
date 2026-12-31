"""How the page dresses a line it was given, and what it points that line at.

The account is the same wherever it is read; only the page has a stylesheet and
anchors. So the narration says what happened and which minute a line is about,
and the two things that exist because this is a web page - the class on the
marked word and the link beside it - are worked out here, from the line.

Derived rather than carried, which is what keeps the renderer shared: a Slack
message wants neither of these, and a renderer that produced them anyway would
be making every destination pay for the page's furniture.
"""

from __future__ import annotations

import re
from pathlib import Path

import pytest
import web_pages
from argus_testkit import Assertion, Scenario, all_of
from core import new_id
from core.models import IncidentStatus
from core.stored import NOT_RECORDED
from fix_contract import FixOutcome, OpenedPullRequest
from incident_events import (
    ActionTaken,
    AnchoredOnTheAlarm,
    FixAttempted,
    OnsetDetected,
    RecalledIncident,
    SimilarIncidentsRecalled,
    StatusChanged,
    VerdictReached,
)
from mitigation_contract import Verdict
from narration import NarrationLine, a_narration_line, shown
from web_pages.views.decorating import DecoratedLine, RowsHeld, decorated

SOME_MINUTE = "2026-08-30T10:03:00Z"
SOME_FLAG = "monthly-spend-feature"

# The rows a page holds, where no line in the case leads to one.
DONT_CARE_ROWS = RowsHeld(minutes=[], logged=[], flags=[])


@pytest.mark.unit
def test_a_status_line_wears_the_badge_the_header_wears() -> None:
    # The same green for `resolved` in both places. The class comes off the
    # status the line already marks, so the two cannot drift apart.
    Scenario() \
        .given(
            the_incident_resolving := a_narration_line(
                StatusChanged(incident_id=new_id(), to_status=IncidentStatus.RESOLVED,
                              reported=None)
            )
        ) \
        .when(lambda: decorated(the_incident_resolving, held=DONT_CARE_ROWS)) \
        .then(_it_is_dressed_as(f"moved-to {IncidentStatus.RESOLVED}"))


@pytest.mark.unit
def test_every_status_the_walk_can_reach_has_a_colour_on_the_page() -> None:
    # The invariant the class-from-the-line rule rests on: the page cannot
    # colour a status the account did not mark, and cannot mark one it did not
    # colour. The first half is enforced by deriving the class from the line;
    # nothing enforced the second, so a status added to the state machine
    # reached the page as an unstyled word and nothing failed.
    #
    # Read off the stylesheet rather than off a list kept beside it, because a
    # list is the second copy this exists to do without.
    Scenario() \
        .given(every_status := list(IncidentStatus)) \
        .when(lambda: _the_statuses_the_page_can_colour()) \
        .then(_nothing_is_left_uncoloured(every_status))


@pytest.mark.unit
def test_a_verdict_line_is_dressed_as_the_verdict_it_reached() -> None:
    # Red or green, and the page's own business: what the verdict was is the
    # account's, how it is coloured is not.
    some_verdict = Verdict.CONFIRMED

    Scenario() \
        .given(
            the_verdict := a_narration_line(
                VerdictReached(incident_id=new_id(), hypothesis_id=None, outcome=some_verdict,
                               candidate_number=None,
                               action_type=NOT_RECORDED,
                               subject=NOT_RECORDED,
                               performed=True)
            )
        ) \
        .when(lambda: decorated(the_verdict, held=DONT_CARE_ROWS)) \
        .then(_it_is_dressed_as(f"verdict {some_verdict}"))


@pytest.mark.unit
def test_a_line_with_nothing_marked_is_dressed_as_nothing() -> None:
    # Most lines. A class on a line with no marked word would be a span around
    # the whole sentence, which is a paragraph wearing a badge.
    Scenario() \
        .given(
            a_plain_line := a_narration_line(
                OnsetDetected(incident_id=new_id(), onset=SOME_MINUTE)
            )
        ) \
        .when(lambda: decorated(a_plain_line, held=DONT_CARE_ROWS)) \
        .then(_it_is_dressed_as(""))


@pytest.mark.unit
def test_the_onset_line_points_at_the_minute_it_named() -> None:
    # It names one minute out of ninety, and finding that minute by hand is the
    # work the link saves.
    Scenario() \
        .given(
            the_onset := a_narration_line(
                OnsetDetected(incident_id=new_id(), onset=SOME_MINUTE)
            )
        ) \
        .when(lambda: decorated(the_onset, held=_holding(minutes=[SOME_MINUTE]))) \
        .then(_it_points_at(f"#minute-{SOME_MINUTE}", "show the minute"))


@pytest.mark.unit
def test_the_line_saying_where_the_investigation_looked_from_points_at_that_minute() -> None:
    # Where nothing dated the incident, the minute the investigation looked from
    # is the one minute the account is about, and finding it by hand is the work
    # the link saves.
    Scenario() \
        .given(
            the_anchor := a_narration_line(
                AnchoredOnTheAlarm(incident_id=new_id(), minute=SOME_MINUTE)
            )
        ) \
        .when(lambda: decorated(the_anchor, held=_holding(minutes=[SOME_MINUTE]))) \
        .then(_it_points_at(f"#minute-{SOME_MINUTE}", "show the minute"))


@pytest.mark.unit
def test_an_onset_at_a_minute_the_page_holds_no_row_for_points_at_nothing() -> None:
    # The metrics stopped at the onset, so their table ended a minute before
    # it, and "show the minute" led to no row. A link that lands nowhere is
    # worse than none.
    Scenario() \
        .given(
            the_onset := a_narration_line(
                OnsetDetected(incident_id=new_id(), onset=SOME_MINUTE)
            )
        ) \
        .when(lambda: decorated(the_onset,
                                held=_holding(minutes=["2026-08-30T10:02:00Z"]))) \
        .then(_it_points_at("", ""))


@pytest.mark.unit
def test_an_action_line_points_at_the_change_it_reverted() -> None:
    # The action names one flag, so it can point at that flag's own row.
    Scenario() \
        .given(
            the_action := a_narration_line(
                ActionTaken(
                    incident_id=new_id(),
                    hypothesis_id=new_id(),
                    action_type="revert-feature-flag",
                    subject=SOME_FLAG,
                    enabled=False,
                    candidate_number=None
                )
            )
        ) \
        .when(lambda: decorated(the_action, held=_holding(flags=[SOME_FLAG]))) \
        .then(_it_points_at(f"#flag-{SOME_FLAG}", "the change it reverted"))


@pytest.mark.unit
def test_an_action_on_a_flag_the_page_holds_no_row_for_points_at_nothing() -> None:
    # A flag has a row only where the flag history read holds it. An action on
    # one it does not hold led to "the change it reverted" and landed nowhere -
    # the onset's dead link again, by another kind of line.
    Scenario() \
        .given(
            the_action := a_narration_line(
                ActionTaken(
                    incident_id=new_id(),
                    hypothesis_id=new_id(),
                    action_type="revert-feature-flag",
                    subject=SOME_FLAG,
                    enabled=False,
                    candidate_number=None
                )
            )
        ) \
        .when(lambda: decorated(the_action, held=_holding(flags=["some-other-flag"]))) \
        .then(_it_points_at("", ""))


@pytest.mark.unit
def test_a_line_that_read_a_channel_points_at_nothing() -> None:
    # "Show the metrics" beside a line that just said it read the metrics takes
    # a reader to a table they were going to scroll to anyway. It looks like
    # help and is furniture, so there is none.
    Scenario() \
        .given(
            the_verdict := a_narration_line(
                VerdictReached(incident_id=new_id(), hypothesis_id=None, outcome=Verdict.CONFIRMED,
                               candidate_number=None,
                               action_type=NOT_RECORDED,
                               subject=NOT_RECORDED,
                               performed=True)
            )
        ) \
        .when(lambda: decorated(the_verdict, held=DONT_CARE_ROWS)) \
        .then(_it_points_at("", ""))


@pytest.mark.unit
def test_a_proposed_fix_makes_the_address_it_marked_clickable() -> None:
    # The whole point of the line is to send somebody to the pull request, and a
    # URL a reader has to select and paste is one more reason not to look.
    where_it_can_be_read = "https://example.invalid/pull/7"

    Scenario() \
        .given(
            the_proposal := a_narration_line(
                FixAttempted(
                    incident_id=new_id(),
                    outcome=FixOutcome.PROPOSED,
                    pull_request=OpenedPullRequest(
                        number=7, url=where_it_can_be_read, branch="argus/fix-abc"
                    ),
                    detail="dont care what the node said"
                )
            )
        ) \
        .when(lambda: decorated(the_proposal, held=DONT_CARE_ROWS)) \
        .then(_the_marked_word_is_a_link_to(where_it_can_be_read))


@pytest.mark.unit
def test_a_proposed_fix_shown_by_its_name_makes_the_name_clickable() -> None:
    # Shown, the line marks "PR #7" rather than the address, and the name is
    # the way there.
    where_it_can_be_read = "https://example.invalid/pull/7"

    Scenario() \
        .given(
            the_proposal := shown(a_narration_line(
                FixAttempted(
                    incident_id=new_id(),
                    outcome=FixOutcome.PROPOSED,
                    pull_request=OpenedPullRequest(
                        number=7, url=where_it_can_be_read, branch="argus/fix-abc"
                    ),
                    detail="dont care what the node said"
                )
            ), {}, {where_it_can_be_read: "PR #7"})
        ) \
        .when(lambda: decorated(the_proposal, held=DONT_CARE_ROWS)) \
        .then(all_of(_it_still_marks(the_proposal),
                     _the_marked_word_is_a_link_to(where_it_can_be_read)))


@pytest.mark.unit
def test_a_fix_that_proposed_nothing_marks_a_word_that_is_not_a_link() -> None:
    # The marked word here is the refusal - prose, not an address. Linking it
    # would hand a reader "the repository refused the branch" to click on.
    Scenario() \
        .given(
            could_not := a_narration_line(
                FixAttempted(
                    incident_id=new_id(),
                    outcome=FixOutcome.NOT_POSSIBLE,
                    pull_request=None,
                    detail="the repository refused the branch"
                )
            )
        ) \
        .when(lambda: decorated(could_not, held=DONT_CARE_ROWS)) \
        .then(_the_marked_word_is_a_link_to(""))


@pytest.mark.unit
def test_an_earlier_incident_a_line_names_leads_to_that_incident_s_page() -> None:
    # A whole id is a name nobody looks up by hand, so the word in the sentence
    # is made the way there. Added to the links a shown line already carries
    # rather than in place of them: a revision the same line names still leads
    # to its commit.
    some_earlier_incident = "3f2b1a09-0000-4000-8000-00000000000a"
    some_revision = "7c3ca00"
    where_it_was_committed = "https://example.invalid/commit/7c3ca00"

    Scenario() \
        .given(
            the_recall := a_narration_line(
                SimilarIncidentsRecalled(
                    incident_id=new_id(),
                    recalled=[RecalledIncident(incident_id=some_earlier_incident, tried=[])]
                )
            ).model_copy(update={"links": {some_revision: where_it_was_committed}})
        ) \
        .when(lambda: decorated(the_recall, held=DONT_CARE_ROWS)) \
        .then(all_of(
            _it_links(some_earlier_incident, f"/incidents/{some_earlier_incident}"),
            _it_links(some_revision, where_it_was_committed)
        ))


@pytest.mark.unit
def test_a_line_naming_no_earlier_incident_gains_no_link() -> None:
    Scenario() \
        .given(
            the_action := a_narration_line(
                ActionTaken(
                    incident_id=new_id(),
                    hypothesis_id=new_id(),
                    action_type="revert-feature-flag",
                    subject=SOME_FLAG,
                    enabled=False,
                    candidate_number=None
                )
            )
        ) \
        .when(lambda: decorated(the_action, held=DONT_CARE_ROWS)) \
        .then(_it_links_nothing())


@pytest.mark.unit
def test_everything_the_line_already_said_is_still_said() -> None:
    # Dressing a line adds to it and changes nothing: the page shows the same
    # sentence, split the same way, as every other destination.
    Scenario() \
        .given(
            the_action := a_narration_line(
                ActionTaken(
                    incident_id=new_id(),
                    hypothesis_id=new_id(),
                    action_type="revert-feature-flag",
                    subject=SOME_FLAG,
                    enabled=False,
                    candidate_number=None
                )
            )
        ) \
        .when(lambda: decorated(the_action, held=DONT_CARE_ROWS)) \
        .then(all_of(_it_still_reads_as(the_action), _it_still_marks(the_action)))


def _holding(minutes: list[str] | None = None, flags: list[str] | None = None) -> RowsHeld:
    """A page holding rows for these minutes and these flags, and nothing else."""
    return RowsHeld(minutes=minutes or [], logged=[], flags=flags or [])


def _it_is_dressed_as(expected: str) -> Assertion[DecoratedLine]:
    def assertion(line: DecoratedLine) -> bool:
        if line.emphasis_class != expected:
            raise AssertionError(
                f"Expected it dressed as [{expected}], got [{line.emphasis_class}]."
            )

        return True

    return assertion


def _it_points_at(target: str, label: str) -> Assertion[DecoratedLine]:
    def assertion(line: DecoratedLine) -> bool:
        if (line.link_target, line.link_label) != (target, label):
            raise AssertionError(
                f"Expected a link to [{target}] reading [{label}], got "
                f"[{line.link_target}] reading [{line.link_label}]."
            )

        return True

    return assertion


def _the_marked_word_is_a_link_to(expected: str) -> Assertion[DecoratedLine]:
    def assertion(line: DecoratedLine) -> bool:
        if line.emphasis_href != expected:
            raise AssertionError(
                f"Expected the marked word linking to [{expected}], "
                f"got [{line.emphasis_href}]."
            )

        return True

    return assertion


def _it_links(word: str, address: str) -> Assertion[DecoratedLine]:
    def assertion(line: DecoratedLine) -> bool:
        if line.links.get(word) != address:
            raise AssertionError(
                f"Expected [{word}] linking to [{address}], got the links {line.links}."
            )

        return True

    return assertion


def _it_links_nothing() -> Assertion[DecoratedLine]:
    def assertion(line: DecoratedLine) -> bool:
        if line.links:
            raise AssertionError(f"Expected no links, got {line.links}.")

        return True

    return assertion


def _it_still_reads_as(undressed: NarrationLine) -> Assertion[DecoratedLine]:
    def assertion(line: DecoratedLine) -> bool:
        if (line.who, line.text, line.kind) != (undressed.who, undressed.text, undressed.kind):
            raise AssertionError(
                f"Expected [{undressed.who}: {undressed.text}], "
                f"got [{line.who}: {line.text}]."
            )

        return True

    return assertion


def _it_still_marks(undressed: NarrationLine) -> Assertion[DecoratedLine]:
    def assertion(line: DecoratedLine) -> bool:
        split = (line.before_emphasis, line.emphasis, line.after_emphasis)
        was = (undressed.before_emphasis, undressed.emphasis, undressed.after_emphasis)

        if split != was:
            raise AssertionError(f"Expected the split {was}, got {split}")

        return True

    return assertion


def _the_statuses_the_page_can_colour() -> set[str]:
    """Which statuses the stylesheet has a rule for, read off the stylesheet.

    The badge and the word inside a sentence are styled separately - one is the
    thing read from across the room, the other is a word in a line - so a status
    is only fully coloured when both carry a rule for it.
    """
    stylesheet = (
        Path(web_pages.__file__).parent / "assets" / "page.css"
    ).read_text(encoding="utf-8")

    badged = set(re.findall(r"\.status\.([a-z-]+)", stylesheet))
    worded = set(re.findall(r"\.moved-to\.([a-z-]+)", stylesheet))

    return badged & worded


def _nothing_is_left_uncoloured(expected: list[IncidentStatus]) -> Assertion[set[str]]:
    def assertion(coloured: set[str]) -> bool:
        uncoloured = sorted(
            str(status) for status in expected if str(status) not in coloured
        )

        if uncoloured:
            raise AssertionError(
                f"{uncoloured} reach the page as unstyled words: the state "
                f"machine can produce them and the stylesheet has no rule "
                f"giving them a badge and a colour inside a sentence."
            )

        return True

    return assertion
