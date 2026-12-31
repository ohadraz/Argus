"""A line of the account as it is shown: a name Argus and its model quote in
square brackets said as code, a revision the incident read said short and
leading to its commit, and a pull request it opened said by its name and
leading to its address.

The brackets are how a name is marked off in what a model reads - "[io-shop]",
"[3] replicas" - and a reader of the page or the channel needs it marked off
too: which words read as a sentence and which are a name to look up. So a shown
line says it as code, which every destination draws as code. A revision is said
whole in the record, and forty characters in a sentence read as noise. So both
are re-said where a line is shown, and only there: the record, and what a model
is told of it, keep them as written. A revision said short is a name a reader
cannot look up by hand, so where it is shown it opens where it was committed -
bare, since a link inside code is drawn nowhere. A pull request is said by its
address in the record, and where a line is shown by Argus's one name for it,
"PR #7", which opens the address.

Only the brackets that quote a name. An index in code keeps its brackets, as a
phrase with spaces in it and a link do, and a line a person wrote is shown as
they wrote it.
"""

from __future__ import annotations

from collections.abc import Mapping
from datetime import UTC, datetime

import pytest
from argus_testkit import Scenario, the_answer_was
from core import new_id, parse_iso
from evidence_contract import ChangeEvent, ChangeKind, RevisionPages, RevisionSource
from fix_contract import FixOutcome, OpenedPullRequest
from incident_events import ChangesRetrieved, FixAttempted
from narration import CandidateLine, Finding, NarrationLine
from narration.showing import (
    ShownRevision,
    as_shown,
    said_as_the_document_shows,
    shown,
    the_pull_requests,
    the_revisions,
    the_short_forms,
)
from postmortem_contract import CitedChange

DONT_CARE_MOMENT = datetime(2026, 10, 11, 12, 18, tzinfo=UTC)
# Whether a line may support a rule-out: read by none of these cases.
DONT_CARE_MAY_RULE_OUT = True
DONT_CARE_EVENTS = [new_id()]
# The label a change read goes by, where which one it is matters to nothing.
DONT_CARE_LABEL = "dont care"

# A line shown with no revision the incident read to say short.
NO_REVISIONS: Mapping[str, ShownRevision] = {}

# A line shown with no pull request the incident opened to say by its name.
NO_PULL_REQUESTS: Mapping[str, str] = {}

SOME_REVISION = "26f1d7e2c82ce2abff8f9b6424dc226f4f37fed2"
# One sharing the first's seven characters and parting from it at the eighth.
SOME_RIVAL = "26f1d7e90000000000000000000000000000000a"

# Where a pull request Argus opened can be read.
SOME_PULL_REQUEST = "https://github.invalid/acme/shop/pull/7"
# The pull requests an incident opened, as a shown line says each.
SOME_PULL_REQUESTS: Mapping[str, str] = {SOME_PULL_REQUEST: "PR #7"}
# What a deploy nobody can open was deployed from, either way it comes to be so.
NOWHERE_TO_OPEN = pytest.mark.parametrize("deployed_from", [
    RevisionSource(repository="acme/shop"), None
], ids=["a-repository-with-no-pages", "no-repository-known"])


@pytest.mark.unit
def test_a_quoted_name_is_shown_as_code() -> None:
    # A count is a name too: "[3] replicas" is a figure to look up, not a word.
    Scenario() \
        .when(
            lambda: as_shown("Rolled [io-shop] back to [7c3ca00], which was [3] replicas")
        ) \
        .then(
            the_answer_was("Rolled `io-shop` back to `7c3ca00`, which was `3` replicas"))


@pytest.mark.unit
def test_a_quoted_name_shown_as_a_link_is_shown_bare() -> None:
    # A revision's short form opens its commit, and a link inside code is drawn
    # by no destination - so it loses its brackets and gains no backticks.
    Scenario() \
        .when(
            lambda: as_shown("Rolled [io-shop] back off [7c3ca00]", bare={"7c3ca00"})
        ) \
        .then(
            the_answer_was("Rolled `io-shop` back off 7c3ca00"))


