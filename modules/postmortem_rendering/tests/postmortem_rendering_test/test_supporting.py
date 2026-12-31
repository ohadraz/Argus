"""Where to read more: every address Argus keeps for the incident, written in
full, how much evidence was read, the changes and log messages the prose cites,
and what was assumed.

Each case is one postmortem and what the section says.
"""

from __future__ import annotations

from datetime import UTC, datetime

import pytest
from argus_testkit import Assertion, Scenario, the_answer_was
from core.stored import NOT_RECORDED, NotRecorded
from evidence_contract import ChangeKind, RevisionPages, RevisionSource
from fix_contract import OpenedPullRequest
from investigation_contract import ChannelReading
from postmortem_contract import CitedChange
from postmortem_rendering.lines import Line, Role, Run
from postmortem_rendering.supporting import (
    EvidenceKind,
    EvidenceList,
    EvidenceRow,
    SupportingSection,
    the_supporting_information,
)

from postmortem_rendering_test.framework.builders import (
    SOME_DEPLOYED_REVISION,
    SOME_REPOSITORY_ADDRESS,
    a_change_read,
    a_deploy_read,
    a_postmortem,
)
from postmortem_rendering_test.framework.sections import some_evidence

SOME_INCIDENT_ADDRESS = "http://argus.example/incidents/0b1c"

# When the builders' changes were made.
THE_CHANGES_MOMENT = datetime(2026, 10, 11, 14, 0, tzinfo=UTC)

# A revision deployed from somewhere else than `SOME_DEPLOYED_REVISION` was.
SOME_OTHER_REVISION = "0d8e826225f0de73958a8a8dd3d867b2ae249e72"

# A piece of evidence, for a case about the list it is in and not about its row.
SOME_EVIDENCE = some_evidence(label="E1", text="dont care")


@pytest.mark.unit
def test_the_walk_and_the_fix_are_listed_with_every_address_in_full() -> None:
    # Read away from the screen it came from, an address relative to nothing
    # leads nowhere. The fix is named as everywhere else in the document, and
    # this is the one place its address is written out - the address the link,
    # and the name its caption.
    some_fix = OpenedPullRequest(number=7, url="https://github.com/acme/shop/pull/7",
                                 branch="dont care")

    Scenario() \
        .given(
            some_postmortem := a_postmortem(pull_request=some_fix)
        ) \
        .when(
            lambda: the_supporting_information(some_postmortem, SOME_INCIDENT_ADDRESS).links
        ) \
        .then(
            the_answer_was((
                Line(runs=(Run(text="The incident's walk: "),
                           Run.an_address(SOME_INCIDENT_ADDRESS))),
                Line(runs=(Run(text="The fix it proposed: "),
                           Run(text="PR #7"),
                           Run(text=" ("),
                           Run.an_address(some_fix.url),
                           Run(text=") "),
                           Run(text="opened as a draft", role=Role.STATUS),
                           Run(text=". The record holds nothing about it after that."))))))


@pytest.mark.unit
def test_an_incident_with_no_fix_lists_the_walk_alone() -> None:
    # No count of the evidence the writer was shown: it is a number of labels
    # in a prompt, and tells a reader nothing they can act on.
    Scenario() \
        .given(
            some_postmortem := a_postmortem(pull_request=None)
        ) \
        .when(
            lambda: tuple(line.said for line in the_supporting_information(
                some_postmortem, SOME_INCIDENT_ADDRESS).links)
        ) \
        .then(
            the_answer_was((f"The incident's walk: {SOME_INCIDENT_ADDRESS}",)))


@pytest.mark.unit
def test_a_deploy_read_is_a_row_naming_its_revision_short_each_time_a_link_to_it() -> None:
    # The prose says "the deploy P2"; this is the row that says what P2 was.
    # Its revision named once, short, as the prose writes it - the read tier's
    # words name it again, and one revision said twice in a row reads as two -
    # and the revision, the repository and the directory each lead to where a
    # reader opens them.
    commit = f"{SOME_REPOSITORY_ADDRESS}/commit/{SOME_DEPLOYED_REVISION}"
    directory = f"{SOME_REPOSITORY_ADDRESS}/tree/{SOME_DEPLOYED_REVISION}/deploy"

    Scenario() \
        .given(
            some_postmortem := a_postmortem(changes_read=[a_deploy_read("P2")])
        ) \
        .when(
            lambda: _the_list_of(EvidenceKind.CHANGES, the_supporting_information(
                some_postmortem, SOME_INCIDENT_ADDRESS)).rows
        ) \
        .then(
            the_answer_was((EvidenceRow(label="P2", said=Line(runs=(
                Run.a_moment(THE_CHANGES_MOMENT),
                Run(text=" deploy "),
                Run(text=SOME_DEPLOYED_REVISION[:7], role=Role.LINK, address=commit),
                Run(text=" by kuki: "),
                Run(text="from the "),
                Run(text="acme/shop", role=Role.LINK, address=SOME_REPOSITORY_ADDRESS),
                Run(text=" repository's "),
                Run(text="deploy", role=Role.LINK, address=directory),
                Run(text="/ directory")))),)))


