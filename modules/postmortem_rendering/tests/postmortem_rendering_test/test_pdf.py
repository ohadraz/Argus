"""The postmortem printed: the same words as the page, in the same order, in a
file a reader keeps away from Argus.

Each case prints one postmortem and reads its text back, whitespace collapsed -
a line the PDF wrapped is still the line it was - and checks what the file says
rather than how it looks; where a link is the claim, where it lands.
"""

from __future__ import annotations

import io
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from typing import Any

import pytest
from argus_testkit import Assertion, Scenario, all_of
from fix_contract import OpenedPullRequest
from investigation_contract import ChannelReading
from postmortem_contract import (
    ActionItem,
    ActionItemStatus,
    ActionItemType,
    ContributingFactor,
    FirstTold,
    HypothesisConsidered,
    ImpactExtent,
    Lessons,
    NoTrigger,
    Postmortem,
    PostmortemLead,
    TimelineMarker,
    WhyNoTrigger,
)
from postmortem_rendering.pdf.pdf import as_pdf
from postmortem_rendering.rendering import RenderedPostmortem, render
from postmortem_rendering.section_keys import SectionKey
from pypdf import PdfReader
from wording import said_as_a_day, said_as_a_time

from postmortem_rendering_test.framework.assertions import (
    a_cell_reads,
    a_link_lands_on,
    everything_set_inside_the_margins,
    it_reads_in_order,
    it_says,
    it_says_all,
    never_cut_across_lines,
    nothing_set_over_other_text,
    on_one_page,
    set_lower_than,
    set_on_one_line,
)
from postmortem_rendering_test.framework.builders import (
    SOME_DEPLOYED_REVISION,
    SOME_REPOSITORY_ADDRESS,
    a_change_read,
    a_deploy_read,
    a_marker,
    a_person_resolved_it,
    a_postmortem,
    a_postmortem_with_every_section_filled,
    an_alert,
    the_page_of,
)
from postmortem_rendering_test.framework.paper import (
    Piece,
    baselines_on,
    links_out,
    pages_of,
    pieces_on,
    text_of,
)
from postmortem_rendering_test.framework.reading import everything_held
from postmortem_rendering_test.framework.sections import (
    a_chain_step,
    a_checked_point,
    a_detection,
    a_hypothesis_weighed,
    a_ruling,
    a_timed_entry,
    an_action_step,
    an_impact,
    some_evidence,
)

# The chat platform's name, as its adapter gives it - what a reader is
# told a report came from, and what its references are filed under.
THE_CHAT_PLATFORM = "Slack"

SOME_ONSET = datetime(2026, 10, 11, 14, 3, tzinfo=UTC)


@pytest.mark.unit
def test_the_title_comes_first_then_every_section_in_the_page_s_order() -> None:
    Scenario() \
        .given(
            some_rendered := render(a_postmortem(symptom=None, leads=[_a_lead("dont care")]),
                                    an_alert("HighErrorRate", "io-shop"), [], the_page_of)
        ) \
        .when(
            lambda: as_pdf(some_rendered)
        ) \
        .then(
            it_reads_in_order("HighErrorRate on io-shop", "Summary", "Impact",
                              "Root cause and contributing factors", "Hypotheses considered",
                              "Trigger", "Resolution", "Detection", "Action items",
                              "Lessons learned", "Timeline", "What people told Argus",
                              "Response effort", "Supporting information",
                              "Review checklist"))


@pytest.mark.unit
def test_the_pdf_heads_a_section_for_every_section_key_in_the_keys_own_order() -> None:
    # Read off the keys rather than off what was rendered, so a key the PDF
    # has no section for is a heading missing here.
    Scenario() \
        .given(
            some_rendered := render(a_postmortem(symptom=None, leads=[_a_lead("dont care")]),
                                    an_alert(), [], the_page_of)
        ) \
        .when(
            lambda: as_pdf(some_rendered)
        ) \
        .then(
            it_reads_in_order(*(some_rendered.headings[key] for key in SectionKey)))


@pytest.mark.unit
def test_every_section_says_what_the_document_holds() -> None:
    # Everything the document was rendered to hold, in the order it was
    # rendered - less what paper sets apart from that order
    # (`_set_apart_on_paper`).
    Scenario() \
        .given(
            some_rendered := render(a_postmortem_with_every_section_filled(), an_alert(), [],
                                    the_page_of)
        ) \
        .when(
            lambda: as_pdf(some_rendered)
        ) \
        .then(
            it_reads_in_order(*(said for said in everything_held(some_rendered)
                                if said not in _set_apart_on_paper(some_rendered))))


@pytest.mark.unit
def test_a_person_s_resolution_is_carried_into_the_head_and_the_resolution() -> None:
    # Read off the record each time the file is made, so a resolution reported
    # after the document was written is in the copy downloaded since.
    Scenario() \
        .given(
            some_events := [a_person_resolved_it("Kuki Buki", note="Turned it off by hand.")]
        ) \
        .when(
            lambda: as_pdf(render(a_postmortem(), an_alert(), some_events, the_page_of))
        ) \
        .then(
            it_reads_in_order("Ended by Kuki Buki", "Turned it off by hand.",
                              "Resolved by Kuki Buki", "Turned it off by hand."))


@pytest.mark.unit
def test_a_confirmed_cause_with_no_trigger_is_printed_saying_why() -> None:
    Scenario() \
        .given(
            some_rendered := render(
                a_postmortem(trigger=None, no_trigger=NoTrigger(
                    why=WhyNoTrigger.ANOTHER_SERVICE_S_DEPLOYS_UNREAD, candidate="C1",
                    service="io-pricing")),
                an_alert(), [], the_page_of)
        ) \
        .when(
            lambda: as_pdf(some_rendered)
        ) \
        .then(
            it_reads_in_order("Trigger",
                              "C1 was confirmed; it blames io-pricing, whose deploys Argus "
                              "did not read.",
                              "Resolution"))


@pytest.mark.unit
def test_the_head_says_when_argus_first_posted_below_the_rule_before_who_ended_it() -> None:
    # Under the title sit the two times a reader most easily takes for each
    # other; the post is neither, so it sits below the rule.
    some_post = FirstTold(platform=THE_CHAT_PLATFORM, at=SOME_ONSET + timedelta(minutes=2))

    Scenario() \
        .given(
            some_rendered := render(
                a_postmortem(detection=a_detection(alerted_at=SOME_ONSET, rule=None,
                                                   onset_at=None, gap=None,
                                                   first_told=some_post)),
                an_alert(), [], the_page_of)
        ) \
        .when(
            lambda: as_pdf(some_rendered)
        ) \
        .then(
            it_reads_in_order("Written by", "Status", "First told",
                              "Argus posted in Slack, Oct 11, 2026, 14:05 UTC", "Ended by"))