@pytest.mark.unit
def test_a_quoted_name_beside_code_is_still_shown_as_code() -> None:
    # Code keeps its brackets, and only code: a name quoted outside it on the
    # same line is still a name.
    Scenario() \
        .when(
            lambda: as_shown("[io-shop] renamed its ports to `<protocol>[-<purpose>]`")
        ) \
        .then(
            the_answer_was("`io-shop` renamed its ports to `<protocol>[-<purpose>]`"))


@pytest.mark.unit
@pytest.mark.parametrize("said", [
    "the list read prices[index] and names[0]",
    "it said [a phrase with spaces in it]",
    "see [the runbook](https://runbooks.example/io-shop)",
    "see [docs](https://runbooks.example/io-shop)",
    "a nested [[name]] stays as it was",
    "the estate-wide `<protocol>[-<purpose>]` convention"
], ids=["an-index", "a-phrase", "a-link", "a-one-word-link", "nested", "in-code"])
def test_brackets_that_quote_no_name_are_shown_as_written(said: str) -> None:
    # An index belongs to the code it is in, a phrase was bracketed by whoever
    # wrote it for a reason of their own, and a link's text is what it opens.
    Scenario() \
        .when(
            lambda: as_shown(said)
        ) \
        .then(
            the_answer_was(said))


@pytest.mark.unit
def test_a_line_of_the_walk_is_shown_with_its_names_as_code_in_every_part_of_it() -> None:
    # The marked word and the words either side of it are the same sentence
    # split for a destination that sets the word apart, and are shown alike.
    some_line = NarrationLine(at=DONT_CARE_MOMENT, kind="action-taken", who="Mitigation",
                              text="Rolled [io-shop] back to [7c3ca00]",
                              before_emphasis="Rolled ", emphasis="[io-shop]",
                              after_emphasis=" back to [7c3ca00]",
                              outside_the_walk=False,
                              may_rule_out=DONT_CARE_MAY_RULE_OUT, tells=DONT_CARE_EVENTS)

    Scenario() \
        .given(
            some_line
        ) \
        .when(
            lambda: shown(some_line, NO_REVISIONS, NO_PULL_REQUESTS)
        ) \
        .then(
            the_answer_was(some_line.model_copy(update={
                "text": "Rolled `io-shop` back to `7c3ca00`",
                "emphasis": "`io-shop`",
                "after_emphasis": " back to `7c3ca00`"})))


@pytest.mark.unit
def test_a_revision_the_incident_read_is_shown_short_in_every_part_of_a_line() -> None:
    some_line = NarrationLine(at=DONT_CARE_MOMENT, kind="action-taken", who="Mitigation",
                              text=f"Rolled [io-shop] back off revision [{SOME_REVISION}]",
                              before_emphasis="Rolled ", emphasis="[io-shop]",
                              after_emphasis=f" back off revision [{SOME_REVISION}]",
                              outside_the_walk=False,
                              may_rule_out=DONT_CARE_MAY_RULE_OUT, tells=DONT_CARE_EVENTS)

    Scenario() \
        .given(
            some_line
        ) \
        .when(
            lambda: shown(some_line, {SOME_REVISION: _shown_by(SOME_REVISION[:7])},
                          NO_PULL_REQUESTS)
        ) \
        .then(
            the_answer_was(some_line.model_copy(update={
                "text": f"Rolled `io-shop` back off revision {SOME_REVISION[:7]}",
                "emphasis": "`io-shop`",
                "after_emphasis": f" back off revision {SOME_REVISION[:7]}",
                "links": {SOME_REVISION[:7]: _the_commit_of(SOME_REVISION)}})))