@pytest.mark.unit
def test_a_deploy_from_a_repository_with_no_pages_says_where_it_came_from_and_leads_nowhere(
) -> None:
    # A company's own code host, whose repositories Argus reads and whose pages it does
    # not know. The reader is told the repository and the directory all the same.
    Scenario() \
        .given(
            some_postmortem := a_postmortem(changes_read=[a_deploy_read("P2", with_pages=False)])
        ) \
        .when(
            lambda: _the_list_of(EvidenceKind.CHANGES, the_supporting_information(
                some_postmortem, SOME_INCIDENT_ADDRESS)).rows
        ) \
        .then(
            the_answer_was((EvidenceRow(label="P2", said=Line(runs=(
                Run.a_moment(THE_CHANGES_MOMENT),
                Run(text=" deploy "),
                Run(text=SOME_DEPLOYED_REVISION[:7], role=Role.CODE),
                Run(text=" by kuki: "),
                Run(text="from the "),
                Run(text="acme/shop"),
                Run(text=" repository's "),
                Run(text="deploy"),
                Run(text="/ directory")))),)))


@pytest.mark.unit
def test_a_revision_of_a_repository_with_no_pages_is_said_whole_where_a_diff_names_it() -> None:
    # Short, it would be a name nobody can follow or look up. Neither revision the diff
    # names has anywhere to lead: the one before is opened where the deploy's own is.
    some_earlier_revision = "f061a97b221b57258899d4b3d82998815008d7bf"
    some_diff = some_evidence(label="D1",
                              text=f"Deployment of revision {SOME_DEPLOYED_REVISION}, "
                                   f"compared against {some_earlier_revision}.")

    Scenario() \
        .given(
            some_postmortem := a_postmortem(changes_read=[a_deploy_read("P1", with_pages=False)],
                                            deployment_changes_read=[some_diff])
        ) \
        .when(
            lambda: _the_list_of(EvidenceKind.DEPLOYMENT_CHANGES, the_supporting_information(
                some_postmortem, SOME_INCIDENT_ADDRESS)).rows[0].said
        ) \
        .then(
            the_answer_was(Line(runs=(Run(text=some_diff.text),))))


@pytest.mark.unit
def test_each_revision_a_change_read_names_leads_where_it_opens_short_and_whole() -> None:
    # The prose names a deploy by its revision - short, as it is told to write
    # one, or whole - and a reader follows either to the commit. A flag toggle
    # has nowhere to open, nor has a deploy from a repository with no pages, so
    # nothing either names leads anywhere.
    commit = f"{SOME_REPOSITORY_ADDRESS}/commit/{SOME_DEPLOYED_REVISION}"

    Scenario() \
        .given(
            some_postmortem := a_postmortem(changes_read=[a_deploy_read("P2"),
                                                          a_change_read("P1"),
                                                          a_deploy_read("P3", SOME_OTHER_REVISION,
                                                                        with_pages=False)])
        ) \
        .when(
            lambda: the_supporting_information(
                some_postmortem, SOME_INCIDENT_ADDRESS).prose_addresses
        ) \
        .then(
            the_answer_was({SOME_DEPLOYED_REVISION[:7]: commit, SOME_DEPLOYED_REVISION: commit}))


@pytest.mark.unit
def test_the_prose_names_the_proposed_fix_as_a_link_to_it_beside_each_revision() -> None:
    # Prose naming the fix - an action item's "PR #7" - leads where the fix
    # opens, as a revision it names does. Only the document's own fix: a pull
    # request it holds nothing of has nowhere true to lead.
    commit = f"{SOME_REPOSITORY_ADDRESS}/commit/{SOME_DEPLOYED_REVISION}"
    some_fix = OpenedPullRequest(number=7, url="https://github.com/acme/shop/pull/7",
                                 branch="dont care")

    Scenario() \
        .given(
            some_postmortem := a_postmortem(changes_read=[a_deploy_read("P2")],
                                            pull_request=some_fix)
        ) \
        .when(
            lambda: the_supporting_information(
                some_postmortem, SOME_INCIDENT_ADDRESS).prose_addresses
        ) \
        .then(
            the_answer_was({SOME_DEPLOYED_REVISION[:7]: commit, SOME_DEPLOYED_REVISION: commit,
                            "PR #7": some_fix.url}))


@pytest.mark.unit
@pytest.mark.parametrize(("kind", "said"), [
    (ChangeKind.FLAG_TOGGLE, " flag toggle "),
    (ChangeKind.FLAG_AUDIENCE, " change to who gets a flag ")
])
def test_a_change_of_a_flag_is_said_by_what_was_changed(kind: ChangeKind, said: str) -> None:
    Scenario() \
        .given(
            some_postmortem := a_postmortem(changes_read=[a_change_read(kind=kind)])
        ) \
        .when(
            lambda: _the_list_of(EvidenceKind.CHANGES, the_supporting_information(
                some_postmortem, SOME_INCIDENT_ADDRESS)).rows[0].said.runs[1]
        ) \
        .then(
            the_answer_was(Run(text=said)))


@pytest.mark.unit
def test_a_change_with_nowhere_to_open_names_what_it_changed_in_code_and_who_nobody_named() -> None:
    # A flag toggle, or a deploy from a host whose pages are not known: its
    # reference is a name, said as one, and a change no one is named for is
    # said to be, rather than shown with a blank where the name goes.
    Scenario() \
        .given(
            some_postmortem := a_postmortem(changes_read=[a_change_read("P1",
                                                                        summary="switched on")])
        ) \
        .when(
            lambda: _the_list_of(EvidenceKind.CHANGES, the_supporting_information(
                some_postmortem, SOME_INCIDENT_ADDRESS)).rows
        ) \
        .then(
            the_answer_was((EvidenceRow(label="P1", said=Line(runs=(
                Run.a_moment(THE_CHANGES_MOMENT),
                Run(text=" flag toggle "),
                Run(text="dont-care", role=Role.CODE),
                Run(text=" by someone unnamed: "),
                Run(text="switched on")))),)))