@pytest.mark.unit
def test_the_head_says_the_incident_s_window_in_utc() -> None:
    Scenario() \
        .given(
            some_rendered := render(
                a_postmortem(timeline=[a_marker(TimelineMarker.IMPACT_BEGINS, SOME_ONSET),
                                       a_marker(TimelineMarker.IMPACT_ENDS,
                                                SOME_ONSET + timedelta(minutes=9))]),
                an_alert(), [], the_page_of)
        ) \
        .when(
            lambda: as_pdf(some_rendered)
        ) \
        .then(
            it_says("Oct 11, 2026, 14:03 to 14:12 UTC"))


@pytest.mark.unit
def test_the_timeline_names_the_zone_its_times_are_in() -> None:
    # Its rows say a clock time alone, so the zone is said once, over them.
    Scenario() \
        .given(
            some_rendered := render(
                a_postmortem(timeline=[a_marker(TimelineMarker.IMPACT_BEGINS, SOME_ONSET)]),
                an_alert(), [], the_page_of)
        ) \
        .when(
            lambda: as_pdf(some_rendered)
        ) \
        .then(
            it_says("Timeline (UTC)"))


@pytest.mark.unit
@pytest.mark.parametrize("marker", list(TimelineMarker),
                         ids=lambda marker: marker.value.replace(" ", "-"))
def test_every_marker_is_printed_on_one_line(marker: TimelineMarker) -> None:
    # A marker is what a reader runs down the timeline looking for, and one
    # broken over two lines reads as two.
    Scenario() \
        .given(
            some_rendered := render(a_postmortem(timeline=[a_marker(marker, SOME_ONSET)]),
                                    an_alert(), [], the_page_of)
        ) \
        .when(
            lambda: as_pdf(some_rendered)
        ) \
        .then(
            set_on_one_line(marker.value.upper()))


@pytest.mark.unit
def test_each_cell_of_a_step_is_printed_on_one_line() -> None:
    # The columns share the page's width, so widening one narrows another,
    # and a value broken over two lines was found only by reading a PDF by
    # hand. Each value here is the widest its column holds on one line: a time
    # off the head's day, the fix row's author, the kind with no way back, and
    # the longest outcome that fits.
    widest_step = an_action_step(at=SOME_ONSET + timedelta(days=7, minutes=42, seconds=44),
                                 action="dont care", by="Code-Fix Agent", has_a_way_back=False,
                                 outcome="withdrawn, still in place", label="M1")

    Scenario() \
        .given(
            some_rendered := render(
                a_postmortem(resolution=[widest_step],
                             timeline=[a_marker(TimelineMarker.IMPACT_BEGINS, SOME_ONSET)]),
                an_alert(), [], the_page_of)
        ) \
        .when(
            lambda: as_pdf(some_rendered)
        ) \
        .then(all_of(
            a_cell_reads(f"{said_as_a_day(widest_step.at)} {said_as_a_time(widest_step.at)}"),
            a_cell_reads(widest_step.by),
            a_cell_reads("nothing to put back"),
            a_cell_reads(widest_step.outcome)))


@pytest.mark.unit
def test_a_flag_revert_keeps_reverted_the_feature_flag_on_one_line() -> None:
    # The action is the column that gives way to the others, and wraps anyway
    # - but a flag's revert keeps "Reverted the feature flag" on its first
    # line: narrowed to make room for the others, it broke over three, with
    # "flag" alone.
    first_line = "Reverted the feature flag"
    revert = an_action_step(at=SOME_ONSET, action=f"{first_line} monthly-spend-feature",
                            by="dont care", has_a_way_back=True, outcome="dont care",
                            label="M1")

    Scenario() \
        .given(
            some_rendered := render(
                a_postmortem(resolution=[revert],
                             timeline=[a_marker(TimelineMarker.IMPACT_BEGINS, SOME_ONSET)]),
                an_alert(), [], the_page_of)
        ) \
        .when(
            lambda: as_pdf(some_rendered)
        ) \
        .then(
            a_cell_reads(first_line))


@pytest.mark.unit
def test_the_proposed_fix_and_the_incident_are_written_with_their_full_addresses() -> None:
    # Written out, for a reader of paper; and links, for a reader of the file.
    some_fix = OpenedPullRequest(number=7, url="https://github.com/acme/shop/pull/7",
                                 branch="dont care")
    some_postmortem = a_postmortem(pull_request=some_fix)
    its_page = the_page_of(some_postmortem.incident_id)

    Scenario() \
        .given(
            some_rendered := render(some_postmortem, an_alert(), [], the_page_of)
        ) \
        .when(
            lambda: as_pdf(some_rendered)
        ) \
        .then(all_of(
            it_says_all(some_fix.url, its_page),
            _it_links_out_to(some_fix.url, its_page)))


@pytest.mark.unit
def test_a_change_read_links_out_to_its_commit_its_repository_and_its_directory() -> None:
    # The row says where the change came from, and a reader of the file opens
    # it there.
    Scenario() \
        .given(
            some_rendered := render(a_postmortem(changes_read=[a_deploy_read()]), an_alert(), [],
                                    the_page_of)
        ) \
        .when(
            lambda: as_pdf(some_rendered)
        ) \
        .then(
            _it_links_out_to(f"{SOME_REPOSITORY_ADDRESS}/commit/{SOME_DEPLOYED_REVISION}",
                             SOME_REPOSITORY_ADDRESS,
                             f"{SOME_REPOSITORY_ADDRESS}/tree/{SOME_DEPLOYED_REVISION}/deploy"))


@pytest.mark.unit
def test_a_revision_the_prose_names_links_out_to_its_commit() -> None:
    # "The deploy of revision 7c3ca00": a reader of the file opens the commit
    # from the prose that names it, not only from the row listing the change -
    # which links it already, so the claim is one link more than without it.
    commit = f"{SOME_REPOSITORY_ADDRESS}/commit/{SOME_DEPLOYED_REVISION}"

    Scenario() \
        .given(
            unnamed := as_pdf(render(a_postmortem(root_cause="A deploy broke it.",
                                                  changes_read=[a_deploy_read()]),
                                     an_alert(), [], the_page_of)),
            some_rendered := render(
                a_postmortem(root_cause=f"The deploy of revision {SOME_DEPLOYED_REVISION[:7]} "
                                        f"broke it.",
                             changes_read=[a_deploy_read()]),
                an_alert(), [], the_page_of)
        ) \
        .when(
            lambda: as_pdf(some_rendered)
        ) \
        .then(
            _one_more_link_out_to(commit, than=unnamed))