@pytest.mark.unit
def test_a_revision_shown_short_leads_to_its_commit() -> None:
    # Short, it is a name a reader cannot look up by hand.
    some_line = NarrationLine(at=DONT_CARE_MOMENT, kind="action-taken", who="Mitigation",
                              text=f"Rolled [io-shop] back off revision [{SOME_REVISION}]",
                              outside_the_walk=False,
                              may_rule_out=DONT_CARE_MAY_RULE_OUT, tells=DONT_CARE_EVENTS)

    Scenario() \
        .given(
            some_line
        ) \
        .when(
            lambda: shown(some_line, {SOME_REVISION: _shown_by(SOME_REVISION[:7])},
                          NO_PULL_REQUESTS).links
        ) \
        .then(
            the_answer_was({SOME_REVISION[:7]: _the_commit_of(SOME_REVISION)}))


@pytest.mark.unit
def test_a_revision_a_line_does_not_name_gives_it_no_link() -> None:
    # Every revision the incident read is handed to every line; a line leads
    # only where it names.
    some_line = NarrationLine(at=DONT_CARE_MOMENT, kind="action-taken", who="Mitigation",
                              text="Restarted [io-shop]",
                              outside_the_walk=False,
                              may_rule_out=DONT_CARE_MAY_RULE_OUT, tells=DONT_CARE_EVENTS)

    Scenario() \
        .given(
            some_line
        ) \
        .when(
            lambda: shown(some_line, {SOME_REVISION: _shown_by(SOME_REVISION[:7])},
                          NO_PULL_REQUESTS).links
        ) \
        .then(
            the_answer_was({}))


@pytest.mark.unit
def test_a_revision_named_by_a_start_of_it_is_shown_short_and_leads_to_its_commit() -> None:
    # The model names a revision by as much of it as it likes - eight
    # characters, often. Shown as it wrote it, one page names one revision two
    # ways, and only one of them opens.
    some_line = NarrationLine(at=DONT_CARE_MOMENT, kind="hypothesis-formed",
                              who="Investigator",
                              text=f"[{SOME_REVISION[:8]}] made every page slow",
                              outside_the_walk=False,
                              may_rule_out=DONT_CARE_MAY_RULE_OUT, tells=DONT_CARE_EVENTS)

    Scenario() \
        .given(
            some_line
        ) \
        .when(
            lambda: shown(some_line, {SOME_REVISION: _shown_by(SOME_REVISION[:7])},
                          NO_PULL_REQUESTS)
        ) \
        .then(
            the_answer_was(some_line.model_copy(update={
                "text": f"{SOME_REVISION[:7]} made every page slow",
                "links": {SOME_REVISION[:7]: _the_commit_of(SOME_REVISION)}})))


@pytest.mark.unit
def test_a_start_two_revisions_share_is_shown_as_code_leading_nowhere() -> None:
    # It names neither, so nothing here can say which: a name like any other,
    # and opening nowhere.
    some_line = NarrationLine(at=DONT_CARE_MOMENT, kind="hypothesis-formed",
                              who="Investigator",
                              text=f"[{SOME_REVISION[:7]}] made every page slow",
                              outside_the_walk=False,
                              may_rule_out=DONT_CARE_MAY_RULE_OUT, tells=DONT_CARE_EVENTS)

    Scenario() \
        .given(
            some_line
        ) \
        .when(
            lambda: shown(some_line, {
                SOME_REVISION: _shown_by(SOME_REVISION[:8]),
                SOME_RIVAL: ShownRevision(short=SOME_RIVAL[:8],
                                          address=_the_commit_of(SOME_RIVAL))}, NO_PULL_REQUESTS)
        ) \
        .then(
            the_answer_was(some_line.model_copy(update={
                "text": f"`{SOME_REVISION[:7]}` made every page slow"})))


