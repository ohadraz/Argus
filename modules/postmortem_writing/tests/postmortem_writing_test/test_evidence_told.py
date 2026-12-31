"""The evidence as the model is shown it: each kind under its heading, each row
under its label, and what is said beneath them.

A case asserting that something is not said is here only where no other section
of the brief could say it; the others are `test_prompting`'s.
"""

from __future__ import annotations

from datetime import timedelta

import pytest
from argus_testkit import Assertion, Scenario, all_of
from core import parse_iso, to_iso
from evidence_contract import DeploymentComparison, FileRead, FileStatus
from fix_contract import CodeUse, FileAsItRan, OpenedPullRequest
from investigation_contract import ChannelReading
from mitigation_contract import ActionProgress, Verdict
from postmortem_writing import DeploymentChangesRecord, IncidentEvidence
from postmortem_writing.estimate import DemandLevels, LoadLevels
from postmortem_writing.evidence_told import the_evidence_told, the_headings_of
from postmortem_writing.log_groups import grouped

from postmortem_writing_test.framework.builders import (
    ONSET,
    a_candidate,
    a_change,
    a_log_of,
    a_measured_incident,
    a_timeline_entry,
    an_action,
    an_evidence_bundle,
)
from postmortem_writing_test.framework.telling import (
    does_not_say,
    says,
    says_on_one_line,
    says_once,
)

# What a change nobody is named for is said to be made by.
WHAT_AN_UNNAMED_ACTOR_IS_CALLED = "unnamed"

# A revision a file was read again at, as the brief names it: by its short form.
SOME_DEPLOYED_REVISION = "53f02e9f6cb774f7f5869637bcc879941dcbc82d"


@pytest.mark.unit
def test_the_model_is_shown_each_piece_of_evidence_under_its_label() -> None:
    some_message = "ERROR checkout"
    some_log_line = f"{to_iso(ONSET)} {some_message}"
    its_label = grouped(a_log_of(some_log_line), None, ONSET.date())[0].label

    Scenario() \
        .given(
            evidence := an_evidence_bundle(log_lines=[some_log_line])
        ) \
        .when(
            lambda: the_evidence_told(evidence, a_measured_incident())
        ) \
        .then(
            says(f"[{its_label}] {some_message}")
        )


@pytest.mark.unit
def test_the_model_is_shown_each_change_the_investigation_read() -> None:
    # A line saying two changes were read back, and never which, leaves the
    # model to guess at what a cause most often is. Each is shown whole - when,
    # what kind, to what, by whom and what it did - because those are the facts
    # a step of the cause would cite it for.
    some_reference = "checkout-fallback"
    some_summary = "turned the fallback off"
    some_actor = "some-engineer"
    some_change = a_change(reference=some_reference, summary=some_summary, actor=some_actor)

    Scenario() \
        .given(
            evidence := an_evidence_bundle(changes=[some_change])
        ) \
        .when(
            lambda: the_evidence_told(evidence, a_measured_incident())
        ) \
        .then(
            says_on_one_line("[P1]", to_iso(some_change.occurred_at), some_change.kind.value,
                             some_reference, some_summary, some_actor)
        )


@pytest.mark.unit
def test_each_figure_in_the_evidence_is_shown_with_its_name() -> None:
    # The name is the only way an answer can state a figure its evidence holds,
    # so the model reads every one with its name beside it.
    some_instant = "2026-09-02T11:59:00Z"

    Scenario() \
        .given(
            evidence := an_evidence_bundle(changes=[a_change(occurred_at=some_instant)])
        ) \
        .when(
            lambda: the_evidence_told(evidence, a_measured_incident())
        ) \
        .then(
            says_on_one_line("[P1]", f"{some_instant} {{P1.1}}")
        )


@pytest.mark.unit
def test_a_change_nobody_is_named_for_is_said_to_be_unnamed() -> None:
    # A change no one is named for is still a real change. Shown with a blank
    # where the name goes, it reads as one made by nobody - or by "None".
    Scenario() \
        .given(
            evidence := an_evidence_bundle(changes=[a_change(actor=None)])
        ) \
        .when(
            lambda: the_evidence_told(evidence, a_measured_incident())
        ) \
        .then(
            says_on_one_line("[P1]", WHAT_AN_UNNAMED_ACTOR_IS_CALLED)
        )


@pytest.mark.unit
def test_a_change_only_argus_read_made_after_the_investigation_s_reads_ended_is_told_so() -> None:
    # Told only that Argus alone found it, a write-up read the contrast as the
    # changes feed failing to return a flag made five minutes after the read
    # of it ended, and asked for the feed to be fixed.
    the_flag_only_argus_read = a_change(reference="an-unrelated-feature",
                                        occurred_at="2026-09-02T12:04:00Z")

    Scenario() \
        .given(
            evidence := an_evidence_bundle(
                changes=[the_flag_only_argus_read]
            ).model_copy(update={"changes_the_walk_alone_read": [the_flag_only_argus_read],
                                 "change_reading_ended": parse_iso("2026-09-02T11:59:00Z"),
                                 "deploys_reading": ChannelReading.READ})
        ) \
        .when(
            lambda: the_evidence_told(evidence, a_measured_incident())
        ) \
        .then(
            says_on_one_line("[P1]", "an-unrelated-feature",
                             "found only by Argus's read of the flag provider's history: "
                             "it came after 2026-09-02T11:59:00Z",
                             "where the investigation's reads of the changes ended")
        )


@pytest.mark.unit
def test_a_change_only_argus_read_made_by_the_end_of_the_investigation_s_reads_is_told_no_reason(
) -> None:
    # Whether a read should have returned it is not something the record
    # settles, so nothing is said of why.
    the_flag_only_argus_read = a_change(reference="an-unrelated-feature",
                                        occurred_at="2026-09-02T12:04:00Z")

    Scenario() \
        .given(
            evidence := an_evidence_bundle(
                changes=[the_flag_only_argus_read]
            ).model_copy(update={"changes_the_walk_alone_read": [the_flag_only_argus_read],
                                 "change_reading_ended": parse_iso("2026-09-02T12:30:00Z"),
                                 "deploys_reading": ChannelReading.READ})
        ) \
        .when(
            lambda: the_evidence_told(evidence, a_measured_incident())
        ) \
        .then(all_of(
            says_on_one_line("[P1]", "an-unrelated-feature",
                             "found only by Argus's read of the flag provider's history"),
            does_not_say("it came after")
        ))