@pytest.mark.unit
def test_a_revision_a_hypothesis_names_links_out_to_its_commit() -> None:
    # Said short, as the rest of the file says it, it is a name a reader cannot
    # look up by hand - so it opens from the row naming it, one link more than
    # the change's own row gives.
    commit = f"{SOME_REPOSITORY_ADDRESS}/commit/{SOME_DEPLOYED_REVISION}"

    Scenario() \
        .given(
            unnamed := as_pdf(render(
                a_postmortem(hypotheses=[_a_hypothesis("a deploy made every page slow")],
                             changes_read=[a_deploy_read()]),
                an_alert(), [], the_page_of)),
            some_rendered := render(
                a_postmortem(hypotheses=[_a_hypothesis(
                                 f"{SOME_DEPLOYED_REVISION} made every page slow")],
                             changes_read=[a_deploy_read()]),
                an_alert(), [], the_page_of)
        ) \
        .when(
            lambda: as_pdf(some_rendered)
        ) \
        .then(
            _one_more_link_out_to(commit, than=unnamed))


@pytest.mark.unit
def test_a_citation_of_what_the_alert_said_leads_to_its_row() -> None:
    some_detection = a_detection(alerted_at=SOME_ONSET, rule="dont care", onset_at=None, gap=None,
                                 said=some_evidence(label="AL1", text="240 totals are off"))

    Scenario() \
        .given(
            some_rendered := render(a_postmortem(root_cause="AL1 tells it.",
                                                 detection=some_detection),
                                    an_alert(), [], the_page_of)
        ) \
        .when(
            lambda: as_pdf(some_rendered)
        ) \
        .then(
            a_link_lands_on("AL1 240 totals are off"))


@pytest.mark.unit
def test_a_label_the_prose_cites_leads_to_the_row_it_names() -> None:
    some_hypothesis = a_hypothesis_weighed(summary="A flag change on account pages",
                                           confidence=0.8, result="dont care", label="C7")

    Scenario() \
        .given(
            some_rendered := render(
                a_postmortem(executive_summary="Account pages failed, as C7 says.",
                             hypotheses=[some_hypothesis]),
                an_alert(), [], the_page_of)
        ) \
        .when(
            lambda: as_pdf(some_rendered)
        ) \
        .then(
            a_link_lands_on("C7 A flag change on account pages"))


@pytest.mark.unit
def test_a_citation_lands_on_its_row_in_every_table_that_has_one() -> None:
    # A step taken, an action item - the last of eighty, on a later page than
    # the citation - and a line of the timeline.
    some_items = [ActionItem(number=f"AI-{number}", text=f"Item {number}.",
                             type=ActionItemType.PROCESS, owner=None, tracking=None,
                             status=ActionItemStatus.OPEN)
                  for number in range(1, 81)]
    some_step = an_action_step(at=SOME_ONSET, action="Turned the flag off", by="Argus",
                               has_a_way_back=True, outcome="dont care", label="M1")
    some_line = a_timed_entry(at=SOME_ONSET, who=None, text="The flag went on.", label="T1")

    Scenario() \
        .given(
            some_rendered := render(
                a_postmortem(executive_summary="M1, AI-80 and T1 tell it.",
                             resolution=[some_step], action_items=some_items,
                             timeline=[some_line]),
                an_alert(), [], the_page_of)
        ) \
        .when(
            lambda: as_pdf(some_rendered)
        ) \
        .then(all_of(
            a_link_lands_on("Turned the flag off"),
            a_link_lands_on("AI-80 Item 80."),
            a_link_lands_on("The flag went on.")))


@pytest.mark.unit
def test_a_change_a_log_message_and_a_lead_the_prose_cites_lead_to_their_rows() -> None:
    # The three kinds with no table of their own: the changes and log messages
    # read are rows of Supporting information, and a lead an item of What
    # people told Argus.
    some_change = a_change_read("P2", summary="A deploy switched the model.")
    some_message = some_evidence(label="G3fa2", text="The divisor was zero.")

    Scenario() \
        .given(
            some_rendered := render(
                a_postmortem(root_cause="P2, G3fa2 and L1 tell it.",
                             changes_read=[some_change], log_messages_read=[some_message],
                             leads=[_a_lead("dont care", text="The flag was flipped.")]),
                an_alert(), [], the_page_of)
        ) \
        .when(
            lambda: as_pdf(some_rendered)
        ) \
        .then(all_of(
            a_link_lands_on("A deploy switched the model."),
            a_link_lands_on("G3fa2 The divisor was zero."),
            a_link_lands_on("The flag was flipped.")))


@pytest.mark.unit
def test_a_kind_of_change_with_no_row_is_said_beneath_the_rows_there_are() -> None:
    # A flag row alone says nothing of the deploys, and a reader takes them as
    # read and ruled out. What came of reading them follows the rows.
    Scenario() \
        .given(
            some_rendered := render(
                a_postmortem(changes_read=[a_change_read("P1", summary="The flag went on.")],
                             deploys_reading=ChannelReading.NOT_ASKED,
                             flags_reading=ChannelReading.READ),
                an_alert(), [], the_page_of)
        ) \
        .when(
            lambda: as_pdf(some_rendered)
        ) \
        .then(
            it_reads_in_order("Changes to production read", "The flag went on.",
                              "Deploys not read.", "Log messages read"))


@pytest.mark.unit
def test_what_a_deployment_changed_the_prose_cites_leads_to_its_row() -> None:
    # A diff is a row of Supporting information too, under the label the prose
    # cites it by.
    some_diff = some_evidence(label="D1", text="Deployment of revision some-revision.\n"
                                               "  -  model: v1\n"
                                               "  +  model: v2")

    Scenario() \
        .given(
            some_rendered := render(
                a_postmortem(root_cause="D1 tells it.", deployment_changes_read=[some_diff]),
                an_alert(), [], the_page_of)
        ) \
        .when(
            lambda: as_pdf(some_rendered)
        ) \
        .then(
            a_link_lands_on("D1 Deployment of revision some-revision."))