@pytest.mark.unit
def test_each_log_message_read_is_a_row_under_the_label_the_prose_cites_it_by() -> None:
    some_message = some_evidence(label="G3fa2",
                                 text="ZeroDivisionError in monthly_average - 5 occurrences")

    Scenario() \
        .given(
            some_postmortem := a_postmortem(log_messages_read=[some_message])
        ) \
        .when(
            lambda: _the_list_of(EvidenceKind.LOG_MESSAGES, the_supporting_information(
                some_postmortem, SOME_INCIDENT_ADDRESS)).rows
        ) \
        .then(
            the_answer_was((EvidenceRow(label="G3fa2",
                                        said=Line(runs=(Run(text=some_message.text),))),)))


@pytest.mark.unit
def test_the_log_messages_are_headed_with_the_zone_their_times_are_in_and_the_changes_not() -> None:
    # A log message says a time as the model was shown it, so the zone is said
    # once, over them - as the timeline's is. A change's row says its moment
    # with its zone already.
    Scenario() \
        .given(
            dont_care_postmortem := a_postmortem()
        ) \
        .when(
            lambda: [listed.heading for listed in the_supporting_information(
                dont_care_postmortem, SOME_INCIDENT_ADDRESS).evidence]
        ) \
        .then(
            the_answer_was(["Changes to production read", "Log messages read (UTC)"]))


@pytest.mark.unit
@pytest.mark.parametrize(("reading", "said"), [
    (ChannelReading.READ, "Read; none came back."),
    (ChannelReading.NOT_ASKED, "Not read."),
    (ChannelReading.UNANSWERED, "Asked for; no answer came back.")
], ids=["read", "not-asked", "unanswered"])
def test_no_log_messages_says_whether_they_were_read(reading: ChannelReading,
                                                     said: str) -> None:
    # Read and found empty, never read, and asked for with nothing back are
    # three different things to know, and one phrase for all three says the
    # first where it means the second. Nothing back is not blamed on the
    # source: a walk stopped mid-read leaves the same record.
    Scenario() \
        .given(
            some_postmortem := a_postmortem(log_messages_read=[], logs_reading=reading)
        ) \
        .when(
            lambda: _the_list_of(EvidenceKind.LOG_MESSAGES, the_supporting_information(
                some_postmortem, SOME_INCIDENT_ADDRESS)).absent
        ) \
        .then(
            the_answer_was(said))


@pytest.mark.unit
@pytest.mark.parametrize(("deploys", "flags", "said"), [
    (ChannelReading.READ, ChannelReading.READ,
     "Deploys read, none came back; flags read, none came back."),
    (ChannelReading.NOT_ASKED, ChannelReading.ONLY_SINCE_ARGUS_ACTED,
     "Deploys not read; flags read, only changes made since Argus first acted came back."),
    (ChannelReading.UNANSWERED, ChannelReading.NOT_ASKED,
     "Deploys asked for, no answer came back; flags not read.")
], ids=["both-read", "deploys-not-asked", "deploys-unanswered"])
def test_no_changes_says_of_the_deploys_and_the_flags_each_whether_they_were_read(
        deploys: ChannelReading, flags: ChannelReading, said: str) -> None:
    # Each said apart, since the walk reads the flags every time and the
    # deploys only when the investigation asks - one word for both would say
    # the deploys were read whenever the flags were. A flag read that returned
    # only Argus's own toggles from an earlier attempt shows no rows, and is
    # not one that returned nothing.
    Scenario() \
        .given(
            some_postmortem := a_postmortem(changes_read=[],
                                            deploys_reading=deploys,
                                            flags_reading=flags)
        ) \
        .when(
            lambda: _the_list_of(EvidenceKind.CHANGES, the_supporting_information(
                some_postmortem, SOME_INCIDENT_ADDRESS)).absent
        ) \
        .then(
            the_answer_was(said))


@pytest.mark.unit
@pytest.mark.parametrize(("listed", "deploys", "flags", "said"), [
    ([a_change_read("P1")], ChannelReading.NOT_ASKED, ChannelReading.READ,
     "Deploys not read."),
    ([a_deploy_read("P1")], ChannelReading.READ, ChannelReading.READ,
     "Flags read, none came back."),
    ([a_deploy_read("P1"), a_change_read("P2")], ChannelReading.READ, ChannelReading.READ,
     None)
], ids=["only-flags-listed", "only-deploys-listed", "both-listed"])
def test_a_kind_of_change_with_no_row_is_said_as_what_came_of_reading_it(
        listed: list[CitedChange], deploys: ChannelReading, flags: ChannelReading,
        said: str | None) -> None:
    # A flag row alone says nothing of the deploys, and a reader takes them
    # as read and ruled out - when the investigation never asked for them.
    # So the kind with no row is said beneath the rows that are there, as it
    # is when neither has any.
    Scenario() \
        .given(
            some_postmortem := a_postmortem(changes_read=listed,
                                            deploys_reading=deploys,
                                            flags_reading=flags)
        ) \
        .when(
            lambda: _the_list_of(EvidenceKind.CHANGES, the_supporting_information(
                some_postmortem, SOME_INCIDENT_ADDRESS)).absent
        ) \
        .then(
            the_answer_was(said))


@pytest.mark.unit
def test_some_read_of_both_says_nothing_in_their_place() -> None:
    Scenario() \
        .given(
            some_postmortem := a_postmortem(
                changes_read=[a_change_read("P1"), a_deploy_read("P2")],
                log_messages_read=[some_evidence(label="G3fa2", text="dont care")])
        ) \
        .when(
            lambda: [listed.absent for listed in the_supporting_information(
                some_postmortem, SOME_INCIDENT_ADDRESS).evidence]
        ) \
        .then(
            the_answer_was([None, None]))