@pytest.mark.unit
def test_the_model_is_shown_what_each_deployment_it_looked_into_changed() -> None:
    # What tells a broken configuration from bad code is inside the diff, and a
    # write-up never shown it hedges a cause the investigation read off the
    # commit. Every line as it was read, under the deployment's label.
    the_diff = ["Deployment of revision 7c3ca00 to io-shop, compared against 1a2b3c4 - "
                "the revision deployed before it.",
                "modified deploy/values-production.yaml",
                "  -  model: v1",
                "  +  model: v2"]

    Scenario() \
        .given(
            evidence := an_evidence_bundle(deployment_changes=[
                DeploymentChangesRecord(revision="7c3ca00", said=the_diff)])
        ) \
        .when(
            lambda: the_evidence_told(evidence, a_measured_incident())
        ) \
        .then(all_of(
            says_on_one_line("[D1]", "Deployment of revision 7c3ca00"),
            says("modified deploy/values-production.yaml", "-  model: v1", "+  model: v2")
        ))


@pytest.mark.unit
def test_an_incident_that_looked_into_no_deployment_is_shown_no_heading_for_one() -> None:
    # A heading over nothing tells the model there is something it has failed
    # to see.
    Scenario() \
        .given(
            evidence := an_evidence_bundle(deployment_changes=[])
        ) \
        .when(
            lambda: the_evidence_told(evidence, a_measured_incident())
        ) \
        .then(
            does_not_say("deployment it looked into")
        )


@pytest.mark.unit
def test_an_incident_argus_took_no_action_in_is_said_to_have_none() -> None:
    # A heading over nothing tells the model there is something it has failed
    # to see. And that nothing was done is itself what happened - left out, it
    # would be left to be guessed.
    Scenario() \
        .given(
            evidence := an_evidence_bundle(actions=[])
        ) \
        .when(
            lambda: the_evidence_told(evidence, a_measured_incident())
        ) \
        .then(
            says("Actions it took:\n  - none")
        )


@pytest.mark.unit
def test_no_change_listed_is_said_as_what_came_of_reading_each_kind() -> None:
    # "None" under the changes reads as asked and nothing there, and a model
    # told that writes "no change preceded the onset" of an incident whose
    # deploy history nobody asked. Said in the page's words, since two
    # spellings of one fact read as two facts.
    Scenario() \
        .given(
            evidence := an_evidence_bundle(changes=[]).model_copy(update={
                "deploys_reading": ChannelReading.NOT_ASKED,
                "flags_reading": ChannelReading.READ})
        ) \
        .when(
            lambda: the_evidence_told(evidence, a_measured_incident())
        ) \
        .then(
            says("Changes to production it read:\n"
                 "  - Deploys not read; flags read, none came back.")
        )


@pytest.mark.unit
def test_a_kind_of_change_with_no_row_is_said_beneath_the_rows_there_are() -> None:
    # A flag row alone says nothing of the deploys, and a model told only the
    # toggle writes that no deploy preceded the onset - of an incident whose
    # deploy history nobody asked. The last line under the changes says so,
    # in the page's words.
    Scenario() \
        .given(
            evidence := an_evidence_bundle(changes=[a_change()]).model_copy(update={
                "deploys_reading": ChannelReading.NOT_ASKED,
                "flags_reading": ChannelReading.READ})
        ) \
        .when(
            lambda: the_evidence_told(evidence, a_measured_incident())
        ) \
        .then(
            says("  - Deploys not read.\n"
                 "\n"
                 "Log lines it read, one per message:")
        )


@pytest.mark.unit
def test_no_log_line_listed_is_said_as_what_came_of_reading_the_logs() -> None:
    Scenario() \
        .given(
            evidence := an_evidence_bundle(log_lines=[]).model_copy(update={
                "logs_reading": ChannelReading.UNANSWERED})
        ) \
        .when(
            lambda: the_evidence_told(evidence, a_measured_incident())
        ) \
        .then(
            says("Log lines it read, one per message:\n"
                 "  - Asked for; no answer came back.")
        )


@pytest.mark.unit
@pytest.mark.parametrize(("pull_request", "heading"), [
    (OpenedPullRequest(number=7, url="https://github.invalid/ohadraz/io-shop/pull/7",
                       branch="argus/fix-abc"),
     "What Code-Fix read in the source and proposed, in Code-Fix's words - nothing ran its "
     "test or its fix, and what it claims is not what happened unless a row of the record "
     "shows it:"),
    (None,
     "What Code-Fix read in the source, in Code-Fix's words - nothing ran to check it, and "
     "what it claims is not what happened unless a row of the record shows it:")
], ids=["proposed", "nothing-proposed"])
def test_the_model_is_shown_what_code_fix_read_in_the_source_as_a_reading_nothing_ran(
        pull_request: OpenedPullRequest | None, heading: str) -> None:
    # The mechanism, as Code-Fix read it off the code - and said to be a
    # reading, since nothing ran it: a cause resting on it rests on that.
    # Nothing ran the test or the fix either, and an explanation that said its
    # test fails was repeated as fact - so the heading says so of both, where
    # there are both. And whose words they are: its "samples stop while the
    # shop keeps serving" came back as the chain's own claim. "Proposed" only
    # where something was: said of a fix nobody opened, it was false.
    some_reading = "v2's vocabulary is lowercase, and the categoriser does not lowercase"

    Scenario() \
        .given(
            evidence := an_evidence_bundle(fix_explanation=some_reading,
                                           pull_request=pull_request)
        ) \
        .when(
            lambda: the_evidence_told(evidence, a_measured_incident())
        ) \
        .then(all_of(
            says_on_one_line("[F1]", some_reading),
            says(heading)
        ))


@pytest.mark.unit
def test_what_code_fix_read_is_asked_to_be_said_no_wider_than_it_read_it() -> None:
    # Two ways a write-up said Code-Fix's reading more absolutely than it was
    # given: "nothing in main does that" became "nothing in the running code
    # works it out", and "by default it only reports" became "report-only".
    Scenario() \
        .given(
            evidence := an_evidence_bundle(fix_explanation="dont care")
        ) \
        .when(
            lambda: the_evidence_told(evidence, a_measured_incident())
        ) \
        .then(
            says("Say what the files Code-Fix read do, with the conditions it gives - a "
                 "default as a default, never as all it does - and no wider: 'nothing in the "
                 "files it read', never 'nothing in the code'.")
        )


@pytest.mark.unit
def test_the_candidates_are_shown_as_the_investigator_s_words_and_never_to_be_cited() -> None:
    # "The shop itself kept serving normally" was a candidate's, written before
    # anything was tried, and came back in the root cause as what happened. And
    # a header saying "cite them" had a step cite one, which the check refuses -
    # a refused answer bought for every write-up that took the header at its word.
    Scenario() \
        .given(
            evidence := an_evidence_bundle(candidates=[a_candidate("dont care")])
        ) \
        .when(
            lambda: the_evidence_told(evidence, a_measured_incident())
        ) \
        .then(
            says("Candidates it considered, in the Investigator's words - name them by "
                 "their labels, but cite none; what they claim is not what happened unless a "
                 "row of the record shows it:")
        )