@pytest.mark.unit
def test_what_code_fix_read_the_prose_cites_leads_to_its_row() -> None:
    some_reading = some_evidence(label="F1", text="The categoriser does not lowercase.")

    Scenario() \
        .given(
            some_rendered := render(
                a_postmortem(root_cause="F1 tells it.", code_read=[some_reading]),
                an_alert(), [], the_page_of)
        ) \
        .when(
            lambda: as_pdf(some_rendered)
        ) \
        .then(
            a_link_lands_on("F1 The categoriser does not lowercase."))


@pytest.mark.unit
def test_a_file_as_it_ran_the_prose_cites_leads_to_its_row() -> None:
    some_file = some_evidence(label="S1", text="deploy/scrape.yaml at 53f02e9\n"
                                               "selector:\n"
                                               "  port: metrics")

    Scenario() \
        .given(
            some_rendered := render(
                a_postmortem(root_cause="S1 tells it.", as_it_ran_read=[some_file]),
                an_alert(), [], the_page_of)
        ) \
        .when(
            lambda: as_pdf(some_rendered)
        ) \
        .then(
            a_link_lands_on("S1 deploy/scrape.yaml at 53f02e9"))


@pytest.mark.unit
def test_a_use_outside_the_patch_the_prose_cites_leads_to_its_row() -> None:
    some_use = some_evidence(label="U1",
                             text="total_this_month_cents at src/io_shop/spend_reconciliation.py"
                                  ":109, in reconcile_monthly_totals: compares it with "
                                  "_bought_this_month(account)")

    Scenario() \
        .given(
            some_rendered := render(
                a_postmortem(root_cause="U1 tells it.", uses_outside_read=[some_use]),
                an_alert(), [], the_page_of)
        ) \
        .when(
            lambda: as_pdf(some_rendered)
        ) \
        .then(
            a_link_lands_on("U1 total_this_month_cents at src/io_shop/spend_reconciliation.py"))


@pytest.mark.unit
def test_a_measurement_of_the_confirmed_cause_the_prose_cites_leads_to_its_row() -> None:
    some_load = some_evidence(label="R1",
                              text="Requests a minute: 1200 before it began, 4200 on average "
                                   "while it was broken, 5400 at its highest.")

    Scenario() \
        .given(
            some_rendered := render(
                a_postmortem(root_cause="R1 tells it.", cause_measured=[some_load]),
                an_alert(), [], the_page_of)
        ) \
        .when(
            lambda: as_pdf(some_rendered)
        ) \
        .then(
            a_link_lands_on("R1 Requests a minute: 1200 before it began"))


@pytest.mark.unit
def test_a_postmortem_that_measured_no_cause_has_no_heading_for_one_in_its_pdf() -> None:
    # A heading over nothing would say a measurement was missed.
    Scenario() \
        .given(
            some_rendered := render(a_postmortem(cause_measured=[]), an_alert(), [],
                                    the_page_of)
        ) \
        .when(
            lambda: as_pdf(some_rendered)
        ) \
        .then(
            _it_does_not_say("What the metrics show of the confirmed cause"))


@pytest.mark.unit
def test_an_item_the_chain_rests_on_leads_to_its_row() -> None:
    # Cited nowhere in the prose: the link is the chain's own.
    some_hypothesis = a_hypothesis_weighed(summary="A flag change on account pages.",
                                           confidence=0.8, result="confirmed", label="C1")

    Scenario() \
        .given(
            some_rendered := render(
                a_postmortem(hypotheses=[some_hypothesis],
                             causal_chain=[a_chain_step(text="dont care", cites=[
                                 some_evidence(label="C1", text="as briefed")])]),
                an_alert(), [], the_page_of)
        ) \
        .when(
            lambda: as_pdf(some_rendered)
        ) \
        .then(
            a_link_lands_on("C1 A flag change on account pages."))


@pytest.mark.unit
def test_a_revision_in_an_item_the_chain_rests_on_opens_its_commit() -> None:
    # Said the way the change's own row says it, the revision linked as there,
    # in the reference - and only there, since what the deploy did says where
    # it came from rather than naming the revision a second time.
    commit = f"{SOME_REPOSITORY_ADDRESS}/commit/{SOME_DEPLOYED_REVISION}"
    without_the_chain = as_pdf(render(a_postmortem(changes_read=[a_deploy_read("P2")]),
                                      an_alert(), [], the_page_of))

    Scenario() \
        .given(
            some_rendered := render(
                a_postmortem(changes_read=[a_deploy_read("P2")],
                             causal_chain=[a_chain_step(text="dont care", cites=[
                                 some_evidence(label="P2", text="as briefed")])]),
                an_alert(), [], the_page_of)
        ) \
        .when(
            lambda: as_pdf(some_rendered)
        ) \
        .then(
            _at_least_more_links_out_to(commit, more=1, than=without_the_chain))


@pytest.mark.unit
def test_a_candidate_a_line_of_the_timeline_names_leads_to_its_row() -> None:
    # The line that formed the candidates names them by label, and a reader of
    # the file follows each to what it was.
    some_hypothesis = a_hypothesis_weighed(summary="A flag change on account pages",
                                           confidence=0.8, result="dont care", label="C7")
    some_line = a_timed_entry(at=SOME_ONSET, who="Investigator Agent",
                              text="Formed 1 candidate cause, best first: C7", label="T1")

    Scenario() \
        .given(
            some_rendered := render(
                a_postmortem(hypotheses=[some_hypothesis], timeline=[some_line]),
                an_alert(), [], the_page_of)
        ) \
        .when(
            lambda: as_pdf(some_rendered)
        ) \
        .then(
            a_link_lands_on("C7 A flag change on account pages"))


@pytest.mark.unit
def test_a_candidate_named_by_a_label_its_row_also_goes_by_leads_to_that_row() -> None:
    # The row stands for two candidates and is labelled with both, and a
    # reader following the second lands on it.
    some_hypothesis = a_hypothesis_weighed(summary="A flag change on account pages",
                                           confidence=0.8, result="dont care", label="C7",
                                           also=["C8"])
    some_line = a_timed_entry(at=SOME_ONSET, who="Investigator Agent",
                              text="Formed 2 candidate causes, best first: C8", label="T1")

    Scenario() \
        .given(
            some_rendered := render(
                a_postmortem(hypotheses=[some_hypothesis], timeline=[some_line]),
                an_alert(), [], the_page_of)
        ) \
        .when(
            lambda: as_pdf(some_rendered)
        ) \
        .then(
            a_link_lands_on("C7, C8 A flag change on account pages"))