@pytest.mark.unit
def test_what_each_deployment_changed_is_a_row_of_its_lines_its_revisions_leading_to_them() -> None:
    # The prose says "as D1 shows"; this is the row that shows it - every line
    # as the model read it, and each revision a change read names said short,
    # as the change's own row says it, and leading to its commit.
    commit = f"{SOME_REPOSITORY_ADDRESS}/commit/{SOME_DEPLOYED_REVISION}"
    some_diff = some_evidence(
        label="D1",
        text=(f"Deployment of revision some-revision to io-shop, compared against "
              f"{SOME_DEPLOYED_REVISION} - the revision deployed before it.\n"
              f"modified deploy/values-production.yaml\n"
              f"  -  model: v1\n"
              f"  +  model: v2"))

    Scenario() \
        .given(
            some_postmortem := a_postmortem(changes_read=[a_deploy_read("P1")],
                                            deployment_changes_read=[some_diff])
        ) \
        .when(
            lambda: _the_list_of(EvidenceKind.DEPLOYMENT_CHANGES, the_supporting_information(
                some_postmortem, SOME_INCIDENT_ADDRESS)).rows
        ) \
        .then(
            the_answer_was((EvidenceRow(label="D1", said=Line(runs=(
                Run(text="Deployment of revision some-revision to io-shop, compared against "),
                Run(text=SOME_DEPLOYED_REVISION[:7], role=Role.LINK, address=commit),
                Run(text=" - the revision deployed before it.\n"
                         "modified deploy/values-production.yaml\n"
                         "  -  model: v1\n"
                         "  +  model: v2")))),)))


@pytest.mark.unit
def test_the_revision_a_deploy_was_compared_against_is_said_short_and_leads_to_its_commit() -> None:
    # No change read is the deploy before, so no row gives its forms - but it
    # is a commit of the deploy's own repository, which opens it where it opens
    # the deploy's, but for the revision.
    some_earlier_revision = "f061a97b221b57258899d4b3d82998815008d7bf"
    some_diff = some_evidence(
        label="D1",
        text=(f"Deployment of revision {SOME_DEPLOYED_REVISION} to io-shop, compared against "
              f"{some_earlier_revision} - the revision deployed before it.\n"
              f"modified deploy/values-production.yaml"))

    Scenario() \
        .given(
            some_postmortem := a_postmortem(changes_read=[a_deploy_read("P1")],
                                            deployment_changes_read=[some_diff])
        ) \
        .when(
            lambda: _the_list_of(EvidenceKind.DEPLOYMENT_CHANGES, the_supporting_information(
                some_postmortem, SOME_INCIDENT_ADDRESS)).rows[0].said
        ) \
        .then(
            the_answer_was(Line(runs=(
                Run(text="Deployment of revision "),
                Run(text=SOME_DEPLOYED_REVISION[:7], role=Role.LINK,
                    address=f"{SOME_REPOSITORY_ADDRESS}/commit/{SOME_DEPLOYED_REVISION}"),
                Run(text=" to io-shop, compared against "),
                Run(text=some_earlier_revision[:7], role=Role.LINK,
                    address=f"{SOME_REPOSITORY_ADDRESS}/commit/{some_earlier_revision}"),
                Run(text=" - the revision deployed before it.\n"
                         "modified deploy/values-production.yaml")))))


@pytest.mark.unit
def test_a_compared_against_revision_whose_address_cannot_be_told_stays_whole() -> None:
    # Where the deploy's own address does not hold its revision, there is no
    # address to put the other in - and a link to the deploy's commit under
    # the other's name would lead somewhere else without saying so.
    some_earlier_revision = "f061a97b221b57258899d4b3d82998815008d7bf"
    some_deploy = a_deploy_read("P1")
    some_deploy_opened_by_number = some_deploy.model_copy(update={
        "change": some_deploy.change.model_copy(update={
            "revision_source": RevisionSource(repository="acme/shop", pages=RevisionPages(
                repository_address=SOME_REPOSITORY_ADDRESS,
                revision_address="https://git.example/changes/42"))})})
    some_diff = some_evidence(label="D1",
                              text=f"Deployment of revision {SOME_DEPLOYED_REVISION}, "
                                   f"compared against {some_earlier_revision}.")

    Scenario() \
        .given(
            some_postmortem := a_postmortem(changes_read=[some_deploy_opened_by_number],
                                            deployment_changes_read=[some_diff])
        ) \
        .when(
            lambda: _the_list_of(EvidenceKind.DEPLOYMENT_CHANGES, the_supporting_information(
                some_postmortem, SOME_INCIDENT_ADDRESS)).rows[0].said
        ) \
        .then(
            the_answer_was(Line(runs=(
                Run(text="Deployment of revision "),
                Run(text=SOME_DEPLOYED_REVISION[:7], role=Role.LINK,
                    address="https://git.example/changes/42"),
                Run(text=f", compared against {some_earlier_revision}.")))))