@pytest.mark.unit
def test_a_revision_code_fix_names_is_tied_to_the_diff_that_shows_it() -> None:
    # Code-Fix read main, and said the deployed revision was one it had not
    # read. A write-up then asked somebody to check which key that revision
    # uses, though D1 - its own diff - shows it: the model had the reading and
    # the diff, and nothing between them said they were about one revision.
    some_revision = "53f02e9a1b2c3d4e5f60718293a4b5c6d7e8f901"

    Scenario() \
        .given(
            evidence := an_evidence_bundle(
                fix_explanation=f"Revision {some_revision[:7]} is not in main's history and I "
                                f"have not read it.",
                deployment_changes=[DeploymentChangesRecord(revision=some_revision,
                                                            said=["+ portName: http-metrics"])])
        ) \
        .when(
            lambda: the_evidence_told(evidence, a_measured_incident())
        ) \
        .then(
            says_on_one_line("[F1] names revision", some_revision[:7], "[D1]",
                             "say what it shows rather than ask for it to be checked")
        )


@pytest.mark.unit
def test_a_revision_code_fix_names_both_ways_is_tied_to_its_diff_once() -> None:
    # F1 named the revision whole and by its short form, and the brief tied it
    # to D1 twice, one sentence for each spelling: a reader told one thing
    # twice looks for the difference between the two.
    some_revision = "c3c36da3c66c07707f227b7e70b26813083061f3"

    Scenario() \
        .given(
            evidence := an_evidence_bundle(
                fix_explanation=f"Revision {some_revision} is not in main's history, and "
                                f"{some_revision[:7]} renamed the port.",
                deployment_changes=[DeploymentChangesRecord(revision=some_revision,
                                                            said=["+ portName: http-metrics"])])
        ) \
        .when(
            lambda: the_evidence_told(evidence, a_measured_incident())
        ) \
        .then(
            says_once("[D1] is that revision's own diff")
        )


@pytest.mark.unit
def test_a_reading_naming_no_revision_a_diff_was_read_for_is_tied_to_none() -> None:
    Scenario() \
        .given(
            evidence := an_evidence_bundle(
                fix_explanation="The scrape config selects the port by its old name.",
                deployment_changes=[DeploymentChangesRecord(
                    revision="53f02e9a1b2c3d4e5f60718293a4b5c6d7e8f901",
                    said=["+ portName: http-metrics"])])
        ) \
        .when(
            lambda: the_evidence_told(evidence, a_measured_incident())
        ) \
        .then(
            does_not_say("[F1] names revision")
        )


@pytest.mark.unit
def test_a_revision_code_fix_names_whose_read_compared_nothing_is_tied_to_no_diff() -> None:
    # "[D1] is that revision's own diff" said of a deployment nothing was
    # compared for would ask the model to say what a diff shows that nobody
    # read.
    some_revision = "53f02e9a1b2c3d4e5f60718293a4b5c6d7e8f901"

    Scenario() \
        .given(
            evidence := an_evidence_bundle(
                fix_explanation=f"Revision {some_revision[:7]} is not in main's history and I "
                                f"have not read it.",
                deployment_changes=[DeploymentChangesRecord(
                    revision=some_revision, said=["dont care"],
                    comparison=DeploymentComparison.NOTHING_BEFORE_IT, service="io-shop")])
        ) \
        .when(
            lambda: the_evidence_told(evidence, a_measured_incident())
        ) \
        .then(
            does_not_say("[F1] names revision")
        )


@pytest.mark.unit
def test_a_revision_deployed_again_with_other_settings_has_a_diff_to_point_at() -> None:
    # The change of revision before the settings was compared, and its diff is that
    # revision's own.
    some_revision = "53f02e9a1b2c3d4e5f60718293a4b5c6d7e8f901"

    Scenario() \
        .given(
            evidence := an_evidence_bundle(
                fix_explanation=f"Revision {some_revision[:7]} is not in main's history and I "
                                f"have not read it.",
                deployment_changes=[DeploymentChangesRecord(
                    revision=some_revision, said=["dont care"],
                    comparison=DeploymentComparison.SAME_REVISION, service="io-shop",
                    files=[FileRead(path="dont-care", status=FileStatus.MODIFIED)])])
        ) \
        .when(
            lambda: the_evidence_told(evidence, a_measured_incident())
        ) \
        .then(
            says_once("[D1] is that revision's own diff")
        )


@pytest.mark.unit
def test_settings_changed_with_no_revision_compared_are_no_diff_to_point_at() -> None:
    some_revision = "53f02e9a1b2c3d4e5f60718293a4b5c6d7e8f901"

    Scenario() \
        .given(
            evidence := an_evidence_bundle(
                fix_explanation=f"Revision {some_revision[:7]} is not in main's history and I "
                                f"have not read it.",
                deployment_changes=[DeploymentChangesRecord(
                    revision=some_revision, said=["dont care"],
                    comparison=DeploymentComparison.SAME_REVISION, service="io-shop")])
        ) \
        .when(
            lambda: the_evidence_told(evidence, a_measured_incident())
        ) \
        .then(
            does_not_say("[F1] names revision")
        )


@pytest.mark.unit
def test_a_reading_of_a_branch_that_does_not_hold_what_ran_says_what_merging_it_changes() -> None:
    # Production ran a revision deployed from a branch never merged into the one
    # Code-Fix read. The write-up's thinking saw it and its answer dropped it:
    # nothing it was shown said what follows - that merged, the fix changes what
    # runs only once a deploy carries it.
    Scenario() \
        .given(
            evidence := an_evidence_bundle(fix_explanation="dont care").model_copy(
                update={"fix_branch_read": "main", "fix_holds_what_ran": False})
        ) \
        .when(
            lambda: the_evidence_told(evidence, a_measured_incident())
        ) \
        .then(
            says("[F1] was written against main, which does not contain the revision "
                 "running when the alert fired: merged, its fix changes what runs only "
                 "once a deploy carries it.")
        )


@pytest.mark.unit
@pytest.mark.parametrize("holds_what_ran", [True, None], ids=["holds-it", "not-established"])
def test_a_reading_whose_branch_holds_what_ran_or_is_not_known_to_says_nothing(
        *, holds_what_ran: bool | None) -> None:
    # The ordinary case says nothing, and so does one nobody established: the
    # note would be a claim the record does not make.
    Scenario() \
        .given(
            evidence := an_evidence_bundle(fix_explanation="dont care").model_copy(
                update={"fix_branch_read": "main", "fix_holds_what_ran": holds_what_ran})
        ) \
        .when(
            lambda: the_evidence_told(evidence, a_measured_incident())
        ) \
        .then(
            does_not_say("does not contain the revision running")
        )