@pytest.mark.unit
def test_the_items_a_contributing_factor_names_lead_to_their_rows() -> None:
    some_factor = ContributingFactor(text="Nothing reviewed the divisor.", addressed_by=["AI-1"])
    some_item = ActionItem(number="AI-1", text="Guard the divisor.", type=ActionItemType.PREVENT,
                           owner=None, tracking=None, status=ActionItemStatus.OPEN)

    Scenario() \
        .given(
            some_rendered := render(
                a_postmortem(contributing_factors=[some_factor], action_items=[some_item]),
                an_alert(), [], the_page_of)
        ) \
        .when(
            lambda: as_pdf(some_rendered)
        ) \
        .then(
            a_link_lands_on("AI-1 Guard the divisor."))


@pytest.mark.unit
def test_a_label_an_action_item_cites_leads_to_the_row_it_names() -> None:
    # The item is written into its cell run by run, so its citation can be a
    # link, and still says every word of the item.
    some_hypothesis = a_hypothesis_weighed(summary="A flag change on account pages",
                                           confidence=0.8, result="dont care", label="C7")
    some_item = ActionItem(number="AI-1", text="Guard the divisor C7 found unguarded.",
                           type=ActionItemType.PROCESS, owner=None, tracking=None,
                           status=ActionItemStatus.OPEN)

    Scenario() \
        .given(
            some_rendered := render(
                a_postmortem(hypotheses=[some_hypothesis], action_items=[some_item]),
                an_alert(), [], the_page_of)
        ) \
        .when(
            lambda: as_pdf(some_rendered)
        ) \
        .then(all_of(
            a_link_lands_on("C7 A flag change on account pages"),
            it_says("AI-1 Guard the divisor C7 found unguarded.")))


@pytest.mark.unit
def test_no_text_is_set_over_other_text_or_past_the_margins() -> None:
    # A line given a cell too narrow for it runs out of the cell - over its
    # neighbour, or off the page - and the text read back still says every
    # word of it, so only where it is set can show it.
    Scenario() \
        .given(
            some_rendered := render(a_postmortem_with_every_section_filled(), an_alert(), [],
                                    the_page_of)
        ) \
        .when(
            lambda: as_pdf(some_rendered)
        ) \
        .then(all_of(
            nothing_set_over_other_text(),
            everything_set_inside_the_margins()))


@pytest.mark.unit
def test_money_is_printed_to_the_cent_with_its_currency() -> None:
    Scenario() \
        .given(
            some_rendered := render(
                a_postmortem(impact=an_impact(duration=timedelta(minutes=9),
                                              extent=ImpactExtent.MEASURED, peak_error_rate=0.2),
                             customer_loss_estimate=Decimal("1736.68485900091116011163646"),
                             estimate_currency="usd"),
                an_alert(), [], the_page_of)
        ) \
        .when(
            lambda: as_pdf(some_rendered)
        ) \
        .then(
            it_says("1,736.68 USD"))


@pytest.mark.unit
def test_every_page_names_the_incident_it_belongs_to() -> None:
    # A page separated from the rest can still be traced to its incident.
    some_postmortem = a_postmortem(action_items=_eighty_items())

    Scenario() \
        .given(
            some_rendered := render(some_postmortem, an_alert(), [], the_page_of)
        ) \
        .when(
            lambda: as_pdf(some_rendered)
        ) \
        .then(
            _every_page_says(some_postmortem.incident_id))


@pytest.mark.unit
def test_the_first_page_carries_argus_s_mark_and_no_other_does() -> None:
    Scenario() \
        .given(
            some_rendered := render(a_postmortem(action_items=_eighty_items()), an_alert(), [],
                                    the_page_of)
        ) \
        .when(
            lambda: as_pdf(some_rendered)
        ) \
        .then(
            _only_the_first_page_has_an_image())


@pytest.mark.unit
@pytest.mark.parametrize("items", [31, 32])
def test_the_three_lessons_lists_are_set_side_by_side_on_one_page(items: int) -> None:
    # Started near a page's foot, a column ran onto the next page and the
    # next column began there at the height the first had begun at. The
    # action items above set where the lessons start, and these counts start
    # them where the tallest column no longer fits the room left.
    some_lessons = Lessons(went_well=["Well one.", "Well two.", "Well too.", "Well four.",
                                      "Well five.", "Well three."],
                           went_wrong=["Wrong one, which says rather more than the others "
                                       "do, so it wraps.", "Wrong two.", "Wrong last."],
                           got_lucky=["Lucky one.", "Lucky last."])

    Scenario() \
        .given(
            some_rendered := render(a_postmortem(action_items=_eighty_items()[:items],
                                                 lessons=some_lessons),
                                    an_alert(), [], the_page_of)
        ) \
        .when(
            lambda: as_pdf(some_rendered)
        ) \
        .then(
            on_one_page("Lessons learned", "What went well", "What went wrong",
                        "Where it got lucky", "Well three.", "Wrong last.", "Lucky last."))


@pytest.mark.unit
@pytest.mark.parametrize("root_cause_words", range(0, 600, 12))
def test_a_section_opening_with_a_table_has_its_heading_on_the_page_its_first_row_is(
        root_cause_words: int) -> None:
    # A heading at the foot of a page with its table beginning on the next is
    # a heading over nothing. A root cause of every length puts each heading
    # at every height down a page.
    Scenario() \
        .given(
            some_rendered := render(_a_table_under_every_heading(root_cause_words),
                                    an_alert(), [], the_page_of)
        ) \
        .when(
            lambda: as_pdf(some_rendered)
        ) \
        .then(all_of(
            on_one_page("Hypotheses considered", "Zhypothesis"),
            on_one_page("Resolution", "Zresolution"),
            on_one_page("Action items", "Zaction"),
            on_one_page("Timeline", "Ztimeline")))


@pytest.mark.unit
def test_a_resolution_a_person_reported_keeps_its_heading_with_their_line_alone() -> None:
    # The section opens with who resolved it, not with the table of steps, and
    # a heading kept with a first row of forty lines went to the next page
    # with half of this one still empty.
    some_step = an_action_step(at=SOME_ONSET, action="Zstep", by="Argus", has_a_way_back=True,
                               outcome="\n".join(f"step{line}" for line in range(40)),
                               label="M1")

    Scenario() \
        .given(
            some_rendered := render(a_postmortem(executive_summary="Zsummary",
                                                 resolution=[some_step]),
                                    an_alert(), [a_person_resolved_it("Kuki Buki")],
                                    the_page_of)
        ) \
        .when(
            lambda: as_pdf(some_rendered)
        ) \
        .then(
            on_one_page("Zsummary", "Resolution", "Resolved by Kuki Buki"))