@pytest.mark.unit
def test_a_revision_a_diff_line_quotes_is_kept_as_the_file_says_it() -> None:
    # A patch line is the file's own content - an image tag pinned to the
    # commit is common - and said short it would misquote the file. Only
    # Argus's own lines say a revision short; both still lead to the commit.
    commit = f"{SOME_REPOSITORY_ADDRESS}/commit/{SOME_DEPLOYED_REVISION}"
    some_diff = some_evidence(
        label="D1",
        text=(f"Deployment of revision {SOME_DEPLOYED_REVISION} to io-shop.\n"
              f"  +  tag: {SOME_DEPLOYED_REVISION}"))

    Scenario() \
        .given(
            some_postmortem := a_postmortem(changes_read=[a_deploy_read("P1")],
                                            deployment_changes_read=[some_diff])
        ) \
        .when(
            lambda: _the_list_of(EvidenceKind.DEPLOYMENT_CHANGES, the_supporting_information(
                some_postmortem, SOME_INCIDENT_ADDRESS)).rows
        ) \
        .then(
            the_answer_was((EvidenceRow(label="D1", said=Line(runs=(
                Run(text="Deployment of revision "),
                Run(text=SOME_DEPLOYED_REVISION[:7], role=Role.LINK, address=commit),
                Run(text=" to io-shop.\n  +  tag: "),
                Run(text=SOME_DEPLOYED_REVISION, role=Role.LINK, address=commit)))),)))


@pytest.mark.unit
def test_what_each_deployment_changed_is_headed_as_what_was_looked_into() -> None:
    Scenario() \
        .given(
            some_postmortem := a_postmortem(deployment_changes_read=[SOME_EVIDENCE])
        ) \
        .when(
            lambda: _the_list_of(EvidenceKind.DEPLOYMENT_CHANGES, the_supporting_information(
                some_postmortem, SOME_INCIDENT_ADDRESS)).heading
        ) \
        .then(
            the_answer_was("What each deployment looked into changed"))


@pytest.mark.unit
def test_an_incident_that_looked_into_no_deployment_has_no_list_for_one() -> None:
    # Nothing in its place either: most incidents look into no deployment, and
    # "none read" under a heading for them would say a read was missed.
    Scenario() \
        .given(
            some_postmortem := a_postmortem(deployment_changes_read=[])
        ) \
        .when(
            lambda: the_supporting_information(some_postmortem, SOME_INCIDENT_ADDRESS)
        ) \
        .then(
            _no_list_is_of(EvidenceKind.DEPLOYMENT_CHANGES))


@pytest.mark.unit
def test_what_code_fix_read_in_the_source_is_a_row_under_its_label() -> None:
    some_reading = some_evidence(label="F1", text="the categoriser does not lowercase")

    Scenario() \
        .given(
            some_postmortem := a_postmortem(code_read=[some_reading])
        ) \
        .when(
            lambda: _the_list_of(EvidenceKind.CODE_READ, the_supporting_information(
                some_postmortem, SOME_INCIDENT_ADDRESS)).rows
        ) \
        .then(
            the_answer_was((EvidenceRow(label="F1",
                                        said=Line(runs=(Run(text=some_reading.text),))),)))


@pytest.mark.unit
def test_what_code_fix_read_sets_the_code_it_quotes_apart_without_its_backticks() -> None:
    # Code-Fix writes Markdown, and a backtick printed is a mark nobody reading
    # the page or the paper was meant to see.
    some_reading = some_evidence(label="F1",
                                 text="v2 sets `lowercases_its_input=False`, so `categorise` "
                                      "misses")

    Scenario() \
        .given(
            some_postmortem := a_postmortem(code_read=[some_reading])
        ) \
        .when(
            lambda: _the_list_of(EvidenceKind.CODE_READ, the_supporting_information(
                some_postmortem, SOME_INCIDENT_ADDRESS)).rows[0].said
        ) \
        .then(
            the_answer_was(Line(runs=(Run(text="v2 sets "),
                                      Run(text="lowercases_its_input=False", role=Role.CODE),
                                      Run(text=", so "),
                                      Run(text="categorise", role=Role.CODE),
                                      Run(text=" misses")))))


@pytest.mark.unit
def test_what_code_fix_read_sets_what_it_wrote_in_bold_as_strong_without_its_marks() -> None:
    # As with its backticks: asterisks printed are marks nobody reading the
    # page or the paper was meant to see.
    some_reading = some_evidence(label="F1", text="**The fix.** It hands off to `record`.")

    Scenario() \
        .given(
            some_postmortem := a_postmortem(code_read=[some_reading])
        ) \
        .when(
            lambda: _the_list_of(EvidenceKind.CODE_READ, the_supporting_information(
                some_postmortem, SOME_INCIDENT_ADDRESS)).rows[0].said
        ) \
        .then(
            the_answer_was(Line(runs=(Run(text="The fix.", role=Role.STRONG),
                                      Run(text=" It hands off to "),
                                      Run(text="record", role=Role.CODE),
                                      Run(text=".")))))


@pytest.mark.unit
def test_code_code_fix_quotes_inside_its_bold_is_set_as_code_and_the_rest_strong() -> None:
    some_reading = some_evidence(label="F1", text="**The script: `repair.py`. Not run.**")

    Scenario() \
        .given(
            some_postmortem := a_postmortem(code_read=[some_reading])
        ) \
        .when(
            lambda: _the_list_of(EvidenceKind.CODE_READ, the_supporting_information(
                some_postmortem, SOME_INCIDENT_ADDRESS)).rows[0].said
        ) \
        .then(
            the_answer_was(Line(runs=(Run(text="The script: ", role=Role.STRONG),
                                      Run(text="repair.py", role=Role.CODE),
                                      Run(text=". Not run.", role=Role.STRONG)))))