@pytest.mark.unit
def test_a_file_as_it_ran_is_shown_whole_under_a_heading_saying_what_it_is() -> None:
    Scenario() \
        .given(
            evidence := an_evidence_bundle(fix_explanation="dont care").model_copy(
                update={"files_as_they_ran": [FileAsItRan(
                    path="deploy/scrape.yaml", revision=SOME_DEPLOYED_REVISION,
                    as_read=False, content="selector:\n  port: metrics\n")]})
        ) \
        .when(
            lambda: the_evidence_told(evidence, a_measured_incident())
        ) \
        .then(all_of(
            says("What ran, read at the revision running when the alert fired:"),
            says_on_one_line("[S1]", "deploy/scrape.yaml at 53f02e9"),
            says("port: metrics")
        ))


@pytest.mark.unit
def test_a_file_as_it_ran_that_is_what_code_fix_read_is_said_beneath_it_and_not_shown() -> None:
    # Nothing to show: what Code-Fix read is what ran, and saying so settles
    # the reading as well as the file would. Said as the files it names, not
    # ones it read: it is told every file its reading names, and one it saw
    # only three search lines of was said to have been read.
    Scenario() \
        .given(
            evidence := an_evidence_bundle(fix_explanation="dont care").model_copy(
                update={"fix_branch_read": "main",
                        "files_as_they_ran": [FileAsItRan(
                            path="deploy/scrape.yaml", revision=SOME_DEPLOYED_REVISION,
                            as_read=True, content=None)]})
        ) \
        .when(
            lambda: the_evidence_told(evidence, a_measured_incident())
        ) \
        .then(all_of(
            says("[F1] names deploy/scrape.yaml on main as it was at 53f02e9, which ran. "
                 "What [F1] says of that file holds for what ran; what it says of the "
                 "rest of main does not."),
            does_not_say("What ran, read at the revision")
        ))


@pytest.mark.unit
def test_what_code_fix_says_of_files_that_ran_is_said_to_hold_for_those_files_alone() -> None:
    # Told only that the reading stood for what ran, a write-up carried
    # Code-Fix's "nothing in main does that" - said of the whole branch - over
    # to the running revision: "nothing in the running code works it out".
    Scenario() \
        .given(
            evidence := an_evidence_bundle(fix_explanation="dont care").model_copy(
                update={"fix_branch_read": "main",
                        "files_as_they_ran": [
                            FileAsItRan(path="src/io_shop/spend_summary.py",
                                        revision=SOME_DEPLOYED_REVISION, as_read=True,
                                        content=None),
                            FileAsItRan(path="src/io_shop/accounts.py",
                                        revision=SOME_DEPLOYED_REVISION, as_read=True,
                                        content=None)]})
        ) \
        .when(
            lambda: the_evidence_told(evidence, a_measured_incident())
        ) \
        .then(
            says("What [F1] says of those files holds for what ran; what it says of the "
                 "rest of main does not.")
        )


@pytest.mark.unit
def test_the_uses_outside_the_patch_stand_where_code_fix_says_otherwise_of_them() -> None:
    # The reading is Code-Fix's words and the rows are the code's: where the two
    # disagree about one of those lines, the write-up is told which stands.
    Scenario() \
        .given(
            evidence := an_evidence_bundle(fix_explanation="dont care").model_copy(
                update={"uses_outside": [
                    CodeUse(name="total_this_month_cents",
                            path="src/io_shop/spend_reconciliation.py", line=109,
                            function="reconcile_monthly_totals",
                            does="compares it with _bought_this_month(account)")]})
        ) \
        .when(
            lambda: the_evidence_told(evidence, a_measured_incident())
        ) \
        .then(all_of(
            says("How the code outside Code-Fix's patch uses what it changes, read off the "
                 "code by Argus:"),
            says("Where [F1] says otherwise of these lines, they stand.")
        ))


@pytest.mark.unit
def test_a_confirmed_demand_saturation_is_told_the_load_against_its_cpu_is_the_root_cause(
) -> None:
    # Two answers to why the load used up the CPU - capacity sized for less, and
    # the cost of each request - and a write-up told to follow the one leading
    # to the fault followed Code-Fix's reading, which calls itself the fault.
    # What changed was the load: the record confirmed it, and adding capacity
    # ended it.
    Scenario() \
        .given(
            evidence := an_evidence_bundle(
                candidates=[a_candidate("dont care", failure_mode="demand-saturation",
                                        tested=True, result="confirmed")]),
            measured := a_measured_incident(demand=DemandLevels(
                requests=LoadLevels(before=1200, while_broken=4200, at_its_highest=5400),
                cpu_share=LoadLevels(before=0.25, while_broken=0.8, at_its_highest=1.0)))
        ) \
        .when(
            lambda: the_evidence_told(evidence, measured)
        ) \
        .then(all_of(
            says("What the metrics show of the confirmed cause [C1], measured by Argus:"),
            says("The record confirmed [C1]: the load outgrew the CPU the service had, and "
                 "adding capacity ended it. What changed before it began was the load, not "
                 "the service, so the load against that CPU is the root cause; a reading that "
                 "would make requests cheaper is at most a contributing factor.")
        ))


@pytest.mark.unit
@pytest.mark.parametrize("cpu_share", [
    LoadLevels(before=0.2, while_broken=0.3, at_its_highest=0.35),
    None
], ids=["never-at-its-limit", "never-read"])
def test_a_saturation_whose_cpu_never_reached_its_limit_is_not_told_it_was_the_cpu(
        cpu_share: LoadLevels | None) -> None:
    # Adding capacity ends a saturation of any kind, so a recovery does not say
    # which capacity ran out. Told it was the CPU, a write-up would name a root
    # cause the row above the sentence says otherwise of, or one nobody read.
    Scenario() \
        .given(
            evidence := an_evidence_bundle(
                candidates=[a_candidate("dont care", failure_mode="demand-saturation",
                                        tested=True, result="confirmed")]),
            measured := a_measured_incident(demand=DemandLevels(
                requests=LoadLevels(before=1200, while_broken=4200, at_its_highest=5400),
                cpu_share=cpu_share))
        ) \
        .when(
            lambda: the_evidence_told(evidence, measured)
        ) \
        .then(all_of(
            says("The record confirmed [C1]: the load outgrew the capacity the service had, and "
                 "adding capacity ended it. What changed before it began was the load, not "
                 "the service, so the load against that capacity is the root cause; a reading "
                 "that would make requests cheaper is at most a contributing factor."),
            does_not_say("the CPU the service had"),
            does_not_say("against that CPU")
        ))