@pytest.mark.unit
@pytest.mark.parametrize("root_cause_words", range(456, 660, 12))
def test_the_assumptions_are_set_on_one_page_where_they_fit_one(root_cause_words: int) -> None:
    # Split across a page, the last of them sat alone at the top of the next
    # with nothing saying what it was. A root cause of every length here puts
    # the list at every height near the foot of a page.
    some_assumptions = ["Zfirst assumption, said at some length so it wraps onto a second "
                        "line of the reference column", "Zsecond assumption",
                        "Zthird assumption", "Zlast assumption"]

    Scenario() \
        .given(
            some_rendered := render(a_postmortem(root_cause=" ".join(["word"] * root_cause_words),
                                                 assumptions=some_assumptions),
                                    an_alert(), [], the_page_of)
        ) \
        .when(
            lambda: as_pdf(some_rendered)
        ) \
        .then(
            on_one_page("Assumptions", "Zfirst", "Zlast"))


@pytest.mark.unit
@pytest.mark.parametrize("root_cause_words", range(270, 380, 12))
def test_a_review_row_at_the_foot_of_a_page_is_set_whole_on_one_page(
        root_cause_words: int) -> None:
    # A check at the foot of a page set its status first, which broke the
    # page, then went back up for its mark and broke it again: a page holding
    # "for a person" and nothing else, and the check itself on the one after.
    # A root cause of every length here puts the check at every height near
    # the foot of a page.
    some_checks = [*(a_checked_point(criterion=f"Zmet check {number}", met=True)
                     for number in range(5)),
                   a_checked_point(criterion="Zlast check", met=None)]

    Scenario() \
        .given(
            some_rendered := render(a_postmortem(root_cause=" ".join(["word"] * root_cause_words),
                                                 review=some_checks),
                                    an_alert(), [], the_page_of)
        ) \
        .when(
            lambda: as_pdf(some_rendered)
        ) \
        .then(
            on_one_page("Zlast check", "for a person"))


@pytest.mark.unit
@pytest.mark.parametrize("root_cause_words", range(322, 384, 6))
def test_a_steps_labels_at_the_foot_of_a_page_are_set_on_the_page_their_first_item_is(
        root_cause_words: int) -> None:
    # A label at the foot of a page with its first item on the next is a label
    # over nothing - "Evidence:" alone at the foot of page one. The root causes
    # across this range set each of a step's two labels there in turn.
    some_step = a_chain_step(text="dont care",
                             cites=[some_evidence(label="X1", text="Zfirst seen")],
                             ruled_out=[a_ruling(text="Zruled claim",
                                                 cites=[some_evidence(label="X2",
                                                                      text="dont care")])])

    Scenario() \
        .given(
            some_rendered := render(a_postmortem(root_cause=" ".join(["word"] * root_cause_words),
                                                 causal_chain=[some_step]),
                                    an_alert(), [], the_page_of)
        ) \
        .when(
            lambda: as_pdf(some_rendered)
        ) \
        .then(all_of(
            on_one_page("Evidence:", "Zfirst seen"),
            on_one_page("Ruled out:", "Zruled claim")))


@pytest.mark.unit
@pytest.mark.parametrize(("root_cause_words", "item_words", "subheading"), [
    pytest.param(428, 80, "Causal chain", id="causal-chain"),
    pytest.param(248, 80, "Contributing factors", id="contributing-factors"),
    pytest.param(600, 80, "What the alert said", id="what-the-alert-said"),
    pytest.param(866, 80, "Changes to production read", id="changes-read"),
    pytest.param(818, 80, "Log messages read (UTC)", id="log-messages-read"),
    pytest.param(376, 40, "What each deployment looked into changed", id="deployments"),
    pytest.param(492, 80, "What Code-Fix read in the source - nothing ran to check it",
                 id="code-fix-read"),
    pytest.param(316, 80, "What went wrong", id="what-went-wrong"),
    pytest.param(278, 80, "Where it got lucky", id="where-it-got-lucky"),
    pytest.param(364, 80, "Lessons learned", id="lessons-set-one-under-another")
])
def test_a_subheading_is_set_on_the_page_what_it_heads_begins_on(
        root_cause_words: int, item_words: int, subheading: str) -> None:
    # A subheading at the foot of a page with what it heads beginning on the
    # next is a heading over nothing. Each length is one that set its
    # subheading there, so the subheading is pinned to open the next page
    # instead - and every other subheading is held to its first item too.
    Scenario() \
        .given(
            some_rendered := render(_every_subsection_filled(root_cause_words, item_words),
                                    an_alert(), [], the_page_of)
        ) \
        .when(
            lambda: as_pdf(some_rendered)
        ) \
        .then(all_of(
            _opens_its_page(subheading),
            on_one_page("Causal chain", "Zchain"),
            on_one_page("Contributing factors", "Zfactor"),
            on_one_page("What the alert said", "Zalert"),
            on_one_page("Changes to production read", "Zchange"),
            on_one_page("Log messages read (UTC)", "Zlog"),
            on_one_page("What each deployment looked into changed", "Zdeploy"),
            on_one_page("What Code-Fix read in the source", "Zcode"),
            on_one_page("What went well", "Zwell0"),
            on_one_page("What went wrong", "Zwrong0"),
            on_one_page("Where it got lucky", "Zlucky0"),
            on_one_page("Lessons learned", "Zwell0")))


@pytest.mark.unit
def test_a_label_under_a_check_that_does_not_fit_the_end_of_a_line_starts_the_next() -> None:
    # The line under a check was written piece by piece with nothing measuring
    # a piece's first word, so a label there was cut: "AI-" / "1".
    some_checks = [a_checked_point(criterion="Root-cause analysis complete", met=None,
                                   because=" ".join(["word"] * length) + " " + "i" * narrow
                                           + " AI-1 now")
                   for length in range(1, 30) for narrow in range(1, 8)]

    Scenario() \
        .given(
            some_rendered := render(a_postmortem(review=some_checks,
                                                 action_items=_eighty_items()[:1]),
                                    an_alert(), [], the_page_of)
        ) \
        .when(
            lambda: as_pdf(some_rendered)
        ) \
        .then(
            never_cut_across_lines("AI-1"))