@pytest.mark.unit
@pytest.mark.parametrize("mark", ["-", "*"], ids=["a-dash", "a-star"])
def test_an_item_of_a_list_code_fix_wrote_is_set_after_a_bullet_in_place_of_its_mark(
        mark: str) -> None:
    # The mark is the list's Markdown, as the asterisks are bold's. The bullet
    # is what the rest of the paper sets a list with.
    some_reading = some_evidence(
        label="F1", text=f"It reads:\n{mark} **Input:** an export;\n{mark} gaps")

    Scenario() \
        .given(
            some_postmortem := a_postmortem(code_read=[some_reading])
        ) \
        .when(
            lambda: _the_list_of(EvidenceKind.CODE_READ, the_supporting_information(
                some_postmortem, SOME_INCIDENT_ADDRESS)).rows[0].said
        ) \
        .then(
            the_answer_was(Line(runs=(Run(text="It reads:\n• "),
                                      Run(text="Input:", role=Role.STRONG),
                                      Run(text=" an export;\n• gaps")))))


@pytest.mark.unit
def test_a_double_asterisk_nothing_closes_stays_in_what_code_fix_read_as_written() -> None:
    # Strong in pairs: one left over opens nothing, and set strong it would
    # make the rest of the reading strong.
    some_reading = some_evidence(label="F1", text="**The fix.** It costs 2 ** 3")

    Scenario() \
        .given(
            some_postmortem := a_postmortem(code_read=[some_reading])
        ) \
        .when(
            lambda: _the_list_of(EvidenceKind.CODE_READ, the_supporting_information(
                some_postmortem, SOME_INCIDENT_ADDRESS)).rows[0].said
        ) \
        .then(
            the_answer_was(Line(runs=(Run(text="The fix.", role=Role.STRONG),
                                      Run(text=" It costs 2 ** 3")))))


@pytest.mark.unit
def test_what_code_fix_read_sets_what_it_stressed_apart_without_its_marks() -> None:
    # One asterisk either side is Markdown's other stress. How it looks is each
    # destination's.
    some_reading = some_evidence(label="F1", text="The scrape finds its port by *name*, not number")

    Scenario() \
        .given(
            some_postmortem := a_postmortem(code_read=[some_reading])
        ) \
        .when(
            lambda: _the_list_of(EvidenceKind.CODE_READ, the_supporting_information(
                some_postmortem, SOME_INCIDENT_ADDRESS)).rows[0].said
        ) \
        .then(
            the_answer_was(Line(runs=(Run(text="The scrape finds its port by "),
                                      Run(text="name", role=Role.EMPHASIS),
                                      Run(text=", not number")))))


@pytest.mark.unit
def test_an_asterisk_with_a_space_beside_it_stays_in_what_code_fix_read_as_written() -> None:
    # A sum, not a stress: what is stressed neither starts nor ends with a
    # space.
    some_reading = some_evidence(label="F1", text="It costs 2 * 3 * 4")

    Scenario() \
        .given(
            some_postmortem := a_postmortem(code_read=[some_reading])
        ) \
        .when(
            lambda: _the_list_of(EvidenceKind.CODE_READ, the_supporting_information(
                some_postmortem, SOME_INCIDENT_ADDRESS)).rows[0].said
        ) \
        .then(
            the_answer_was(Line(runs=(Run(text="It costs 2 * 3 * 4"),))))


@pytest.mark.unit
def test_asterisks_in_the_code_code_fix_quotes_stay_in_it_as_written() -> None:
    # What is between backticks is code and nothing else, whatever it holds.
    some_reading = some_evidence(label="F1", text="It calls `log(*lines*2)` twice")

    Scenario() \
        .given(
            some_postmortem := a_postmortem(code_read=[some_reading])
        ) \
        .when(
            lambda: _the_list_of(EvidenceKind.CODE_READ, the_supporting_information(
                some_postmortem, SOME_INCIDENT_ADDRESS)).rows[0].said
        ) \
        .then(
            the_answer_was(Line(runs=(Run(text="It calls "),
                                      Run(text="log(*lines*2)", role=Role.CODE),
                                      Run(text=" twice")))))


@pytest.mark.unit
@pytest.mark.parametrize("named", [SOME_DEPLOYED_REVISION, SOME_DEPLOYED_REVISION[:7]],
                         ids=["whole", "short"])
def test_a_revision_what_code_fix_read_names_is_said_short_and_leads_where_it_opens(
        named: str) -> None:
    # Everywhere else the document says a revision short and opens its
    # commit, and one left plain here reads as another revision.
    some_reading = some_evidence(label="F1", text=f"deploy {named} switched the model")

    Scenario() \
        .given(
            some_postmortem := a_postmortem(changes_read=[a_deploy_read("P2")],
                                            code_read=[some_reading])
        ) \
        .when(
            lambda: _the_list_of(EvidenceKind.CODE_READ, the_supporting_information(
                some_postmortem, SOME_INCIDENT_ADDRESS)).rows[0].said
        ) \
        .then(
            the_answer_was(Line(runs=(
                Run(text="deploy "),
                Run(text=SOME_DEPLOYED_REVISION[:7], role=Role.LINK,
                    address=f"{SOME_REPOSITORY_ADDRESS}/commit/{SOME_DEPLOYED_REVISION}"),
                Run(text=" switched the model")))))