@pytest.mark.unit
def test_a_demand_saturation_confirmed_after_another_cause_is_named_by_its_own_label() -> None:
    # The confirmed one, wherever the investigation ranked it: a flapping
    # autoscaler's walk refutes its own cause first and confirms the load second.
    Scenario() \
        .given(
            evidence := an_evidence_bundle(
                candidates=[a_candidate("dont care", failure_mode="autoscaling-pathology",
                                        tested=True, result="refuted"),
                            a_candidate("dont care", failure_mode="demand-saturation",
                                        tested=True, result="confirmed")]),
            measured := a_measured_incident(demand=DemandLevels(
                requests=LoadLevels(before=1200, while_broken=4200, at_its_highest=5400),
                cpu_share=None))
        ) \
        .when(
            lambda: the_evidence_told(evidence, measured)
        ) \
        .then(all_of(
            says("What the metrics show of the confirmed cause [C2], measured by Argus:"),
            says("The record confirmed [C2]: the load outgrew the capacity the service had")
        ))


@pytest.mark.unit
@pytest.mark.parametrize(("failure_mode", "result", "demand"), [
    ("feature-flag-toggle", "confirmed",
     DemandLevels(requests=LoadLevels(before=1200, while_broken=4200, at_its_highest=5400),
                  cpu_share=None)),
    ("demand-saturation", None,
     DemandLevels(requests=LoadLevels(before=1200, while_broken=4200, at_its_highest=5400),
                  cpu_share=None)),
    ("demand-saturation", "confirmed", None)
], ids=["another-mode-confirmed", "never-confirmed", "no-load-measured"])
def test_the_load_is_measured_only_for_a_confirmed_demand_saturation_it_was_read_for(
        failure_mode: str, result: str | None, demand: DemandLevels | None) -> None:
    # Elsewhere the load is no cause anything confirmed, and its rows would be
    # evidence for a claim nobody made - and a write-up that read no load has
    # none to show.
    Scenario() \
        .given(
            evidence := an_evidence_bundle(
                candidates=[a_candidate("dont care", failure_mode=failure_mode,
                                        tested=result is not None, result=result)]),
            measured := a_measured_incident(demand=demand)
        ) \
        .when(
            lambda: the_evidence_told(evidence, measured)
        ) \
        .then(all_of(
            does_not_say("What the metrics show of the confirmed cause"),
            does_not_say("is the root cause; a reading that would make requests cheaper")
        ))


@pytest.mark.unit
def test_the_uses_outside_the_patch_are_said_to_be_read_on_the_branch_code_fix_read() -> None:
    # They were read on main, and a write-up applied them to what ran.
    Scenario() \
        .given(
            evidence := an_evidence_bundle(fix_explanation="dont care").model_copy(
                update={"fix_branch_read": "main",
                        "uses_outside": [CodeUse(name="total_this_month_cents",
                                                 path="src/io_shop/spend_reconciliation.py",
                                                 line=109, function=None, does="returns it")]})
        ) \
        .when(
            lambda: the_evidence_told(evidence, a_measured_incident())
        ) \
        .then(
            says("How the code outside Code-Fix's patch uses what it changes, read on main "
                 "by Argus:")
        )


@pytest.mark.unit
@pytest.mark.parametrize(("ran_as_read", "said"), [
    ((True, True),
     "src/io_shop/spend_reconciliation.py and src/io_shop/spend_summary.py are on main as "
     "they were at 53f02e9, which ran: what these lines say of them holds for what ran."),
    ((True, False),
     "src/io_shop/spend_reconciliation.py is on main as it was at 53f02e9, which ran: what "
     "these lines say of it holds for what ran; what they say of src/io_shop/spend_summary.py "
     "is not known to."),
    ((False, False),
     "These lines were read on main, not at 53f02e9, which ran: what they say is not known "
     "to hold for what ran.")
], ids=["all-as-they-ran", "some", "none"])
def test_what_the_uses_outside_the_patch_say_holds_for_what_ran_where_their_files_did(
        ran_as_read: tuple[bool, bool], said: str) -> None:
    # True of the revision that ran only where a file ran as main holds it. A
    # write-up applied these lines to what ran, true that once because nothing
    # else had changed. A file is named once however many of its lines are rows.
    reconciliation, summary = "src/io_shop/spend_reconciliation.py", "src/io_shop/spend_summary.py"
    uses = [CodeUse(name="total_this_month_cents", path=path, line=line, function=None,
                    does="returns it", revision=SOME_DEPLOYED_REVISION, as_read=as_read)
            for path, line, as_read in ((reconciliation, 9, ran_as_read[0]),
                                        (reconciliation, 12, ran_as_read[0]),
                                        (summary, 47, ran_as_read[1]))]

    Scenario() \
        .given(
            evidence := an_evidence_bundle(fix_explanation="dont care").model_copy(
                update={"fix_branch_read": "main", "uses_outside": uses})
        ) \
        .when(
            lambda: the_evidence_told(evidence, a_measured_incident())
        ) \
        .then(
            says(said)
        )


@pytest.mark.unit
def test_uses_outside_the_patch_compared_with_no_revision_say_nothing_of_what_ran() -> None:
    # No revision known to have run is nothing to hold for, as with what
    # Code-Fix read.
    Scenario() \
        .given(
            evidence := an_evidence_bundle(fix_explanation="dont care").model_copy(
                update={"fix_branch_read": "main",
                        "uses_outside": [CodeUse(name="total_this_month_cents",
                                                 path="src/io_shop/spend_reconciliation.py",
                                                 line=109, function=None, does="returns it")]})
        ) \
        .when(
            lambda: the_evidence_told(evidence, a_measured_incident())
        ) \
        .then(all_of(
            does_not_say("what these lines say"),
            does_not_say("These lines were read on")
        ))


@pytest.mark.unit
def test_an_incident_code_fix_said_nothing_of_is_shown_no_heading_for_it() -> None:
    Scenario() \
        .given(
            evidence := an_evidence_bundle(fix_explanation=None)
        ) \
        .when(
            lambda: the_evidence_told(evidence, a_measured_incident())
        ) \
        .then(
            does_not_say("nothing ran it")
        )


