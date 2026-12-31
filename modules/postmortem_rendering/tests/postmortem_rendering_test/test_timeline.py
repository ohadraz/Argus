"""The incident in order: every line of its narration in UTC, with the four
markers Argus placed - the date said where the day changes, and only there.

Each case is one postmortem and what the section says.
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

import pytest
from argus_testkit import Scenario, the_answer_was
from fix_contract import OpenedPullRequest
from postmortem_contract import TimelineMarker
from postmortem_rendering.lines import Line, Role, Run
from postmortem_rendering.timeline import TimelineRow, the_timeline

from postmortem_rendering_test.framework.builders import (
    SOME_DEPLOYED_REVISION,
    SOME_REPOSITORY_ADDRESS,
    a_deploy_read,
    a_postmortem,
    the_page_of,
)
from postmortem_rendering_test.framework.sections import a_hypothesis_weighed, a_timed_entry

SOME_MOMENT = datetime(2026, 10, 11, 14, 3, tzinfo=UTC)


@pytest.mark.unit
def test_a_line_carries_its_time_its_marker_who_said_it_and_the_narration() -> None:
    Scenario() \
        .given(
            some_postmortem := a_postmortem(timeline=[
                a_timed_entry(at=SOME_MOMENT, who="Investigator Agent",
                              text="the service began to fail",
                              marker=TimelineMarker.IMPACT_BEGINS, label="E1")])
        ) \
        .when(
            lambda: the_timeline(some_postmortem, the_page_of).rows
        ) \
        .then(
            the_answer_was((TimelineRow(label="E1", at="Oct 11 14:03",
                                        marker="IMPACT BEGINS", who="Investigator Agent",
                                        text=Line(runs=(Run(text="the service began to fail",
                                                            role=Role.NARRATION),))),)))


@pytest.mark.unit
def test_a_line_naming_the_candidates_it_formed_cites_each_one_s_row() -> None:
    # "Formed 2 candidate causes, best first: C1, C2" is a list of rows the
    # document shows under those labels, and a reader follows each one there.
    # C3 has no row in this document, so it stays words.
    some_hypotheses = [a_hypothesis_weighed(summary="dont care", confidence=None,
                                            result="dont care", label=label)
                       for label in ("C1", "C2")]

    Scenario() \
        .given(
            some_postmortem := a_postmortem(
                hypotheses=some_hypotheses,
                timeline=[a_timed_entry(at=SOME_MOMENT, who="Investigator Agent",
                                        text="Formed 3 candidate causes, best first: C1, C2, C3",
                                        label="T1")])
        ) \
        .when(
            lambda: the_timeline(some_postmortem, the_page_of).rows[0].text
        ) \
        .then(
            the_answer_was(Line(runs=(
                Run(text="Formed 3 candidate causes, best first: ", role=Role.NARRATION),
                Run(text="C1", role=Role.CITATION, address="C1"),
                Run(text=", ", role=Role.NARRATION),
                Run(text="C2", role=Role.CITATION, address="C2"),
                Run(text=", C3", role=Role.NARRATION)))))


@pytest.mark.unit
def test_a_candidate_the_line_names_by_a_label_its_row_also_goes_by_cites_that_row() -> None:
    # C2 is one cause with C1, and shown on C1's row - which goes by both, so
    # the line forming them still leads a reader from each.
    Scenario() \
        .given(
            some_postmortem := a_postmortem(
                hypotheses=[a_hypothesis_weighed(summary="dont care", confidence=None,
                                                 result="dont care", label="C1", also=["C2"])],
                timeline=[a_timed_entry(at=SOME_MOMENT, who="Investigator Agent",
                                        text="Formed 2 candidate causes, best first: C1, C2",
                                        label="T1")])
        ) \
        .when(
            lambda: the_timeline(some_postmortem, the_page_of).rows[0].text
        ) \
        .then(
            the_answer_was(Line(runs=(
                Run(text="Formed 2 candidate causes, best first: ", role=Role.NARRATION),
                Run(text="C1", role=Role.CITATION, address="C1"),
                Run(text=", ", role=Role.NARRATION),
                Run(text="C2", role=Role.CITATION, address="C2")))))


@pytest.mark.unit
def test_a_revision_a_line_names_whole_is_said_short_and_leads_where_it_opens() -> None:
    # The record keeps a revision whole, and the document writes one short
    # wherever it names it - the prose, the changes read - so a line of the
    # timeline names it the same way, and a reader opens it from there.
    commit = f"{SOME_REPOSITORY_ADDRESS}/commit/{SOME_DEPLOYED_REVISION}"

    Scenario() \
        .given(
            some_postmortem := a_postmortem(
                changes_read=[a_deploy_read("P2")],
                timeline=[a_timed_entry(
                    at=SOME_MOMENT, who="Argus",
                    text=f"rolled [io-shop] back off revision [{SOME_DEPLOYED_REVISION}]",
                    label="T1")])
        ) \
        .when(
            lambda: the_timeline(some_postmortem, the_page_of).rows[0].text
        ) \
        .then(
            the_answer_was(Line(runs=(
                Run(text="rolled ", role=Role.NARRATION),
                Run(text="io-shop", role=Role.CODE),
                Run(text=" back off revision ", role=Role.NARRATION),
                Run(text=SOME_DEPLOYED_REVISION[:7], role=Role.LINK, address=commit)))))


@pytest.mark.unit
def test_a_name_a_line_of_the_walk_quotes_is_said_as_code() -> None:
    # The brackets mark a name off for a model reading the record, and a reader
    # of the document needs it marked off too - a count among them. The words
    # either side still cite the candidates they name.
    Scenario() \
        .given(
            some_postmortem := a_postmortem(
                hypotheses=[a_hypothesis_weighed(summary="dont care", confidence=None,
                                                 result="dont care", label="C1")],
                timeline=[a_timed_entry(at=SOME_MOMENT, who="Mitigator",
                                        text="Scaled [io-shop] to [6] replicas for C1",
                                        label="T1")])
        ) \
        .when(
            lambda: the_timeline(some_postmortem, the_page_of).rows[0].text
        ) \
        .then(
            the_answer_was(Line(runs=(
                Run(text="Scaled ", role=Role.NARRATION),
                Run(text="io-shop", role=Role.CODE),
                Run(text=" to ", role=Role.NARRATION),
                Run(text="6", role=Role.CODE),
                Run(text=" replicas for ", role=Role.NARRATION),
                Run(text="C1", role=Role.CITATION, address="C1")))))


@pytest.mark.unit
def test_a_revision_a_line_names_by_a_start_of_it_is_said_short_and_leads_where_it_opens() -> None:
    # The model names a revision by as much of it as it likes - eight
    # characters, often - and a candidate's line says it as the model wrote it.
    # Left so, one document names one revision two ways, and only one opens.
    commit = f"{SOME_REPOSITORY_ADDRESS}/commit/{SOME_DEPLOYED_REVISION}"

    Scenario() \
        .given(
            some_postmortem := a_postmortem(
                changes_read=[a_deploy_read("P2")],
                timeline=[a_timed_entry(
                    at=SOME_MOMENT, who="Investigator Agent",
                    text=f"Moving on to [{SOME_DEPLOYED_REVISION[:8]}] made every page slow",
                    label="T1")])
        ) \
        .when(
            lambda: the_timeline(some_postmortem, the_page_of).rows[0].text
        ) \
        .then(
            the_answer_was(Line(runs=(
                Run(text="Moving on to ", role=Role.NARRATION),
                Run(text=SOME_DEPLOYED_REVISION[:7], role=Role.LINK, address=commit),
                Run(text=" made every page slow", role=Role.NARRATION)))))


@pytest.mark.unit
def test_the_fix_a_line_names_by_its_address_is_said_as_the_document_names_it() -> None:
    # Everywhere else the document names the fix "PR #7", and writes its
    # address out once, where a reader of paper looks for addresses. A line
    # saying the address whole names one pull request two ways.
    some_fix = OpenedPullRequest(number=7, url="https://github.com/acme/shop/pull/7",
                                 branch="dont care")

    Scenario() \
        .given(
            some_postmortem := a_postmortem(
                pull_request=some_fix,
                timeline=[a_timed_entry(
                    at=SOME_MOMENT, who="Code-Fix Agent",
                    text=f"Proposed a fix as a draft pull request - {some_fix.url}",
                    label="T1")])
        ) \
        .when(
            lambda: the_timeline(some_postmortem, the_page_of).rows[0].text
        ) \
        .then(
            the_answer_was(Line(runs=(
                Run(text="Proposed a fix as a draft pull request - ", role=Role.NARRATION),
                Run(text="PR #7", role=Role.LINK, address=some_fix.url)))))


@pytest.mark.unit
def test_a_fix_the_document_does_not_carry_keeps_its_address() -> None:
    # A walk that went back to investigate can reach the code twice, and the
    # document carries the fix that stands. "PR #N" is a name only the row
    # giving its address defines, and the one superseded has no row - so its
    # address is the only way there.
    some_fix = OpenedPullRequest(number=7, url="https://github.com/acme/shop/pull/7",
                                 branch="dont care")
    some_superseded_fix = "https://github.com/acme/shop/pull/6"

    Scenario() \
        .given(
            some_postmortem := a_postmortem(
                pull_request=some_fix,
                timeline=[a_timed_entry(
                    at=SOME_MOMENT, who="Code-Fix Agent",
                    text=f"Proposed a fix as a draft pull request - {some_superseded_fix}",
                    label="T1")])
        ) \
        .when(
            lambda: the_timeline(some_postmortem, the_page_of).rows[0].text
        ) \
        .then(
            the_answer_was(Line(runs=(
                Run(text=f"Proposed a fix as a draft pull request - {some_superseded_fix}",
                    role=Role.NARRATION),))))


@pytest.mark.unit
def test_a_line_a_person_wrote_keeps_its_brackets() -> None:
    # The walk's brackets quote a name for the model and are said as code where
    # a line is shown; a person's are theirs.
    Scenario() \
        .given(
            some_postmortem := a_postmortem(timeline=[
                a_timed_entry(at=SOME_MOMENT, who="kuki", text="the [checkout] flag again?",
                              label="XW1", outside_the_walk=True)])
        ) \
        .when(
            lambda: the_timeline(some_postmortem, the_page_of).rows[0].text
        ) \
        .then(
            the_answer_was(Line(runs=(Run(text="the [checkout] flag again?",
                                          role=Role.NARRATION),))))


@pytest.mark.unit
def test_code_a_person_quotes_is_set_apart_and_their_brackets_kept() -> None:
    # Their backticks are Markdown, drawn as code wherever a line is shown -
    # the dashboard sets the same line's code apart - while their brackets are
    # theirs, and not Argus's way of quoting a name.
    Scenario() \
        .given(
            some_postmortem := a_postmortem(timeline=[
                a_timed_entry(at=SOME_MOMENT, who="kuki",
                              text="try `kubectl rollout undo` on [checkout]",
                              label="XW1", outside_the_walk=True)])
        ) \
        .when(
            lambda: the_timeline(some_postmortem, the_page_of).rows[0].text
        ) \
        .then(
            the_answer_was(Line(runs=(
                Run(text="try ", role=Role.NARRATION),
                Run(text="kubectl rollout undo", role=Role.CODE),
                Run(text=" on [checkout]", role=Role.NARRATION)))))


@pytest.mark.unit
def test_a_revision_a_person_wrote_is_said_as_they_wrote_it() -> None:
    # As the dashboard and the channel say it: a person's words are theirs,
    # a revision they wrote whole among them.
    Scenario() \
        .given(
            some_postmortem := a_postmortem(
                changes_read=[a_deploy_read("P2")],
                timeline=[a_timed_entry(at=SOME_MOMENT, who="kuki",
                                        text=f"was it {SOME_DEPLOYED_REVISION}?",
                                        label="XW1", outside_the_walk=True)])
        ) \
        .when(
            lambda: the_timeline(some_postmortem, the_page_of).rows[0].text
        ) \
        .then(
            the_answer_was(Line(runs=(Run(text=f"was it {SOME_DEPLOYED_REVISION}?",
                                          role=Role.NARRATION),))))


@pytest.mark.unit
def test_an_earlier_incident_a_line_names_leads_to_its_page() -> None:
    # Named by a whole id, which is no name to look up by hand. The walk page
    # leads there, and so does the document, by the full address a page read
    # away from the screen needs.
    the_earlier_incident = "3f2b1a09-0000-4000-8000-00000000000a"

    Scenario() \
        .given(
            some_postmortem := a_postmortem(timeline=[a_timed_entry(
                at=SOME_MOMENT, who="Argus",
                text=f"Found 1 earlier incident like this one in memory, the closest match "
                     f"being incident {the_earlier_incident}",
                names_incident=the_earlier_incident, label="T1")])
        ) \
        .when(
            lambda: the_timeline(some_postmortem, the_page_of).rows[0].text
        ) \
        .then(
            the_answer_was(Line(runs=(
                Run(text="Found 1 earlier incident like this one in memory, the closest match "
                         "being incident ", role=Role.NARRATION),
                Run(text=the_earlier_incident, role=Role.LINK,
                    address=the_page_of(the_earlier_incident))))))


@pytest.mark.unit
def test_a_line_a_person_wrote_leads_to_no_incident() -> None:
    # A person's words are shown as they wrote them, with nothing in them a
    # link - an incident id among them.
    the_earlier_incident = "3f2b1a09-0000-4000-8000-00000000000a"

    Scenario() \
        .given(
            some_postmortem := a_postmortem(timeline=[a_timed_entry(
                at=SOME_MOMENT, who="kuki", text=f"like {the_earlier_incident}?",
                names_incident=the_earlier_incident, label="XW1", outside_the_walk=True)])
        ) \
        .when(
            lambda: the_timeline(some_postmortem, the_page_of).rows[0].text
        ) \
        .then(
            the_answer_was(Line(runs=(Run(text=f"like {the_earlier_incident}?",
                                          role=Role.NARRATION),))))


@pytest.mark.unit
def test_the_date_is_said_where_the_day_changes_and_only_there() -> None:
    # A time of day alone reads in order within one day; an incident spanning
    # days would read as time running backwards.
    Scenario() \
        .given(
            some_postmortem := a_postmortem(timeline=[
                a_timed_entry(at=SOME_MOMENT, who=None, text="dont care"),
                a_timed_entry(at=SOME_MOMENT + timedelta(minutes=1), who=None, text="dont care"),
                a_timed_entry(at=SOME_MOMENT + timedelta(days=1), who=None, text="dont care")])
        ) \
        .when(
            lambda: tuple(row.at for row in the_timeline(some_postmortem, the_page_of).rows)
        ) \
        .then(
            the_answer_was(("Oct 11 14:03", "14:04", "Oct 12 14:03")))


@pytest.mark.unit
def test_a_line_on_a_second_says_its_time_to_that_second() -> None:
    # Every instant to the minute, and to the second only where it has one: the
    # column said "19:07:00" of the instant the head and the chain say "19:07".
    Scenario() \
        .given(
            some_postmortem := a_postmortem(timeline=[
                a_timed_entry(at=SOME_MOMENT + timedelta(seconds=7), who=None,
                              text="dont care")])
        ) \
        .when(
            lambda: tuple(row.at for row in the_timeline(some_postmortem, the_page_of).rows)
        ) \
        .then(
            the_answer_was(("Oct 11 14:03:07",)))


@pytest.mark.unit
def test_a_line_without_a_marker_or_a_speaker_carries_neither() -> None:
    Scenario() \
        .given(
            some_postmortem := a_postmortem(timeline=[
                a_timed_entry(at=SOME_MOMENT, who=None, text="dont care")])
        ) \
        .when(
            lambda: (the_timeline(some_postmortem, the_page_of).rows[0].marker,
                     the_timeline(some_postmortem, the_page_of).rows[0].who)
        ) \
        .then(
            the_answer_was((None, None)))


@pytest.mark.unit
def test_the_timeline_says_its_zone_once() -> None:
    Scenario() \
        .given(
            dont_care_postmortem := a_postmortem()
        ) \
        .when(
            lambda: the_timeline(dont_care_postmortem, the_page_of).zone
        ) \
        .then(
            the_answer_was("(UTC)"))


@pytest.mark.unit
def test_no_timeline_says_none_was_recorded() -> None:
    Scenario() \
        .given(
            some_postmortem := a_postmortem(timeline=[])
        ) \
        .when(
            lambda: the_timeline(some_postmortem, the_page_of).absent
        ) \
        .then(
            the_answer_was("No timeline was recorded."))