@pytest.mark.unit
def test_a_line_shown_twice_reads_as_it_did_shown_once() -> None:
    # Its links are read off what it names, so showing it again keeps them.
    some_line = NarrationLine(at=DONT_CARE_MOMENT, kind="action-taken", who="Mitigation",
                              text=f"Rolled [io-shop] back off revision [{SOME_REVISION}]",
                              outside_the_walk=False,
                              may_rule_out=DONT_CARE_MAY_RULE_OUT, tells=DONT_CARE_EVENTS)
    some_revisions = {SOME_REVISION: _shown_by(SOME_REVISION[:7])}

    Scenario() \
        .given(
            once := shown(some_line, some_revisions, NO_PULL_REQUESTS)
        ) \
        .when(
            lambda: shown(once, some_revisions, NO_PULL_REQUESTS)
        ) \
        .then(
            the_answer_was(once))


@pytest.mark.unit
def test_words_of_the_walk_are_said_as_the_document_shows_them() -> None:
    # The postmortem's timeline, and every sentence code says in a row's words,
    # say a row by this one function - so the two read alike: the revision
    # short and bare, the fix by its name, and every other quoted name as code.
    some_short = SOME_REVISION[:7]
    some_service = "io-shop"

    Scenario() \
        .when(
            lambda: said_as_the_document_shows(
                f"Rolled [{some_service}] back off [{SOME_REVISION}] - a draft is open at "
                f"{SOME_PULL_REQUEST}", {SOME_REVISION: some_short}, SOME_PULL_REQUESTS)
        ) \
        .then(
            the_answer_was(f"Rolled `{some_service}` back off {some_short} - a draft is open at "
                           f"{SOME_PULL_REQUESTS[SOME_PULL_REQUEST]}"))


@pytest.mark.unit
@NOWHERE_TO_OPEN
def test_a_revision_is_said_short_only_where_its_change_can_be_opened(
    deployed_from: RevisionSource | None
) -> None:
    # A short form leads to its commit; a revision with nowhere to open stays
    # whole, which a reader can still look up by hand.
    some_short = SOME_REVISION[:7]
    some_short_rival = SOME_RIVAL[:8]

    Scenario() \
        .given(
            an_opened_deploy := CitedChange(label=DONT_CARE_LABEL,
                                            change=_a_deploy(SOME_REVISION),
                                            short_reference=some_short),
            a_deploy_nowhere_to_open := CitedChange(
                label=DONT_CARE_LABEL,
                change=_a_deploy(SOME_RIVAL).model_copy(
                    update={"revision_source": deployed_from}),
                short_reference=some_short_rival)
        ) \
        .when(
            lambda: the_short_forms([an_opened_deploy, a_deploy_nowhere_to_open])
        ) \
        .then(
            the_answer_was({SOME_REVISION: some_short}))


@pytest.mark.unit
def test_a_pull_request_is_shown_by_its_name_leading_to_its_address() -> None:
    # An address is a name for a browser. A reader is told the one Argus gives
    # the pull request everywhere it mentions it, and it opens there.
    some_line = NarrationLine(at=DONT_CARE_MOMENT, kind="fix-attempted", who="Code-Fix",
                              text=f"Proposed a fix as a draft pull request - {SOME_PULL_REQUEST}",
                              before_emphasis="Proposed a fix as a draft pull request - ",
                              emphasis=SOME_PULL_REQUEST, names_url=SOME_PULL_REQUEST,
                              outside_the_walk=False,
                              may_rule_out=DONT_CARE_MAY_RULE_OUT, tells=DONT_CARE_EVENTS)

    Scenario() \
        .given(
            some_line
        ) \
        .when(
            lambda: shown(some_line, NO_REVISIONS, SOME_PULL_REQUESTS)
        ) \
        .then(
            the_answer_was(some_line.model_copy(update={
                "text": "Proposed a fix as a draft pull request - PR #7",
                "emphasis": "PR #7",
                "links": {"PR #7": SOME_PULL_REQUEST}})))


