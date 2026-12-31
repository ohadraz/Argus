"""The whole postmortem as a reader reads it: its title, its head, and every
section under its heading, in Google's order.

Each section's words are tested where they are worked out; these check what
only the whole has - which sections there are, in what order, and that what is
read off the record reaches every part that says it.
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

import pytest
from argus_testkit import Assertion, Scenario, all_of, the_answer_was
from core import new_id
from core.models import AlarmClaim, Alert, IncidentStatus
from incident_events import StatusChanged
from postmortem_contract import (
    ActionItem,
    ActionItemStatus,
    ActionItemType,
    ChainStep,
    ImpactExtent,
    LogsInTheGap,
    PostmortemLead,
    TimelineEntry,
    TimelineMarker,
)
from postmortem_rendering.lines import Line, Role, Run
from postmortem_rendering.rendering import RenderedPostmortem, render
from postmortem_rendering.section_keys import SectionKey

from postmortem_rendering_test.framework.builders import (
    DONT_CARE_MOMENT,
    SOME_DEPLOYED_REVISION,
    a_change_read,
    a_deploy_read,
    a_marker,
    a_person_resolved_it,
    a_postmortem,
    an_alert,
    the_page_of,
)
from postmortem_rendering_test.framework.sections import (
    a_chain_step,
    a_detection,
    a_hypothesis_weighed,
    a_timed_entry,
    an_action_step,
    an_impact,
    some_evidence,
)

SOME_MOMENT = datetime(2026, 10, 11, 14, 3, 7, tzinfo=UTC)

EVERY_HEADING = ("Summary", "Impact", "Root cause and contributing factors",
                 "Hypotheses considered", "Trigger", "Resolution", "Detection", "Action items",
                 "Lessons learned", "Timeline", "What people told Argus", "Response effort",
                 "Supporting information", "Review checklist")


@pytest.mark.unit
def test_an_incident_people_wrote_in_has_every_section_in_google_s_order() -> None:
    Scenario() \
        .given(
            some_postmortem := a_postmortem(leads=[_a_lead()])
        ) \
        .when(
            lambda: tuple(render(some_postmortem, an_alert(), [], the_page_of).headings.values())
        ) \
        .then(
            the_answer_was(EVERY_HEADING))


@pytest.mark.unit
def test_an_incident_nobody_wrote_in_has_no_section_for_what_people_said() -> None:
    # Every other section with nothing in it says so; this one has nothing to
    # answer, and a heading over nothing would read as an answer lost.
    Scenario() \
        .given(
            some_postmortem := a_postmortem(leads=[])
        ) \
        .when(
            lambda: tuple(render(some_postmortem, an_alert(), [], the_page_of).headings.values())
        ) \
        .then(
            the_answer_was(tuple(heading for heading in EVERY_HEADING
                                 if heading != "What people told Argus")))


@pytest.mark.unit
def test_every_section_is_named_by_its_key_in_the_keys_own_order() -> None:
    # The key is what every destination names a section by - the page, the
    # PDF, the text - so the sections are the keys, in the order they are
    # declared, and a key no section answers to is one no destination prints.
    Scenario() \
        .given(
            some_postmortem := a_postmortem(leads=[_a_lead()])
        ) \
        .when(
            lambda: list(render(some_postmortem, an_alert(), [], the_page_of).headings)
        ) \
        .then(
            the_answer_was(list(SectionKey)))


@pytest.mark.unit
def test_the_summary_is_the_model_s_prose() -> None:
    Scenario() \
        .given(
            some_postmortem := a_postmortem(executive_summary="Account pages failed, per C1.")
        ) \
        .when(
            lambda: render(some_postmortem, an_alert(), [], the_page_of).summary
        ) \
        .then(
            the_answer_was(Line(runs=(Run(text="Account pages failed, per C1.",
                                          role=Role.PROSE),))))


@pytest.mark.unit
def test_a_name_the_summary_quotes_is_said_as_code() -> None:
    # The summary carries a candidate's result in the walk's own words - a
    # tier's reason among them - and says a name in it as the timeline does.
    Scenario() \
        .given(
            some_postmortem := a_postmortem(
                executive_summary="Argus did not test C3: [io-shop] has no revision.")
        ) \
        .when(
            lambda: render(some_postmortem, an_alert(), [], the_page_of).summary
        ) \
        .then(
            the_answer_was(Line(runs=(Run(text="Argus did not test C3: `io-shop` has no revision.",
                                          role=Role.PROSE),))))


@pytest.mark.unit
def test_a_revision_the_summary_quotes_is_said_short_and_bare() -> None:
    # Shortened before its brackets go, as every shown line does: a revision
    # quoted whole is a link to its commit, and a link inside code is drawn
    # nowhere.
    Scenario() \
        .given(
            some_postmortem := a_postmortem(
                changes_read=[a_deploy_read("P2")],
                executive_summary=f"Argus rolled [io-shop] back off [{SOME_DEPLOYED_REVISION}].")
        ) \
        .when(
            lambda: render(some_postmortem, an_alert(), [], the_page_of).summary
        ) \
        .then(
            the_answer_was(Line(runs=(
                Run(text=f"Argus rolled `io-shop` back off {SOME_DEPLOYED_REVISION[:7]}.",
                    role=Role.PROSE),))))


@pytest.mark.unit
def test_a_document_with_no_summary_says_none_was_written() -> None:
    Scenario() \
        .given(
            some_postmortem := a_postmortem(executive_summary=None)
        ) \
        .when(
            lambda: render(some_postmortem, an_alert(), [], the_page_of).summary_absent
        ) \
        .then(
            the_answer_was("No summary was written."))


@pytest.mark.unit
def test_below_the_head_a_moment_of_the_incident_s_day_says_its_time_alone() -> None:
    # The head says the day once. Detection and Trigger said every moment of
    # that same day with its date again, which the write-up had stopped doing.
    # Each to the second, as the write-up's figures say it: cut to its minute,
    # "fired at 14:05 UTC, 2 minutes 40 seconds later" reads a minute out.
    Scenario() \
        .given(
            some_postmortem := a_postmortem(
                detection=a_detection(alerted_at=SOME_MOMENT + timedelta(minutes=2, seconds=40),
                                      rule="dont care", onset_at=SOME_MOMENT,
                                      gap=timedelta(minutes=2, seconds=40)),
                timeline=[a_marker(TimelineMarker.IMPACT_BEGINS, SOME_MOMENT)])
        ) \
        .when(
            lambda: render(some_postmortem, an_alert("HighErrorRate", "io-shop"), [],
                           the_page_of)
        ) \
        .then(
            all_of(
                _the_detection_reads("The incident on io-shop began at 14:03:07 UTC. "
                                     "HighErrorRate fired at 14:05:47 UTC, 2 minutes 40 "
                                     "seconds later."),
                _the_head_s_date_reads("Oct 11, 2026, 14:03:07 UTC, not seen back to normal")
            )
        )


@pytest.mark.unit
def test_where_the_logs_were_read_up_to_is_said_by_its_time_on_the_incident_s_day() -> None:
    # As every moment below the head is: the head says the day once.
    Scenario() \
        .given(
            some_postmortem := a_postmortem(
                impact=an_impact(duration=timedelta(minutes=40),
                                 extent=ImpactExtent.METRICS_MISSING, peak_error_rate=None,
                                 logs_in_the_gap=LogsInTheGap(
                                     read=True, labels=[], reach_until=None,
                                     read_until=SOME_MOMENT + timedelta(minutes=9),
                                     read_until_the_alert=False)),
                timeline=[a_marker(TimelineMarker.IMPACT_BEGINS, SOME_MOMENT)])
        ) \
        .when(
            lambda: render(some_postmortem, an_alert("HighErrorRate", "io-shop"), [],
                           the_page_of)
        ) \
        .then(
            _the_logs_in_the_gap_read("No log line read reaches into the stretch the metrics "
                                      "missed. The logs were read up to 14:12:07 UTC.")
        )


@pytest.mark.unit
def test_the_document_is_titled_and_names_its_incident() -> None:
    Scenario() \
        .given(
            some_postmortem := a_postmortem(symptom=None)
        ) \
        .when(
            lambda: render(some_postmortem, an_alert("HighErrorRate", "io-shop"), [], the_page_of)
        ) \
        .then(all_of(
            _it_is_about(some_postmortem.incident_id),
            _it_is_titled("HighErrorRate on io-shop")))


@pytest.mark.unit
def test_a_person_s_resolution_on_the_record_reaches_the_head_and_the_resolution() -> None:
    # Read off the events each time the document is shown: one written before
    # the person reported the incident over is not rewritten.
    Scenario() \
        .given(
            some_events := [a_person_resolved_it("Kuki Buki")]
        ) \
        .when(
            lambda: render(a_postmortem(), an_alert(), some_events, the_page_of)
        ) \
        .then(
            _it_was_ended_everywhere_by("Kuki Buki"))


@pytest.mark.unit
def test_argus_s_escalation_on_the_record_reaches_the_head() -> None:
    # Read off the events, as a person's resolution is.
    Scenario() \
        .given(
            some_events := [StatusChanged(incident_id=new_id(), at=DONT_CARE_MOMENT,
                                          to_status=IncidentStatus.ESCALATED, detail=None,
                                          reported=None)]
        ) \
        .when(
            lambda: render(a_postmortem(resolution=[]), an_alert(), some_events,
                           the_page_of).head.ended_by_whom
        ) \
        .then(
            the_answer_was("Argus"))


@pytest.mark.unit
def test_the_incident_s_address_is_what_the_document_links_it_by() -> None:
    # Its own page, of all the pages `the_page_of` can give: a document read
    # away from the screen it came from leads back to this incident.
    Scenario() \
        .given(
            some_postmortem := a_postmortem()
        ) \
        .when(
            lambda: render(some_postmortem, an_alert(), [], the_page_of).supporting.links[0].said
        ) \
        .then(
            the_answer_was(f"The incident's walk: {the_page_of(some_postmortem.incident_id)}"))


@pytest.mark.unit
def test_the_labels_prose_may_cite_are_those_of_the_rows_the_document_has() -> None:
    # A hypothesis, a step taken, an action item, a labelled line of the
    # timeline, a change and a log message read, a file as it ran, and a lead
    # each have a row to lead to; an unlabelled line has no name.
    Scenario() \
        .given(
            some_postmortem := a_postmortem(
                hypotheses=[a_hypothesis_weighed(summary="dont care", confidence=None,
                                                 result="dont care", label="C1")],
                resolution=[an_action_step(at=DONT_CARE_MOMENT, action="dont care",
                                           by="dont care", has_a_way_back=True,
                                           outcome="dont care", label="M1")],
                action_items=[ActionItem(number="AI-1", text="dont care",
                                         type=ActionItemType.PROCESS, owner=None,
                                         tracking=None, status=ActionItemStatus.OPEN)],
                timeline=[a_timed_entry(at=DONT_CARE_MOMENT, who=None, text="dont care",
                                        label="T1"),
                          a_timed_entry(at=DONT_CARE_MOMENT, who=None, text="dont care")],
                changes_read=[a_change_read("P1")],
                log_messages_read=[some_evidence(label="G3fa2", text="dont care")],
                as_it_ran_read=[some_evidence(label="S1", text="dont care")],
                cause_measured=[some_evidence(label="R1", text="dont care")],
                leads=[_a_lead()])
        ) \
        .when(
            lambda: render(some_postmortem, an_alert(), [], the_page_of).labels
        ) \
        .then(
            the_answer_was(frozenset({"C1", "M1", "AI-1", "T1", "P1", "G3fa2", "S1", "R1",
                                      "L1"})))


@pytest.mark.unit
def test_every_label_a_row_goes_by_may_be_cited() -> None:
    # A row standing for two candidates goes by both labels, and prose citing
    # the second has the row to lead to.
    Scenario() \
        .given(
            some_postmortem := a_postmortem(
                hypotheses=[a_hypothesis_weighed(summary="dont care", confidence=None,
                                                 result="dont care", label="C1", also=["C2"])])
        ) \
        .when(
            lambda: render(some_postmortem, an_alert(), [], the_page_of).labels
        ) \
        .then(
            the_answer_was(frozenset({"C1", "C2"})))


@pytest.mark.unit
def test_a_cited_line_of_the_timeline_reads_as_its_row() -> None:
    # Its time as the timeline says it, who said it, and the line as the
    # timeline says it - a name the narration quotes said as code, its
    # brackets gone.
    Scenario() \
        .given(
            some_postmortem := a_postmortem(
                timeline=[a_timed_entry(at=SOME_MOMENT, who="Investigator Agent",
                                        text="Placed the start [here]", label="T1")],
                causal_chain=_a_step_citing("T1"))
        ) \
        .when(
            lambda: render(some_postmortem, an_alert(), [], the_page_of)
        ) \
        .then(
            _the_first_step_rests_on(
                "T1 Oct 11 14:03:07 Investigator Agent: Placed the start here"))


@pytest.mark.unit
def test_a_line_saying_only_an_agent_was_called_in_is_left_out_and_the_rest_counted_again(
) -> None:
    # The line after it - the agent at work - says it already. Left out of the
    # postmortem alone, and its labels counted again only as the page says
    # them: the record keeps every line under the label the model cited it by.
    Scenario() \
        .given(
            some_postmortem := a_postmortem(timeline=[
                a_timed_entry(at=SOME_MOMENT, who="Argus", text="THE FIRST", label="T1"),
                a_timed_entry(at=SOME_MOMENT, who="Argus", text="Called in the Mitigator",
                              label="T2", an_agent_called_in=True),
                a_timed_entry(at=SOME_MOMENT, who="Mitigator", text="THE THIRD",
                              label="T3")],
                causal_chain=_a_step_citing("T3"))
        ) \
        .when(
            lambda: render(some_postmortem, an_alert(), [], the_page_of)
        ) \
        .then(all_of(
            _the_timeline_reads(("T1", "THE FIRST"), ("T2", "THE THIRD")),
            _the_first_step_rests_on("T2 14:03:07 Mitigator: THE THIRD"),
            _it_cites_as("T2")
        ))


@pytest.mark.unit
def test_a_line_saying_only_an_agent_was_called_in_is_kept_where_something_cites_it() -> None:
    # A citation of a line the page does not show leads nowhere.
    Scenario() \
        .given(
            some_postmortem := a_postmortem(timeline=[
                a_timed_entry(at=SOME_MOMENT, who="Argus", text="Called in the Mitigator",
                              label="T1", an_agent_called_in=True),
                a_timed_entry(at=SOME_MOMENT, who="Mitigator", text="THE SECOND",
                              label="T2")],
                causal_chain=_a_step_citing("T1"))
        ) \
        .when(
            lambda: render(some_postmortem, an_alert(), [], the_page_of)
        ) \
        .then(
            _the_timeline_reads(("T1", "Called in the Mitigator"), ("T2", "THE SECOND"))
        )


@pytest.mark.unit
def test_the_day_a_line_left_out_would_have_said_is_said_by_the_line_after_it() -> None:
    # The first line past midnight is the one that says the day. With it gone and nothing
    # said in its place, the account reads as running backwards.
    Scenario() \
        .given(
            some_postmortem := a_postmortem(timeline=_a_timeline_past_midnight())
        ) \
        .when(
            lambda: render(some_postmortem, an_alert(), [], the_page_of)
        ) \
        .then(
            _the_timeline_is_dated("Oct 11 23:58", "Oct 12 00:06")
        )


@pytest.mark.unit
def test_a_line_kept_because_it_is_cited_says_the_day_it_is_the_first_of() -> None:
    Scenario() \
        .given(
            some_postmortem := a_postmortem(timeline=_a_timeline_past_midnight(),
                                            causal_chain=_a_step_citing("T2"))
        ) \
        .when(
            lambda: render(some_postmortem, an_alert(), [], the_page_of)
        ) \
        .then(
            _the_timeline_is_dated("Oct 11 23:58", "Oct 12 00:01", "00:06")
        )


@pytest.mark.unit
def test_a_line_the_model_s_prose_names_after_one_left_out_is_named_by_its_new_label() -> None:
    # Prose is cut into citations only once it is shown, against the labels
    # the page has: left as it was, "(T3)" led to whatever row the page now
    # counts third. Quoted as code, it is the code's text, and left alone.
    Scenario() \
        .given(
            some_postmortem := a_postmortem(
                timeline=[
                    a_timed_entry(at=SOME_MOMENT, who="Argus", text="dont care", label="T1"),
                    a_timed_entry(at=SOME_MOMENT, who="Argus",
                                  text="Called in the Mitigator", label="T2",
                                  an_agent_called_in=True),
                    a_timed_entry(at=SOME_MOMENT, who="Mitigator", text="dont care",
                                  label="T3")],
                causal_chain=[a_chain_step(text="The rollback was confirmed (T3), not `T3`.",
                                           cites=[])])
        ) \
        .when(
            lambda: render(some_postmortem, an_alert(), [], the_page_of)
        ) \
        .then(
            _the_first_step_reads("The rollback was confirmed (T2), not `T3`.")
        )


@pytest.mark.unit
def test_a_line_saying_only_an_agent_was_called_in_is_kept_where_the_prose_names_it() -> None:
    Scenario() \
        .given(
            some_postmortem := a_postmortem(
                timeline=[
                    a_timed_entry(at=SOME_MOMENT, who="Argus",
                                  text="Called in the Mitigator", label="T1",
                                  an_agent_called_in=True),
                    a_timed_entry(at=SOME_MOMENT, who="Mitigator", text="THE SECOND",
                                  label="T2")],
                causal_chain=[a_chain_step(text="It was called in (T1).", cites=[])])
        ) \
        .when(
            lambda: render(some_postmortem, an_alert(), [], the_page_of)
        ) \
        .then(
            _the_timeline_reads(("T1", "Called in the Mitigator"), ("T2", "THE SECOND"))
        )


@pytest.mark.unit
def test_a_line_outside_the_walk_is_counted_again_apart_from_the_walk_s() -> None:
    # A person's line goes by XW, counted apart, as the record labels it.
    Scenario() \
        .given(
            some_postmortem := a_postmortem(timeline=[
                a_timed_entry(at=SOME_MOMENT, who="Argus", text="Called in the Mitigator",
                              label="T1", an_agent_called_in=True),
                a_timed_entry(at=SOME_MOMENT, who="kuki", text="THE PERSON'S", label="XW1",
                              outside_the_walk=True),
                a_timed_entry(at=SOME_MOMENT, who="Mitigator", text="THE WALK'S",
                              label="T2")])
        ) \
        .when(
            lambda: render(some_postmortem, an_alert(), [], the_page_of)
        ) \
        .then(
            _the_timeline_reads(("XW1", "THE PERSON'S"), ("T1", "THE WALK'S"))
        )


@pytest.mark.unit
def test_a_cited_line_of_the_timeline_nobody_is_named_for_reads_as_its_row() -> None:
    Scenario() \
        .given(
            some_postmortem := a_postmortem(
                timeline=[a_timed_entry(at=SOME_MOMENT, who=None, text="The flag went on",
                                        label="T1")],
                causal_chain=_a_step_citing("T1"))
        ) \
        .when(
            lambda: render(some_postmortem, an_alert(), [], the_page_of)
        ) \
        .then(
            _the_first_step_rests_on("T1 Oct 11 14:03:07 The flag went on"))


@pytest.mark.unit
def test_a_cited_step_taken_reads_as_its_row() -> None:
    Scenario() \
        .given(
            some_postmortem := a_postmortem(
                resolution=[an_action_step(at=SOME_MOMENT, action="Turned the flag off",
                                           by="dont care", has_a_way_back=True,
                                           outcome="recovered", label="M1")],
                causal_chain=_a_step_citing("M1"))
        ) \
        .when(
            lambda: render(some_postmortem, an_alert(), [], the_page_of)
        ) \
        .then(
            _the_first_step_rests_on("M1 14:03:07 Turned the flag off: recovered"))


@pytest.mark.unit
@pytest.mark.parametrize(("after", "label", "rests_on"), [
    (timedelta(0), "T1", "T1 14:04:07 The flag went on"),
    (timedelta(days=7), "T1", "T1 Oct 18 14:04:07 The flag went on"),
    (timedelta(days=7), "M1", "M1 Oct 18 14:03:07 Turned the flag off: recovered")
], ids=["a-line-on-the-head-s-day", "a-line-a-week-on", "a-step-a-week-on"])
def test_a_cited_row_says_its_day_where_it_is_not_the_head_s(after: timedelta, label: str,
                                                             rests_on: str) -> None:
    # Cited away from the rows above it, a time alone reads as the head's day:
    # a response a week on read as the morning the incident began. The cited
    # line follows another of its own day, so its row says its time alone.
    Scenario() \
        .given(
            some_postmortem := a_postmortem(
                timeline=[a_marker(TimelineMarker.IMPACT_BEGINS, SOME_MOMENT),
                          a_timed_entry(at=SOME_MOMENT + after, who=None, text="dont care"),
                          a_timed_entry(at=SOME_MOMENT + after + timedelta(minutes=1),
                                        who=None, text="The flag went on", label="T1")],
                resolution=[an_action_step(at=SOME_MOMENT + after, action="Turned the flag off",
                                           by="dont care", has_a_way_back=True,
                                           outcome="recovered", label="M1")],
                causal_chain=_a_step_citing(label))
        ) \
        .when(
            lambda: render(some_postmortem, an_alert(), [], the_page_of)
        ) \
        .then(
            _the_first_step_rests_on(rests_on))


@pytest.mark.unit
def test_a_cited_candidate_reads_as_its_row_under_whichever_label_it_goes_by() -> None:
    # Two candidates shown as one row: the second's label leads to that row,
    # and reads as it.
    Scenario() \
        .given(
            some_postmortem := a_postmortem(
                hypotheses=[a_hypothesis_weighed(summary="A flag change", confidence=None,
                                                 result="confirmed", label="C1", also=["C2"])],
                causal_chain=_a_step_citing("C1", "C2"))
        ) \
        .when(
            lambda: render(some_postmortem, an_alert(), [], the_page_of)
        ) \
        .then(
            _the_first_step_rests_on("C1 A flag change - confirmed",
                                     "C2 A flag change - confirmed"))


@pytest.mark.unit
def test_a_cited_candidate_quoting_code_reads_as_its_row_without_the_backticks() -> None:
    # A step's evidence is said as the row it cites, and the candidate's row
    # printed its backticks there too.
    Scenario() \
        .given(
            some_postmortem := a_postmortem(
                hypotheses=[a_hypothesis_weighed(summary="Ports are named `<protocol>`.",
                                                 confidence=None, result="confirmed",
                                                 label="C1")],
                causal_chain=_a_step_citing("C1"))
        ) \
        .when(
            lambda: render(some_postmortem, an_alert(), [], the_page_of)
        ) \
        .then(
            _the_first_step_rests_on("C1 Ports are named <protocol>. - confirmed"))


@pytest.mark.unit
def test_a_cited_candidate_whose_result_quotes_a_name_reads_as_its_row() -> None:
    # The row's result says the name as code, and so does the line a citation
    # of the row shows.
    Scenario() \
        .given(
            some_postmortem := a_postmortem(
                hypotheses=[a_hypothesis_weighed(summary="A rollback", confidence=None,
                                                 result="action not taken: [io-shop] is new",
                                                 label="C1")],
                causal_chain=_a_step_citing("C1"))
        ) \
        .when(
            lambda: render(some_postmortem, an_alert(), [], the_page_of)
        ) \
        .then(
            _the_first_step_rests_on("C1 A rollback - action not taken: io-shop is new"))


@pytest.mark.unit
def test_a_cited_change_log_message_lead_and_action_item_read_as_their_rows() -> None:
    Scenario() \
        .given(
            some_postmortem := a_postmortem(
                changes_read=[a_change_read("P1", summary="A deploy switched the model.")],
                log_messages_read=[some_evidence(label="G3fa2", text="ERROR divide by zero")],
                leads=[_a_lead()],
                action_items=[ActionItem(number="AI-1", text="Guard the divisor.",
                                         type=ActionItemType.PREVENT, owner=None,
                                         tracking=None, status=ActionItemStatus.OPEN)],
                causal_chain=_a_step_citing("P1", "G3fa2", "L1", "AI-1"))
        ) \
        .when(
            lambda: render(some_postmortem, an_alert(), [], the_page_of)
        ) \
        .then(
            _the_first_step_rests_on(
                "P1 Oct 11, 2026, 14:00 UTC flag toggle dont-care by someone unnamed: "
                "A deploy switched the model.",
                "G3fa2 ERROR divide by zero",
                "L1 dont care - dont care, Oct 11, 2026, 14:06 UTC",
                "AI-1 Guard the divisor."))


@pytest.mark.unit
def test_a_cited_diff_is_named_by_its_first_line() -> None:
    # The row is the whole diff, which the label leads to.
    Scenario() \
        .given(
            some_postmortem := a_postmortem(
                deployment_changes_read=[some_evidence(
                    label="D1", text="Deployment of revision x.\n  +  key: value")],
                causal_chain=_a_step_citing("D1"))
        ) \
        .when(
            lambda: render(some_postmortem, an_alert(), [], the_page_of)
        ) \
        .then(
            _the_first_step_rests_on("D1 Deployment of revision x."))


@pytest.mark.unit
def test_a_cited_file_as_it_ran_is_named_by_its_path_at_the_revision() -> None:
    # The row is the whole file, which the label leads to.
    Scenario() \
        .given(
            some_postmortem := a_postmortem(
                as_it_ran_read=[some_evidence(label="S1",
                                              text="deploy/scrape.yaml at 53f02e9\n"
                                                   "selector:\n  port: metrics\n")],
                causal_chain=_a_step_citing("S1"))
        ) \
        .when(
            lambda: render(some_postmortem, an_alert(), [], the_page_of)
        ) \
        .then(
            _the_first_step_rests_on("S1 deploy/scrape.yaml at 53f02e9"))


@pytest.mark.unit
def test_a_cited_measurement_of_the_confirmed_cause_is_named_by_its_row() -> None:
    # One measured series and its levels - short enough to say whole.
    Scenario() \
        .given(
            some_postmortem := a_postmortem(
                cause_measured=[some_evidence(
                    label="R1",
                    text="Requests a minute: 1200 before it began, 4200 on average while it "
                         "was broken, 5400 at its highest.")],
                causal_chain=_a_step_citing("R1"))
        ) \
        .when(
            lambda: render(some_postmortem, an_alert(), [], the_page_of)
        ) \
        .then(
            _the_first_step_rests_on("R1 Requests a minute: 1200 before it began, 4200 on "
                                     "average while it was broken, 5400 at its highest."))


@pytest.mark.unit
def test_a_cited_use_outside_the_patch_is_named_by_its_row() -> None:
    # One line of code and what it does - short enough to say whole.
    Scenario() \
        .given(
            some_postmortem := a_postmortem(
                uses_outside_read=[some_evidence(
                    label="U1",
                    text="total_this_month_cents at src/io_shop/spend_reconciliation.py:109, "
                         "in reconcile_monthly_totals: compares it with "
                         "_bought_this_month(account)")],
                causal_chain=_a_step_citing("U1"))
        ) \
        .when(
            lambda: render(some_postmortem, an_alert(), [], the_page_of)
        ) \
        .then(
            _the_first_step_rests_on("U1 total_this_month_cents at "
                                     "src/io_shop/spend_reconciliation.py:109, in "
                                     "reconcile_monthly_totals: compares it with "
                                     "_bought_this_month(account)"))


@pytest.mark.unit
def test_what_code_fix_read_is_named_by_its_heading_when_cited() -> None:
    # The row can run to pages, which the label leads to.
    Scenario() \
        .given(
            some_postmortem := a_postmortem(
                code_read=[some_evidence(label="F1", text="The categoriser does not lowercase.")],
                causal_chain=_a_step_citing("F1"))
        ) \
        .when(
            lambda: render(some_postmortem, an_alert(), [], the_page_of)
        ) \
        .then(
            _the_first_step_rests_on(
                "F1 What Code-Fix read in the source - nothing ran to check it"))


@pytest.mark.unit
def test_what_the_alert_said_may_be_cited_and_reads_as_its_row() -> None:
    # The one label the chain could cite that led nowhere.
    Scenario() \
        .given(
            some_postmortem := a_postmortem(
                detection=a_detection(alerted_at=SOME_MOMENT, rule="dont care", onset_at=None,
                                      gap=None,
                                      said=some_evidence(label="AL1", text="240 totals are off")),
                causal_chain=_a_step_citing("AL1"))
        ) \
        .when(
            lambda: render(some_postmortem, an_alert(), [], the_page_of)
        ) \
        .then(all_of(
            _it_may_cite("AL1"),
            _the_first_step_rests_on("AL1 240 totals are off")))


@pytest.mark.unit
def test_an_alert_s_own_finding_said_under_impact_is_cited_by_its_label_alone() -> None:
    # Its row moved to Impact, which says it whole; a citation of it still
    # leads there, and says it nowhere else.
    Scenario() \
        .given(
            some_postmortem := a_postmortem(
                detection=a_detection(alerted_at=SOME_MOMENT, rule="dont care", onset_at=None,
                                      gap=None,
                                      said=some_evidence(label="AL1", text="240 totals are off")),
                causal_chain=_a_step_citing("AL1"))
        ) \
        .when(
            lambda: render(some_postmortem,
                           Alert(alert_name="dont care", service="dont care",
                                 summary="240 totals are off",
                                 claim=AlarmClaim.ITS_OWN_FINDING),
                           [], the_page_of)
        ) \
        .then(all_of(
            _it_may_cite("AL1"),
            _the_first_step_rests_on("AL1")))


def _it_may_cite(label: str) -> Assertion[RenderedPostmortem]:
    def assertion(rendered: RenderedPostmortem) -> bool:
        if label not in rendered.labels:
            raise AssertionError(f"Expected [{label}] among the labels the prose may cite, "
                                 f"got {sorted(rendered.labels)}.")

        return True

    return assertion


def _a_lead() -> PostmortemLead:
    return PostmortemLead(label="L1", person_id="dont care", person_name="dont care",
                          text="dont care", written_at=datetime(2026, 10, 11, 14, 6, tzinfo=UTC),
                          weighing=None, effect=None)


def _a_step_citing(*labels: str) -> list[ChainStep]:
    """A chain of one step, citing each label in words that are not its row's."""
    return [a_chain_step(text="dont care",
                         cites=[some_evidence(label=label, text="as briefed") for label in labels])]