@pytest.mark.unit
def test_a_label_in_an_assumption_that_does_not_fit_the_end_of_a_line_starts_the_next() -> None:
    # The reference list was written piece by piece with nothing measuring a
    # piece's first word, so a label in an assumption was cut: "A" / "I-1".
    some_assumptions = [" ".join(["word"] * length) + " " + "i" * narrow + " AI-1 now"
                        for length in range(1, 30) for narrow in range(1, 8)]

    Scenario() \
        .given(
            some_rendered := render(a_postmortem(assumptions=some_assumptions,
                                                 action_items=_eighty_items()[:1]),
                                    an_alert(), [], the_page_of)
        ) \
        .when(
            lambda: as_pdf(some_rendered)
        ) \
        .then(
            never_cut_across_lines("AI-1"))


@pytest.mark.unit
def test_each_item_a_step_rests_on_is_set_on_a_line_of_its_own() -> None:
    # As the page sets them. Run together after semicolons, where one item
    # ends and the next begins is the reader's to find.
    some_step = a_chain_step(text="dont care",
                             cites=[some_evidence(label="X1", text="first seen"),
                                    some_evidence(label="X2", text="then seen")])

    Scenario() \
        .given(
            some_rendered := render(a_postmortem(causal_chain=[some_step]), an_alert(), [],
                                    the_page_of)
        ) \
        .when(
            lambda: as_pdf(some_rendered)
        ) \
        .then(
            set_lower_than("then seen", "first seen"))


@pytest.mark.unit
def test_the_proposed_fix_s_row_links_its_name_alone() -> None:
    # As the page links it: the words around the name say what was done, and
    # only the name opens the fix.
    some_fix = OpenedPullRequest(number=7, url="https://github.com/acme/shop/pull/7",
                                 branch="dont care")

    Scenario() \
        .given(
            some_rendered := render(a_postmortem(pull_request=some_fix), an_alert(), [],
                                    the_page_of)
        ) \
        .when(
            lambda: as_pdf(some_rendered)
        ) \
        .then(
            _a_link_out_to(some_fix.url, covering="PR #7"))


@pytest.mark.unit
def test_a_cited_step_and_a_cited_line_of_the_timeline_show_their_labels() -> None:
    # Paper is read by eye: a reader following "M1" runs down a column of
    # labels, and a row that answers to M1 without saying so is found only by
    # clicking.
    some_step = an_action_step(at=SOME_ONSET, action="Turned the flag off", by="Argus",
                               has_a_way_back=True, outcome="dont care", label="M1")
    some_line = a_timed_entry(at=SOME_ONSET, who=None, text="The flag went on.", label="T1")

    Scenario() \
        .given(
            some_rendered := render(
                a_postmortem(executive_summary="M1 and T1 tell it.",
                             resolution=[some_step], timeline=[some_line]),
                an_alert(), [], the_page_of)
        ) \
        .when(
            lambda: as_pdf(some_rendered)
        ) \
        .then(all_of(
            a_link_lands_on("M1"),
            a_link_lands_on("T1")))


@pytest.mark.unit
def test_a_label_a_check_left_for_a_person_cites_leads_to_the_row_it_names() -> None:
    # What a person would do to meet a check names labels as the prose does,
    # and a label in it is a citation like any other.
    some_item = ActionItem(number="AI-2", text="Merge the fix.",
                           type=ActionItemType.PREVENT, owner=None, tracking=None,
                           status=ActionItemStatus.OPEN)
    some_check = a_checked_point(criterion="Root-cause analysis complete", met=None,
                                 because="running the proposed fix's tests would confirm "
                                         "it (AI-2)")

    Scenario() \
        .given(
            some_rendered := render(
                a_postmortem(action_items=[some_item], review=[some_check]),
                an_alert(), [], the_page_of)
        ) \
        .when(
            lambda: as_pdf(some_rendered)
        ) \
        .then(
            a_link_lands_on("AI-2 Merge the fix."))


def _a_hypothesis(summary: str) -> HypothesisConsidered:
    return a_hypothesis_weighed(summary=summary, confidence=0.8, result="dont care", label="C1")


def _a_lead(person_name: str, text: str = "dont care") -> PostmortemLead:
    return PostmortemLead(label="L1", person_id="dont care", person_name=person_name,
                          text=text, written_at=SOME_ONSET, weighing=None, effect=None)


def _eighty_items() -> list[ActionItem]:
    """Enough action items to run their table onto another page."""
    return [ActionItem(number=f"AI-{number}", text="dont care", type=ActionItemType.PROCESS,
                       owner=None, tracking=None, status=ActionItemStatus.OPEN)
            for number in range(1, 81)]


def _a_table_under_every_heading(root_cause_words: int) -> Postmortem:
    """A postmortem whose four sections that open with a table each open on a
    row taller than the room a heading is kept with, its first word found in
    the file and nowhere else - after a root cause `root_cause_words` long,
    which moves every one of them down the pages."""
    some_words = " ".join(["word"] * 40)
    return a_postmortem(
        root_cause=" ".join(["word"] * root_cause_words) or None,
        hypotheses=[a_hypothesis_weighed(summary=f"Zhypothesis {some_words}", confidence=0.8,
                                         result="dont care", label="C1")],
        resolution=[an_action_step(at=SOME_ONSET, action=f"Zresolution {some_words}",
                                   by="Argus", has_a_way_back=True, outcome="dont care",
                                   label="M1")],
        action_items=[ActionItem(number="AI-1", text=f"Zaction {some_words} {some_words}",
                                 type=ActionItemType.PROCESS, owner=None, tracking=None,
                                 status=ActionItemStatus.OPEN)],
        timeline=[a_timed_entry(at=SOME_ONSET, who="Argus",
                                text=f"Ztimeline {' '.join([some_words] * 4)}", label="T1")])