@pytest.mark.unit
@pytest.mark.parametrize(("pull_request", "heading"), [
    (OpenedPullRequest(number=7, url="https://github.com/acme/shop/pull/7", branch="dont care"),
     "What Code-Fix read in the source and proposed - nothing ran its test or its fix"),
    (OpenedPullRequest(number=7, url="https://github.com/acme/shop/pull/7", branch="dont care",
                       brings_a_test=False),
     "What Code-Fix read in the source and proposed - nothing ran its fix"),
    (None, "What Code-Fix read in the source - nothing ran to check it")
], ids=["proposed", "proposed-bringing-no-test", "nothing-proposed"])
def test_what_code_fix_read_is_headed_as_a_reading_nothing_ran(
        pull_request: OpenedPullRequest | None, heading: str) -> None:
    # The mechanism as it was read off the source: a reader weighs a cause
    # resting on it by knowing that nothing ran it. "Proposed" only where a
    # pull request holds what it proposed: said of a fix nobody opened, it was
    # false - and "its test" only where the fix brought one.
    Scenario() \
        .given(
            some_postmortem := a_postmortem(code_read=[SOME_EVIDENCE],
                                            pull_request=pull_request)
        ) \
        .when(
            lambda: _the_list_of(EvidenceKind.CODE_READ, the_supporting_information(
                some_postmortem, SOME_INCIDENT_ADDRESS)).heading
        ) \
        .then(
            the_answer_was(heading))


@pytest.mark.unit
def test_an_incident_code_fix_said_nothing_of_has_no_list_for_it() -> None:
    Scenario() \
        .given(
            some_postmortem := a_postmortem(code_read=[])
        ) \
        .when(
            lambda: the_supporting_information(some_postmortem, SOME_INCIDENT_ADDRESS)
        ) \
        .then(
            _no_list_is_of(EvidenceKind.CODE_READ))


@pytest.mark.unit
def test_a_file_as_it_ran_is_a_row_naming_it_and_opening_it_where_it_ran() -> None:
    # What settles a reading made on a branch that is other text, and a row
    # for the same reason the reading is: a citation of it leads here. Named,
    # not printed: the text is the model's to read, and printed whole two
    # files took six pages of fourteen. A reader opens it at the revision.
    some_address = "https://github.invalid/acme/shop/blob/53f02e9f/deploy/scrape.yaml"
    some_file = some_evidence(label="S1",
                              text="deploy/scrape.yaml at 53f02e9\nselector:\n  port: metrics\n",
                              address=some_address, path="deploy/scrape.yaml")

    Scenario() \
        .given(
            some_postmortem := a_postmortem(as_it_ran_read=[some_file])
        ) \
        .when(
            lambda: _the_list_of(EvidenceKind.AS_IT_RAN, the_supporting_information(
                some_postmortem, SOME_INCIDENT_ADDRESS)).rows
        ) \
        .then(
            the_answer_was((EvidenceRow(label="S1", said=Line(runs=(
                Run(text="deploy/scrape.yaml", role=Role.LINK, address=some_address),
                Run(text=" at 53f02e9")))),)))


@pytest.mark.unit
@pytest.mark.parametrize("no_address", [None, NOT_RECORDED],
                         ids=["a-host-of-no-known-pages", "not-recorded"])
def test_a_file_as_it_ran_with_nowhere_to_open_is_named_alone(
        no_address: NotRecorded | None) -> None:
    some_file = some_evidence(label="S1", path="deploy/scrape.yaml", address=no_address,
                              text="deploy/scrape.yaml at 53f02e9\nselector:\n  port: metrics\n")

    Scenario() \
        .given(
            some_postmortem := a_postmortem(as_it_ran_read=[some_file])
        ) \
        .when(
            lambda: _the_list_of(EvidenceKind.AS_IT_RAN, the_supporting_information(
                some_postmortem, SOME_INCIDENT_ADDRESS)).rows
        ) \
        .then(
            the_answer_was((EvidenceRow(label="S1", said=Line(runs=(
                Run(text="deploy/scrape.yaml at 53f02e9"),))),)))


@pytest.mark.unit
def test_the_files_as_they_ran_are_headed_as_read_at_the_revision_that_ran() -> None:
    Scenario() \
        .given(
            some_postmortem := a_postmortem(as_it_ran_read=[SOME_EVIDENCE])
        ) \
        .when(
            lambda: _the_list_of(EvidenceKind.AS_IT_RAN, the_supporting_information(
                some_postmortem, SOME_INCIDENT_ADDRESS)).heading
        ) \
        .then(
            the_answer_was("What ran, read at the revision running when the alert fired"))


@pytest.mark.unit
def test_an_incident_with_no_file_as_it_ran_has_no_list_for_one() -> None:
    Scenario() \
        .given(
            some_postmortem := a_postmortem(as_it_ran_read=[])
        ) \
        .when(
            lambda: the_supporting_information(some_postmortem, SOME_INCIDENT_ADDRESS)
        ) \
        .then(
            _no_list_is_of(EvidenceKind.AS_IT_RAN))


@pytest.mark.unit
def test_a_use_outside_the_patch_is_a_row_under_its_label() -> None:
    # What a line outside Code-Fix's patch does with what it changes, read off
    # the code - a row because a citation of it leads here.
    some_use = some_evidence(label="U1",
                             text="total_this_month_cents at src/io_shop/spend_reconciliation.py"
                                  ":109, in reconcile_monthly_totals: compares it with "
                                  "_bought_this_month(account)")

    Scenario() \
        .given(
            some_postmortem := a_postmortem(uses_outside_read=[some_use])
        ) \
        .when(
            lambda: _the_list_of(EvidenceKind.USES_OUTSIDE, the_supporting_information(
                some_postmortem, SOME_INCIDENT_ADDRESS)).rows
        ) \
        .then(
            the_answer_was((EvidenceRow(label="U1",
                                        said=Line(runs=(Run(text=some_use.text),))),)))