@pytest.mark.unit
def test_a_pull_request_a_line_about_something_else_names_is_shown_by_its_name() -> None:
    # Not only the line that proposed it: the escalation it left the incident
    # in names it too, and a reader is told the one name there as well.
    some_line = NarrationLine(at=DONT_CARE_MOMENT, kind="status-changed", who="Orchestrator",
                              text="Moved the incident to ESCALATED - a draft pull request is "
                                   f"open at {SOME_PULL_REQUEST}",
                              before_emphasis="Moved the incident to ", emphasis="ESCALATED",
                              after_emphasis=" - a draft pull request is open at "
                                             f"{SOME_PULL_REQUEST}",
                              outside_the_walk=False,
                              may_rule_out=DONT_CARE_MAY_RULE_OUT, tells=DONT_CARE_EVENTS)

    Scenario() \
        .given(
            some_line
        ) \
        .when(
            lambda: shown(some_line, NO_REVISIONS, SOME_PULL_REQUESTS)
        ) \
        .then(
            the_answer_was(some_line.model_copy(update={
                "text": "Moved the incident to ESCALATED - a draft pull request is open at PR #7",
                "after_emphasis": " - a draft pull request is open at PR #7",
                "links": {"PR #7": SOME_PULL_REQUEST}})))


@pytest.mark.unit
def test_an_address_that_only_starts_as_a_pull_request_s_does_is_shown_as_written() -> None:
    # Matched whole: the seventieth pull request is not the seventh.
    some_line = NarrationLine(at=DONT_CARE_MOMENT, kind="fix-attempted", who="Code-Fix",
                              text=f"Proposed a fix as a draft pull request - {SOME_PULL_REQUEST}0",
                              outside_the_walk=False,
                              may_rule_out=DONT_CARE_MAY_RULE_OUT, tells=DONT_CARE_EVENTS)

    Scenario() \
        .given(
            some_line
        ) \
        .when(
            lambda: shown(some_line, NO_REVISIONS, SOME_PULL_REQUESTS)
        ) \
        .then(
            the_answer_was(some_line))


@pytest.mark.unit
def test_a_pull_request_shown_twice_still_leads_to_its_address() -> None:
    # Shown once, the line no longer says the address; its link is read off the
    # name it says instead.
    some_line = NarrationLine(at=DONT_CARE_MOMENT, kind="fix-attempted", who="Code-Fix",
                              text=f"Proposed a fix as a draft pull request - {SOME_PULL_REQUEST}",
                              outside_the_walk=False,
                              may_rule_out=DONT_CARE_MAY_RULE_OUT, tells=DONT_CARE_EVENTS)

    Scenario() \
        .given(
            once := shown(some_line, NO_REVISIONS, SOME_PULL_REQUESTS)
        ) \
        .when(
            lambda: shown(once, NO_REVISIONS, SOME_PULL_REQUESTS)
        ) \
        .then(
            the_answer_was(once))


@pytest.mark.unit
def test_each_pull_request_the_incident_opened_is_said_by_argus_s_name_for_it() -> None:
    # An attempt that opened nothing names no pull request.
    Scenario() \
        .given(
            some_events := [_a_fix_proposed_as(7, SOME_PULL_REQUEST),
                            FixAttempted(incident_id=new_id(), outcome=FixOutcome.NOT_POSSIBLE,
                                         pull_request=None, detail="dont care")]
        ) \
        .when(
            lambda: the_pull_requests(some_events)
        ) \
        .then(
            the_answer_was({SOME_PULL_REQUEST: "PR #7"}))