def _the_first_step_rests_on(*expected: str) -> Assertion[RenderedPostmortem]:
    def assertion(rendered: RenderedPostmortem) -> bool:
        said = tuple(cited.said for cited in rendered.cause.chain[0].evidence)

        if said != expected:
            raise AssertionError(f"Expected the first step to rest on {expected}, "
                                 f"got {said}.")

        return True

    return assertion


def _the_timeline_reads(*expected: tuple[str, str]) -> Assertion[RenderedPostmortem]:
    """The timeline's labelled rows, each by its label and its words."""
    def assertion(rendered: RenderedPostmortem) -> bool:
        read = tuple((row.label, row.text.said) for row in rendered.timeline.rows if row.label)

        if read != expected:
            raise AssertionError(f"Expected the timeline to read {expected}, got {read}.")

        return True

    return assertion


def _a_timeline_past_midnight() -> list[TimelineEntry]:
    """A line before midnight and two after it, the first of which says only that an
    agent was called in."""
    return [
        a_timed_entry(at=datetime(2026, 10, 11, 23, 58, tzinfo=UTC), who="Argus",
                      text="THE LAST OF THE DAY", label="T1"),
        a_timed_entry(at=datetime(2026, 10, 12, 0, 1, tzinfo=UTC), who="Argus",
                      text="Called in the Mitigator", label="T2", an_agent_called_in=True),
        a_timed_entry(at=datetime(2026, 10, 12, 0, 6, tzinfo=UTC), who="Mitigator",
                      text="THE AGENT AT WORK", label="T3")
    ]