@pytest.mark.unit
def test_what_the_metrics_show_of_the_confirmed_cause_is_a_row_under_its_label() -> None:
    # The load a confirmed demand-saturation rests on, measured by Argus - a row
    # because a step of the cause cites it.
    some_load = some_evidence(label="R1",
                              text="Requests a minute: 1200 before it began, 4200 on average "
                                   "while it was broken, 5400 at its highest.")

    Scenario() \
        .given(
            some_postmortem := a_postmortem(cause_measured=[some_load])
        ) \
        .when(
            lambda: _the_list_of(EvidenceKind.CAUSE_MEASURED, the_supporting_information(
                some_postmortem, SOME_INCIDENT_ADDRESS)).rows
        ) \
        .then(
            the_answer_was((EvidenceRow(label="R1",
                                        said=Line(runs=(Run(text=some_load.text),))),)))


@pytest.mark.unit
def test_what_the_metrics_show_of_the_confirmed_cause_is_headed_as_measured_by_argus() -> None:
    Scenario() \
        .given(
            some_postmortem := a_postmortem(cause_measured=[SOME_EVIDENCE])
        ) \
        .when(
            lambda: _the_list_of(EvidenceKind.CAUSE_MEASURED, the_supporting_information(
                some_postmortem, SOME_INCIDENT_ADDRESS)).heading
        ) \
        .then(
            the_answer_was("What the metrics show of the confirmed cause, measured by Argus"))


@pytest.mark.unit
def test_the_uses_outside_the_patch_are_headed_as_read_off_the_code() -> None:
    # Code-Fix's reading sits above them in its own words; these are the code's.
    Scenario() \
        .given(
            some_postmortem := a_postmortem(uses_outside_read=[SOME_EVIDENCE])
        ) \
        .when(
            lambda: _the_list_of(EvidenceKind.USES_OUTSIDE, the_supporting_information(
                some_postmortem, SOME_INCIDENT_ADDRESS)).heading
        ) \
        .then(
            the_answer_was("How the code outside Code-Fix's patch uses what it changes, "
                           "read off the code"))


@pytest.mark.unit
def test_the_uses_outside_the_patch_are_headed_as_read_on_the_branch_code_fix_read() -> None:
    # Read on main, not at the revision that ran - and a reader takes the rows
    # for what ran unless the heading says otherwise.
    Scenario() \
        .given(
            some_postmortem := a_postmortem(uses_outside_read=[SOME_EVIDENCE],
                                            fix_branch_read="main")
        ) \
        .when(
            lambda: _the_list_of(EvidenceKind.USES_OUTSIDE, the_supporting_information(
                some_postmortem, SOME_INCIDENT_ADDRESS)).heading
        ) \
        .then(
            the_answer_was("How the code outside Code-Fix's patch uses what it changes, "
                           "read on main"))


@pytest.mark.unit
def test_each_assumption_is_a_line_of_prose() -> None:
    Scenario() \
        .given(
            some_postmortem := a_postmortem(assumptions=["revenue per minute from the last week"])
        ) \
        .when(
            lambda: the_supporting_information(some_postmortem, SOME_INCIDENT_ADDRESS).assumptions
        ) \
        .then(
            the_answer_was((Line(runs=(Run(text="revenue per minute from the last week",
                                           role=Role.PROSE),)),)))


@pytest.mark.unit
def test_the_assumptions_are_headed() -> None:
    Scenario() \
        .given(
            dont_care_postmortem := a_postmortem()
        ) \
        .when(
            lambda: the_supporting_information(
                dont_care_postmortem, SOME_INCIDENT_ADDRESS).assumptions_heading
        ) \
        .then(
            the_answer_was("Assumptions"))


@pytest.mark.unit
def test_no_assumptions_says_none() -> None:
    Scenario() \
        .given(
            some_postmortem := a_postmortem(assumptions=[])
        ) \
        .when(
            lambda: the_supporting_information(
                some_postmortem, SOME_INCIDENT_ADDRESS).assumptions_absent
        ) \
        .then(
            the_answer_was("None."))


@pytest.mark.unit
def test_every_kind_of_evidence_there_is_has_a_list_in_the_order_the_kinds_are_read() -> None:
    Scenario() \
        .given(
            some_postmortem := a_postmortem(changes_read=[a_change_read("P1")],
                                            log_messages_read=[SOME_EVIDENCE],
                                            deployment_changes_read=[SOME_EVIDENCE],
                                            code_read=[SOME_EVIDENCE],
                                            as_it_ran_read=[SOME_EVIDENCE],
                                            uses_outside_read=[SOME_EVIDENCE],
                                            cause_measured=[SOME_EVIDENCE])
        ) \
        .when(
            lambda: [listed.kind for listed in the_supporting_information(
                some_postmortem, SOME_INCIDENT_ADDRESS).evidence]
        ) \
        .then(
            the_answer_was(list(EvidenceKind)))


def _the_list_of(kind: EvidenceKind, supporting: SupportingSection) -> EvidenceList:
    """The section's list of one kind of evidence, which it has to have."""
    for listed in supporting.evidence:
        if listed.kind is kind:
            return listed

    raise AssertionError(f"Expected a list of the {kind} evidence, but the section lists only "
                         f"{[str(listed.kind) for listed in supporting.evidence]}.")


def _no_list_is_of(kind: EvidenceKind) -> Assertion[SupportingSection]:
    def assertion(supporting: SupportingSection) -> bool:
        found = [listed for listed in supporting.evidence if listed.kind is kind]
        if found:
            raise AssertionError(f"Expected no list of the {kind} evidence, but found {found}.")

        return True

    return assertion