@pytest.mark.unit
def test_a_revision_whose_short_form_is_all_digits_still_leads_to_its_commit() -> None:
    # Seven hex characters are all digits for about one revision in
    # twenty-seven, and a short form like that reads as a number to anything
    # looking for revisions it does not know. This one it knows.
    some_digits_first = "3398001abab0000000000000000000000000000c"
    some_line = NarrationLine(at=DONT_CARE_MOMENT, kind="action-taken", who="Mitigation",
                              text=f"Rolled [io-shop] back off revision [{some_digits_first}]",
                              outside_the_walk=False,
                              may_rule_out=DONT_CARE_MAY_RULE_OUT, tells=DONT_CARE_EVENTS)

    Scenario() \
        .given(
            some_line
        ) \
        .when(
            lambda: shown(some_line, {some_digits_first: ShownRevision(
                short=some_digits_first[:7], address=_the_commit_of(some_digits_first))},
                          NO_PULL_REQUESTS).links
        ) \
        .then(
            the_answer_was({some_digits_first[:7]: _the_commit_of(some_digits_first)}))


@pytest.mark.unit
def test_a_line_a_person_wrote_is_shown_as_they_wrote_it() -> None:
    # Their brackets are theirs, and not Argus's way of quoting a name - and
    # so is a revision they wrote whole.
    some_line = NarrationLine(at=DONT_CARE_MOMENT, kind="person-wrote", who="kuki",
                              text=f"the [checkout] flag again, or {SOME_REVISION}?",
                              outside_the_walk=True,
                              may_rule_out=DONT_CARE_MAY_RULE_OUT, tells=DONT_CARE_EVENTS)

    Scenario() \
        .given(
            some_line
        ) \
        .when(
            lambda: shown(some_line, {SOME_REVISION: _shown_by(SOME_REVISION[:7])},
                          NO_PULL_REQUESTS)
        ) \
        .then(
            the_answer_was(some_line))


@pytest.mark.unit
def test_a_revision_a_candidate_names_is_shown_short_in_its_claim_subject_and_findings() -> None:
    # The candidates under a line are shown with it. Left whole there, a
    # revision read as noise beside the changes table naming it short, and led
    # nowhere.
    some_line = NarrationLine(
        at=DONT_CARE_MOMENT, kind="hypothesis-formed", who="Investigator",
        text="Formed one candidate",
        candidates=[CandidateLine(hypothesis_id="dont care", number=1,
                                  summary=f"The deploy of [{SOME_REVISION}] broke it",
                                  subject=SOME_REVISION, confidence=None,
                                  evidence=[Finding(text=f"{SOME_REVISION} rewrote it")])],
        outside_the_walk=False,
        may_rule_out=DONT_CARE_MAY_RULE_OUT, tells=DONT_CARE_EVENTS)

    Scenario() \
        .given(
            some_line
        ) \
        .when(
            lambda: shown(some_line, {SOME_REVISION: _shown_by(SOME_REVISION[:7])},
                          NO_PULL_REQUESTS)
        ) \
        .then(
            the_answer_was(some_line.model_copy(update={
                "candidates": [some_line.candidates[0].model_copy(update={
                    "summary": f"The deploy of {SOME_REVISION[:7]} broke it",
                    "subject": SOME_REVISION[:7],
                    "evidence": [Finding(text=f"{SOME_REVISION[:7]} rewrote it")]})],
                "links": {SOME_REVISION[:7]: _the_commit_of(SOME_REVISION)}})))