def _the_timeline_is_dated(*expected: str) -> Assertion[RenderedPostmortem]:
    """When each row of the timeline says it was."""
    def assertion(rendered: RenderedPostmortem) -> bool:
        said = tuple(row.at for row in rendered.timeline.rows)

        if said != expected:
            raise AssertionError(f"Expected the timeline to be dated {expected}, got {said}.")

        return True

    return assertion


def _the_first_step_reads(expected: str) -> Assertion[RenderedPostmortem]:
    def assertion(rendered: RenderedPostmortem) -> bool:
        said = rendered.cause.chain[0].claim.said

        if said != expected:
            raise AssertionError(f"Expected the first step to read [{expected}], got [{said}].")

        return True

    return assertion


def _it_cites_as(expected: str) -> Assertion[RenderedPostmortem]:
    """The first step's citation of its row, by the label the page says it by."""
    def assertion(rendered: RenderedPostmortem) -> bool:
        cited = [(run.text, run.address) for line in rendered.cause.chain[0].evidence
                 for run in line.runs if run.role is Role.CITATION]

        if cited != [(expected, expected)]:
            raise AssertionError(f"Expected the first step to cite [{expected}], got {cited}.")

        return True

    return assertion


def _it_is_about(expected: str) -> Assertion[RenderedPostmortem]:
    def assertion(rendered: RenderedPostmortem) -> bool:
        if rendered.incident_id != expected:
            raise AssertionError(f"Expected the document about incident [{expected}], "
                                 f"got [{rendered.incident_id}].")

        return True

    return assertion