@pytest.mark.unit
def test_a_line_that_formed_candidates_names_them_by_their_labels() -> None:
    # Said in full, the line repeats each candidate word for word, and the model
    # reads every one twice - once in the narration, once under its own label -
    # with nothing to say the two are one. Named by label, each is said once,
    # beside its confidence and what became of it. The second is not the
    # second candidate listed: a later round's best sorts between the two.
    some_candidate = "the checkout-fallback flag was disabled"
    some_other_candidate = "the noon deploy broke checkout"
    some_later_candidate = "the cache failed over"
    a_line_said_in_full = a_timeline_entry(
        f"Formed two candidate causes, best first: {some_candidate}; {some_other_candidate}"
    ).model_copy(update={"candidates": [0, 2]})

    Scenario() \
        .given(
            evidence := an_evidence_bundle(
                timeline=[a_line_said_in_full],
                candidates=[a_candidate(some_candidate),
                            a_candidate(some_later_candidate),
                            a_candidate(some_other_candidate)])
        ) \
        .when(
            lambda: the_evidence_told(evidence, a_measured_incident())
        ) \
        .then(all_of(
            says_on_one_line("[T1]", "C1, C3"),
            says_once(some_candidate),
            says_once(some_other_candidate)
        ))


@pytest.mark.unit
def test_candidates_blaming_the_same_move_are_shown_once_under_both_labels() -> None:
    # One cause shown twice reads as two. Shown once, under both labels, with
    # each candidate in its own words, mode and confidence - the lead's alone
    # read as the row's - and the verdict said as the tested one's on the line
    # of the one that was not, as the page says it.
    #
    # Read as different kinds of failure, they are not one cause counted
    # twice, and the heading says so. Told only that they blamed the same move,
    # a write-up said the Investigator "gave the same flag change as two
    # separate candidates", of two readings the rest of it rested on telling
    # apart - one is why the totals already written needed repairing.
    Scenario() \
        .given(
            evidence := an_evidence_bundle(candidates=[
                a_candidate("the model was upgraded", subject="categoriser.model",
                            from_state="v1", to_state="v2", confidence=0.8,
                            failure_mode="output-quality-degradation",
                            tested=True, result=Verdict.CONFIRMED),
                a_candidate("an alternative reading", subject="categoriser.model",
                            from_state="v1", to_state="v2", confidence=0.3,
                            failure_mode="config-induced-failure")])
        ) \
        .when(
            lambda: the_evidence_told(evidence, a_measured_incident())
        ) \
        .then(all_of(
            says_on_one_line("[C1, also C2] Candidates blaming the same move of "
                             "categoriser.model, each reading it as a different kind of "
                             "failure - different accounts of what it did, not one cause "
                             "counted twice - each in its own words:"),
            says_on_one_line("C1: the model was upgraded [output-quality-degradation, "
                             "confidence 0.8", ", confirmed]"),
            says_on_one_line("C2: an alternative reading [config-induced-failure, "
                             "confidence 0.3", ", confirmed, as tested for C1]")
        ))


@pytest.mark.unit
def test_candidates_reading_the_same_move_alike_are_still_each_shown() -> None:
    # Agreeing on the failure is not saying the same thing: each is said in its
    # own words and confidence, and the lead's verdict credited to the test
    # that reached it when that test was another's. Nor are they different
    # accounts, so the heading does not say they are.
    Scenario() \
        .given(
            evidence := an_evidence_bundle(candidates=[
                a_candidate("the model was upgraded", subject="categoriser.model",
                            from_state="v1", to_state="v2", confidence=0.8,
                            failure_mode="output-quality-degradation"),
                a_candidate("an alternative reading", subject="categoriser.model",
                            from_state="v1", to_state="v2", confidence=0.3,
                            failure_mode="output-quality-degradation",
                            tested=True, result=Verdict.CONFIRMED)])
        ) \
        .when(
            lambda: the_evidence_told(evidence, a_measured_incident())
        ) \
        .then(all_of(
            says_on_one_line("[C1, also C2] Candidates blaming the same move of "
                             "categoriser.model, each in its own words:"),
            says_on_one_line("C1: the model was upgraded [output-quality-degradation, "
                             "confidence 0.8", ", confirmed, as tested for C2]"),
            says_on_one_line("C2: an alternative reading [output-quality-degradation, "
                             "confidence 0.3", ", confirmed]")
        ))


@pytest.mark.unit
def test_candidates_some_reading_one_move_alike_are_not_said_to_all_differ() -> None:
    # Three on one move, two of them alike: "each reading it as a different
    # kind of failure" is false of the two, and "not one cause counted twice"
    # of them is what the heading would be denying for no reason. So the
    # heading says they differ only where every one does.
    Scenario() \
        .given(
            evidence := an_evidence_bundle(candidates=[
                a_candidate("the model was upgraded", subject="categoriser.model",
                            from_state="v1", to_state="v2", confidence=0.6,
                            failure_mode="output-quality-degradation"),
                a_candidate("an alternative reading", subject="categoriser.model",
                            from_state="v1", to_state="v2", confidence=0.3,
                            failure_mode="config-induced-failure"),
                a_candidate("a third reading", subject="categoriser.model",
                            from_state="v1", to_state="v2", confidence=0.1,
                            failure_mode="output-quality-degradation")])
        ) \
        .when(
            lambda: the_evidence_told(evidence, a_measured_incident())
        ) \
        .then(
            says_on_one_line("Candidates blaming the same move of categoriser.model, "
                             "each in its own words:")
        )


@pytest.mark.unit
def test_candidates_of_one_cause_none_tested_are_each_said_never_tried() -> None:
    # No test, so no test to credit: each line says what its row says.
    Scenario() \
        .given(
            evidence := an_evidence_bundle(candidates=[
                a_candidate("the model was upgraded", subject="categoriser.model",
                            from_state="v1", to_state="v2"),
                a_candidate("an alternative reading", subject="categoriser.model",
                            from_state="v1", to_state="v2")])
        ) \
        .when(
            lambda: the_evidence_told(evidence, a_measured_incident())
        ) \
        .then(all_of(
            says_on_one_line("C1: the model was upgraded [", "never tried]"),
            says_on_one_line("C2: an alternative reading [", "never tried]"),
            does_not_say("as tested for")
        ))


@pytest.mark.unit
def test_an_investigation_that_named_no_cause_is_told_the_document_says_so_itself() -> None:
    # The tool leaves the cause fields out, and the other fields' descriptions
    # still speak of the root cause: a model not told who writes it is left to
    # guess.
    Scenario() \
        .given(
            evidence := an_evidence_bundle(candidates=[
                a_candidate("no cause determined for HighErrorRate on io-shop",
                            confidence=None).model_copy(update={"failure_mode": None})])
        ) \
        .when(
            lambda: the_evidence_told(evidence, a_measured_incident())
        ) \
        .then(
            says("No candidate names a cause", "you are not asked for either")
        )