def _every_subsection_filled(root_cause_words: int, item_words: int) -> Postmortem:
    """A postmortem with every subsection filled - the lessons too many to set
    side by side - each opening on an item `item_words` long whose first word
    is found in the file and nowhere else, after a root cause
    `root_cause_words` long, which moves every one of them down the pages."""
    some_words = " ".join(["word"] * item_words)
    return a_postmortem(
        root_cause=" ".join(["word"] * root_cause_words) or None,
        causal_chain=[a_chain_step(text=f"Zchain {some_words}",
                                   cites=[some_evidence(label="T1", text="errors rose")])],
        contributing_factors=[ContributingFactor(text=f"Zfactor {some_words}", addressed_by=[])],
        detection=a_detection(alerted_at=SOME_ONSET + timedelta(minutes=5), rule="dont care",
                              onset_at=SOME_ONSET, gap=timedelta(minutes=5),
                              said=some_evidence(label="AL1",
                                                 text=f"Zalert {' '.join([some_words] * 4)}")),
        changes_read=[a_change_read("P1", summary=f"Zchange {some_words}")],
        log_messages_read=[some_evidence(label="G1", text=f"Zlog {some_words}")],
        deployment_changes_read=[some_evidence(label="D1", text=f"Zdeploy {some_words}")],
        code_read=[some_evidence(label="F1", text=f"Zcode {some_words}")],
        lessons=Lessons(went_well=[f"Zwell{item} {some_words}" for item in range(12)],
                        went_wrong=[f"Zwrong{item} {some_words}" for item in range(12)],
                        got_lucky=[f"Zlucky{item} {some_words}" for item in range(12)]))


def _set_apart_on_paper(rendered: RenderedPostmortem) -> set[str]:
    """What the file says outside the order the page reads in: the head's
    written-by row, set round the masthead; a lead's words, beside the label
    that marks it; a link, as a reference's label and its value; and what a
    check's mark means, at the right margin beside its criterion."""
    return {rendered.head.written_by.said,
            *(lead.said.said for lead in rendered.leads),
            *(line.said for line in rendered.supporting.links),
            *(check.meaning for check in rendered.review.rows)}


def _it_does_not_say(unwanted: str) -> Assertion[bytes]:
    def assertion(pdf: bytes) -> bool:
        text = text_of(pdf)

        if unwanted in text:
            raise AssertionError(f"Expected the PDF not to say [{unwanted}], and it reads: {text}")

        return True

    return assertion


def _it_links_out_to(*expected: str) -> Assertion[bytes]:
    """Each address is a link out of the file, to itself."""
    def assertion(pdf: bytes) -> bool:
        linked = links_out(pdf)
        missing = [address for address in expected if address not in linked]

        if missing:
            raise AssertionError(f"Expected links out to {missing}, and the PDF links out "
                                 f"to {linked}.")

        return True

    return assertion


def _at_least_more_links_out_to(address: str, more: int, than: bytes) -> Assertion[bytes]:
    """The file links out to `address` at least `more` times more than `than`
    does - at least, because a link wrapped across two lines is two in the
    file."""
    def assertion(pdf: bytes) -> bool:
        expected = links_out(than).count(address) + more
        found = links_out(pdf).count(address)

        if found < expected:
            raise AssertionError(f"Expected at least {expected} links out to {address}, "
                                 f"and the PDF has {found}.")

        return True

    return assertion


def _one_more_link_out_to(address: str, than: bytes) -> Assertion[bytes]:
    """The file links out to `address` once more than `than` does."""
    def assertion(pdf: bytes) -> bool:
        expected = links_out(than).count(address) + 1
        found = links_out(pdf).count(address)

        if found != expected:
            raise AssertionError(f"Expected {expected} links out to {address}, and the PDF "
                                 f"has {found}.")

        return True

    return assertion


def _every_page_says(expected: str) -> Assertion[bytes]:
    def assertion(pdf: bytes) -> bool:
        pages = pages_of(pdf)
        missing = [number for number, page in enumerate(pages, start=1) if expected not in page]

        if len(pages) < 2 or missing:
            raise AssertionError(f"Expected each of more than one page to say [{expected}]; "
                                 f"{len(pages)} pages, pages {missing} do not.")

        return True

    return assertion


def _only_the_first_page_has_an_image() -> Assertion[bytes]:
    def assertion(pdf: bytes) -> bool:
        imaged = [number for number, page in enumerate(PdfReader(io.BytesIO(pdf)).pages, start=1)
                  if page.images]

        if imaged != [1]:
            raise AssertionError(f"Expected an image on the first page alone, "
                                 f"got one on pages {imaged}.")

        return True

    return assertion


def _opens_its_page(expected: str) -> Assertion[bytes]:
    """`expected` is the first thing set on its page under the running header:
    nothing above it there but what another page sets at the same height.

    What a case pinning a length to the foot of a page holds that length to.
    Once a change of layout moves the foot, the heading it was pinned for no
    longer opens a page, and the case fails saying so rather than passing on a
    layout it no longer tests."""
    def assertion(pdf: bytes) -> bool:
        pages = [[(text.strip(), round(baseline, 1)) for text, baseline in baselines_on(page)
                  if text.strip()]
                 for page in PdfReader(io.BytesIO(pdf)).pages]
        for number, pieces in enumerate(pages):
            at = next((baseline for text, baseline in pieces if expected in text), None)
            if at is None:
                continue
            elsewhere = {piece for other, others in enumerate(pages) if other != number
                         for piece in others}
            above = [text for text, baseline in pieces
                     if baseline > at and (text, baseline) not in elsewhere]
            if above:
                raise AssertionError(f"Expected [{expected}] to open its page under the running "
                                     f"header, and page {number + 1} sets {above} above it - "
                                     f"the length pinned for it no longer reaches the foot of "
                                     f"the page before, and wants pinning again.")

            return True

        raise AssertionError(f"Expected [{expected}] set on some page, and none sets it.")

    return assertion


def _a_link_out_to(address: str, covering: str) -> Assertion[bytes]:
    """Some link out to `address` covers `covering` and nothing beside it: the
    pieces of text set inside its rectangle say it, and only it."""
    def assertion(pdf: bytes) -> bool:
        covered = [" ".join(piece.text for piece in pieces_on(page)
                            if _inside(piece, link["/Rect"]))
                   for page in PdfReader(io.BytesIO(pdf)).pages
                   for link in (annotation.get_object() for annotation in page.get("/Annots", []))
                   if "/A" in link and link["/A"].get("/URI") == address]

        if covering not in covered:
            raise AssertionError(f"Expected a link out to {address} covering [{covering}] "
                                 f"alone, and the links out to it cover {covered}.")

        return True

    return assertion


def _inside(piece: Piece, rectangle: Any) -> bool:
    """Whether a piece of text sits inside a link's rectangle - its middle,
    across and up, since a link is drawn over its words' line rather than
    around their letters."""
    left, bottom, right, top = (float(each) for each in rectangle)
    return (left <= (piece.left + piece.right) / 2 <= right
            and bottom <= (piece.bottom + piece.top) / 2 <= top)