def _it_is_titled(expected: str) -> Assertion[RenderedPostmortem]:
    def assertion(rendered: RenderedPostmortem) -> bool:
        if rendered.title.said != expected:
            raise AssertionError(f"Expected the document titled [{expected}], "
                                 f"got [{rendered.title.said}].")

        return True

    return assertion


def _it_was_ended_everywhere_by(expected: str) -> Assertion[RenderedPostmortem]:
    def assertion(rendered: RenderedPostmortem) -> bool:
        said = (rendered.head.ended_by_whom, rendered.actions_taken.resolved_by)

        if said != (expected, expected):
            raise AssertionError(f"Expected the head and the resolution both to name "
                                 f"[{expected}], got {said}.")

        return True

    return assertion


def _the_detection_reads(expected: str) -> Assertion[RenderedPostmortem]:
    def assertion(rendered: RenderedPostmortem) -> bool:
        line = rendered.detection.line
        said = line.said if line is not None else None
        if said != expected:
            raise AssertionError(f"Expected Detection to read [{expected}], got [{said}].")

        return True

    return assertion


def _the_head_s_date_reads(expected: str) -> Assertion[RenderedPostmortem]:
    def assertion(rendered: RenderedPostmortem) -> bool:
        said = rendered.head.date.said
        if said != expected:
            raise AssertionError(f"Expected the head's date to read [{expected}], got [{said}].")

        return True

    return assertion


def _the_logs_in_the_gap_read(expected: str) -> Assertion[RenderedPostmortem]:
    def assertion(rendered: RenderedPostmortem) -> bool:
        note = rendered.impact.logs_in_the_gap
        said = note.said if note is not None else None

        if said != expected:
            raise AssertionError(f"Expected the note on the logs to read [{expected}], "
                                 f"got [{said}].")

        return True

    return assertion