@pytest.mark.unit
@pytest.mark.parametrize("evidence", [
    pytest.param(an_evidence_bundle(candidates=[
        a_candidate("no cause determined", confidence=None).model_copy(
            update={"failure_mode": None}),
        a_candidate("the flag was switched on")]),
        id="one names a cause"),
    pytest.param(an_evidence_bundle(disproven=True, candidates=[
        a_candidate("the alarm was disproven", confidence=None).model_copy(
            update={"failure_mode": None})]),
        id="disproven")
])
def test_an_investigation_that_named_a_cause_or_disproved_the_alarm_is_never_told_none_was(
        evidence: IncidentEvidence) -> None:
    # Where one candidate names a cause the model is asked for it, and a
    # disproven alarm's cause sentence says why it was false.
    Scenario() \
        .when(
            lambda: the_evidence_told(evidence, a_measured_incident())
        ) \
        .then(
            does_not_say("No candidate names a cause")
        )


@pytest.mark.unit
def test_an_action_never_performed_is_listed_apart_from_the_actions_taken() -> None:
    # "Actions it took:" heading a line that says "Did not" is the brief saying
    # both. Listed under its own heading, under the label the page gives it.
    Scenario() \
        .given(
            evidence := an_evidence_bundle(actions=[
                an_action("Did not roll back the deployment of io-shop",
                          verdict=Verdict.PLATFORM_UNREACHABLE,
                          standing="nothing was changed",
                          has_a_way_back=False).model_copy(
                    update={"progress": ActionProgress.NOT_PERFORMED}),
                an_action("Reverted the feature flag some-flag", verdict=Verdict.CONFIRMED)])
        ) \
        .when(
            lambda: the_evidence_told(evidence, a_measured_incident())
        ) \
        .then(all_of(
            says("Actions it took:\n  - [M2] Reverted the feature flag some-flag"),
            says("Actions it reached for and did not take:\n  - [M1] Did not roll back the "
                 "deployment of io-shop - platform-unreachable, nothing was changed")))


@pytest.mark.unit
def test_an_action_says_the_candidate_it_was_for() -> None:
    # Under the label the candidate's row goes by. Nothing else in the brief
    # says it: the move to mitigating names no candidate, and a write-up left
    # to guess credited a rollback refused for the third candidate to the
    # leading one - and said the third was never acted on.
    Scenario() \
        .given(
            evidence := an_evidence_bundle(actions=[
                an_action("Did not roll back the deployment of io-shop",
                          verdict=Verdict.ESCALATED,
                          standing="nothing was changed",
                          has_a_way_back=False).model_copy(
                    update={"progress": ActionProgress.NOT_PERFORMED, "candidate": 3})])
        ) \
        .when(
            lambda: the_evidence_told(evidence, a_measured_incident())
        ) \
        .then(
            says("  - [M1] Did not roll back the deployment of io-shop for [C3] - escalated, "
                 "nothing was changed"))


@pytest.mark.unit
@pytest.mark.parametrize("progress", [ActionProgress.CLAIMED, ActionProgress.UNKNOWN],
                         ids=["claimed", "unknown"])
def test_an_action_nobody_can_account_for_is_listed_apart_from_both(
        progress: ActionProgress) -> None:
    # A claim nobody answered under "Actions it took:" is the brief saying it
    # was done, and under "did not take" that it was not. Nobody knows either.
    Scenario() \
        .given(
            evidence := an_evidence_bundle(actions=[
                an_action("Reverted the feature flag some-flag", verdict=Verdict.CONFIRMED),
                an_action("Reverting other-flag",
                          standing="not known whether it was made").model_copy(
                    update={"progress": progress})])
        ) \
        .when(
            lambda: the_evidence_told(evidence, a_measured_incident())
        ) \
        .then(all_of(
            says("Actions it took:\n  - [M1] Reverted the feature flag some-flag"),
            says("Actions it reached for that nobody can say were taken:\n"
                 "  - [M2] Reverting other-flag (can be put back) - no verdict recorded, "
                 "not known whether it was made"),
            does_not_say("did not take")))


@pytest.mark.unit
@pytest.mark.parametrize("progress", [ActionProgress.CLAIMED, ActionProgress.UNKNOWN],
                         ids=["claimed", "unknown"])
def test_an_incident_whose_only_action_nobody_can_account_for_is_not_said_to_have_taken_none(
        progress: ActionProgress) -> None:
    # "Actions it took: - none" above it says nothing was done, which nobody
    # knows. The heading goes rather than say it.
    Scenario() \
        .given(
            evidence := an_evidence_bundle(actions=[
                an_action("Reverting other-flag").model_copy(update={"progress": progress})])
        ) \
        .when(
            lambda: the_evidence_told(evidence, a_measured_incident())
        ) \
        .then(all_of(
            does_not_say("Actions it took:"),
            says("Actions it reached for that nobody can say were taken:\n"
                 "  - [M1] Reverting other-flag")))


@pytest.mark.unit
def test_an_incident_whose_every_action_was_not_performed_took_none() -> None:
    # Where every action ended before its write, "none" is true and is said.
    Scenario() \
        .given(
            evidence := an_evidence_bundle(actions=[
                an_action("Did not roll back the deployment of io-shop").model_copy(
                    update={"progress": ActionProgress.NOT_PERFORMED})])
        ) \
        .when(
            lambda: the_evidence_told(evidence, a_measured_incident())
        ) \
        .then(
            says("Actions it took:\n  - none")
        )


@pytest.mark.unit
def test_an_incident_whose_every_action_was_performed_has_no_list_of_actions_not_taken() -> None:
    # A heading with nothing under it reads as a section the model must fill.
    Scenario() \
        .given(
            evidence := an_evidence_bundle(actions=[an_action("dont care")])
        ) \
        .when(
            lambda: the_evidence_told(evidence, a_measured_incident())
        ) \
        .then(all_of(
            does_not_say("did not take"),
            does_not_say("nobody can say")))


@pytest.mark.unit
def test_where_a_person_wrote_the_brief_says_a_message_never_stops_a_running_step() -> None:
    # Not told how a message is taken in, write-ups read the steps after a
    # person's report as Argus pressing on regardless of it.
    Scenario() \
        .given(
            evidence := an_evidence_bundle(people_wrote=True)
        ) \
        .when(
            lambda: the_evidence_told(evidence, a_measured_incident())
        ) \
        .then(
            says("\nA person's message never stops a step already running: between steps, "
                 "Argus starts no new one while a message waits to be answered.\n")
        )


@pytest.mark.unit
def test_where_nobody_wrote_the_brief_says_nothing_of_messages() -> None:
    Scenario() \
        .given(
            evidence := an_evidence_bundle(people_wrote=False)
        ) \
        .when(
            lambda: the_evidence_told(evidence, a_measured_incident())
        ) \
        .then(
            does_not_say("A person's message never stops")
        )