@pytest.mark.unit
def test_a_revision_a_candidate_moved_from_or_to_is_shown_short_and_leads_to_its_commit() -> None:
    # A candidate blaming a deploy names the move as two revisions. Left whole,
    # they read as noise beside the same candidate's subject named short, and
    # led nowhere.
    some_line = NarrationLine(
        at=DONT_CARE_MOMENT, kind="hypothesis-formed", who="Investigator",
        text="Formed one candidate",
        candidates=[CandidateLine(hypothesis_id="dont care", number=1, summary="dont care",
                                  subject=None, confidence=None,
                                  moved_from=SOME_RIVAL, moved_to=SOME_REVISION, evidence=[])],
        outside_the_walk=False,
        may_rule_out=DONT_CARE_MAY_RULE_OUT, tells=DONT_CARE_EVENTS)

    Scenario() \
        .given(
            some_line
        ) \
        .when(
            lambda: shown(some_line, {
                SOME_REVISION: _shown_by(SOME_REVISION[:8]),
                SOME_RIVAL: ShownRevision(short=SOME_RIVAL[:8],
                                          address=_the_commit_of(SOME_RIVAL))}, NO_PULL_REQUESTS)
        ) \
        .then(
            the_answer_was(some_line.model_copy(update={
                "candidates": [some_line.candidates[0].model_copy(update={
                    "moved_from": SOME_RIVAL[:8],
                    "moved_to": SOME_REVISION[:8]})],
                "links": {SOME_REVISION[:8]: _the_commit_of(SOME_REVISION),
                          SOME_RIVAL[:8]: _the_commit_of(SOME_RIVAL)}})))


@pytest.mark.unit
def test_each_revision_the_incident_read_is_said_as_short_as_names_it_alone() -> None:
    # A deploy's revision, and a rival's that starts alike for seven characters
    # and so takes eight - each opening where it was committed. A flag's name is
    # no revision, and is neither shortened nor linked.
    Scenario() \
        .given(
            some_events := [_changes_read(_a_deploy(SOME_REVISION), _a_deploy(SOME_RIVAL),
                                          _a_flag_toggle("monthly-spend-feature"))]
        ) \
        .when(
            lambda: the_revisions(some_events)
        ) \
        .then(
            the_answer_was({
                SOME_REVISION: ShownRevision(short=SOME_REVISION[:8],
                                             address=_the_commit_of(SOME_REVISION)),
                SOME_RIVAL: ShownRevision(short=SOME_RIVAL[:8],
                                          address=_the_commit_of(SOME_RIVAL))}))


@pytest.mark.unit
@NOWHERE_TO_OPEN
def test_a_revision_with_nowhere_to_open_is_none_a_line_leads_from(
    deployed_from: RevisionSource | None
) -> None:
    some_deploy = _a_deploy(SOME_REVISION).model_copy(update={"revision_source": deployed_from})

    Scenario() \
        .given(some_events := [_changes_read(some_deploy)]) \
        .when(lambda: the_revisions(some_events)) \
        .then(the_answer_was({}))


def _shown_by(short: str) -> ShownRevision:
    """SOME_REVISION as a line shows it: by `short`, opening at its commit."""
    return ShownRevision(short=short, address=_the_commit_of(SOME_REVISION))


def _the_commit_of(revision: str) -> str:
    return f"https://github.invalid/acme/shop/commit/{revision}"


def _changes_read(*changes: ChangeEvent) -> ChangesRetrieved:
    return ChangesRetrieved(incident_id=new_id(), window_start="dont care",
                            window_end="dont care", changes=list(changes))


def _a_deploy(revision: str) -> ChangeEvent:
    """A deploy of `revision`, which can be opened where its repository is."""
    return ChangeEvent(kind=ChangeKind.DEPLOY, occurred_at=parse_iso("2026-10-11T12:00:00Z"),
                       reference=revision, summary="dont care",
                       revision_source=RevisionSource(
                           repository="acme/shop",
                           pages=RevisionPages(
                               repository_address="https://github.invalid/acme/shop",
                               revision_address=_the_commit_of(revision))))


def _a_fix_proposed_as(number: int, url: str) -> FixAttempted:
    return FixAttempted(incident_id=new_id(), outcome=FixOutcome.PROPOSED,
                        pull_request=OpenedPullRequest(number=number, url=url,
                                                       branch="argus/fix-abc"),
                        detail="dont care")


def _a_flag_toggle(flag: str) -> ChangeEvent:
    return ChangeEvent(kind=ChangeKind.FLAG_TOGGLE, occurred_at=parse_iso("2026-10-11T12:00:00Z"),
                       reference=flag, summary="dont care")