@pytest.mark.unit
def test_a_message_logged_both_sides_of_where_the_metrics_stopped_is_shown_in_two() -> None:
    # What the shop logged inside the stretch, apart from what it logged before
    # it - the comparison a write-up of a blind stretch has to make, and could
    # not while the two were summed.
    some_lines = [f"{to_iso(ONSET - timedelta(minutes=5))} WARN io-shop: some warning",
                  f"{to_iso(ONSET + timedelta(minutes=5))} WARN io-shop: some warning"]

    Scenario() \
        .given(
            evidence := an_evidence_bundle(log_lines=some_lines),
            measured := a_measured_incident(back_to_normal_at=None, metrics_stopped_at=ONSET)
        ) \
        .when(
            lambda: the_evidence_told(evidence, measured)
        ) \
        .then(
            says_on_one_line(f"[{grouped(a_log_of(*some_lines), None, ONSET.date())[0].label}]",
                             "before the metrics stopped", "After they stopped")
        )


@pytest.mark.unit
@pytest.mark.parametrize("some_minutes_acted_at", [[3], [3, 8]],
                         ids=["one-action", "the-first-of-two"])
def test_a_message_logged_after_argus_first_acted_is_shown_with_the_minutes_it_was_after_it(
        some_minutes_acted_at: list[int]) -> None:
    # What the service logged after Argus changed it - the comparison that says
    # whether the change reached it. Said only as one span, a write-up read a
    # flag's "on" lines as running on through the switch-off.
    some_lines = [f"{to_iso(ONSET + timedelta(minutes=1))} WARN io-shop: some warning",
                  f"{to_iso(ONSET + timedelta(minutes=5))} WARN io-shop: some warning"]

    Scenario() \
        .given(
            evidence := an_evidence_bundle(
                log_lines=some_lines,
                actions=[an_action(f"some action {minute}",
                                   taken_at=ONSET + timedelta(minutes=minute))
                         for minute in some_minutes_acted_at])
        ) \
        .when(
            lambda: the_evidence_told(evidence, a_measured_incident())
        ) \
        .then(
            says_on_one_line(f"[{grouped(a_log_of(*some_lines), None, ONSET.date())[0].label}]",
                             "After Argus first acted, logged in")
        )


@pytest.mark.unit
@pytest.mark.parametrize("progress", [ActionProgress.NOT_PERFORMED,
                                      ActionProgress.CLAIMED,
                                      ActionProgress.UNKNOWN])
def test_an_action_nobody_can_say_was_performed_lists_no_minutes_after_it(
        progress: ActionProgress) -> None:
    # "After Argus first acted, logged in" of a change never made, or one nobody
    # can say was, says it was made.
    some_lines = [f"{to_iso(ONSET + timedelta(minutes=1))} WARN io-shop: some warning",
                  f"{to_iso(ONSET + timedelta(minutes=5))} WARN io-shop: some warning"]

    Scenario() \
        .given(
            evidence := an_evidence_bundle(
                log_lines=some_lines,
                actions=[an_action("some action", taken_at=ONSET + timedelta(minutes=3),
                                   progress=progress)])
        ) \
        .when(
            lambda: the_evidence_told(evidence, a_measured_incident())
        ) \
        .then(
            does_not_say("Argus first acted")
        )


@pytest.mark.unit
@pytest.mark.parametrize("progress", [ActionProgress.NOT_PERFORMED,
                                      ActionProgress.CLAIMED,
                                      ActionProgress.UNKNOWN])
def test_the_minutes_after_the_act_are_counted_from_the_first_action_performed(
        progress: ActionProgress) -> None:
    # A rollback refused, then a revert made: the minute of the refusal is no
    # act, and the minutes after it would list one logged before anything was
    # changed.
    some_lines = [f"{to_iso(ONSET + timedelta(minutes=minute))} WARN io-shop: some warning"
                  for minute in (1, 3, 5)]

    Scenario() \
        .given(
            evidence := an_evidence_bundle(
                log_lines=some_lines,
                actions=[an_action("some attempt", taken_at=ONSET + timedelta(minutes=2),
                                   progress=progress),
                         an_action("some action", taken_at=ONSET + timedelta(minutes=4))])
        ) \
        .when(
            lambda: the_evidence_told(evidence, a_measured_incident())
        ) \
        .then(
            says_on_one_line(f"[{grouped(a_log_of(*some_lines), None, ONSET.date())[0].label}]",
                             f"After Argus first acted, logged in "
                             f"{ONSET + timedelta(minutes=5):%H:%M}")
        )


@pytest.mark.unit
def test_each_label_is_headed_as_the_record_lists_it() -> None:
    # What the judge reads beside a citation: what kind of row it is and
    # whose words - a reading of the source being Code-Fix's, and nothing
    # having run it. Without what the writer is told there, or the colon the
    # record ends a heading with.
    a_line = "T1"
    a_reading = "F1"
    # With no pull request opened. MIRRORED FROM THE RECORD'S HEADINGS - NOT
    # ARBITRARY VALUES.
    the_narration_s_heading = "What Argus did, in order"
    the_reading_s_heading = ("What Code-Fix read in the source, in Code-Fix's words - nothing "
                             "ran to check it")

    Scenario() \
        .given(
            evidence_with_a_reading := an_evidence_bundle(fix_explanation="dont care")
        ) \
        .when(
            lambda: the_headings_of(evidence_with_a_reading, a_measured_incident())
        ) \
        .then(
            all_of(
                _headed(a_line, the_narration_s_heading),
                _headed(a_reading, the_reading_s_heading)
            )
        )


@pytest.mark.unit
def test_an_action_owing_its_put_back_is_listed_among_the_actions_it_took() -> None:
    # Refuted, and the put-back never ran - the incident was ended first, or
    # the run lost. Either way the change was made, so it is an action taken,
    # and leaving it off every list said nothing of a change that may still be
    # standing.
    Scenario() \
        .given(
            evidence := an_evidence_bundle(actions=[
                an_action("Reverted the feature flag some-flag", verdict=Verdict.REFUTED,
                          standing="did not help, and was not put back").model_copy(
                    update={"progress": ActionProgress.PUTTING_BACK})])
        ) \
        .when(
            lambda: the_evidence_told(evidence, a_measured_incident())
        ) \
        .then(all_of(
            says("Actions it took:\n  - [M1] Reverted the feature flag some-flag"),
            does_not_say("nobody can say were taken"),
            does_not_say("did not take")))


def _headed(label: str, expected: str) -> Assertion[dict[str, str]]:
    def assertion(headings: dict[str, str]) -> bool:
        if headings.get(label) != expected:
            raise AssertionError(
                f"Expected [{label}] headed {expected!r}, got {headings.get(label)!r}.")

        return True

    return assertion
