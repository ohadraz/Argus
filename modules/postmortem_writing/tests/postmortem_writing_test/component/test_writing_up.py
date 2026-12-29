"""One incident's write-up, from its record to the document.

What the evidence is made of is `test_gathering.py`'s, and what a document says
of it `test_writing.py`'s. Here is what lies between the walk and both: which
incident is read and when, who is asked, what an outage ends, and what the
writing itself cost.

Driven with no record, no payment provider, no on-call system, no HR source, no
read tier and no model: each is a port, and every one of them is a stand-in
here. The writing between them is real, which is what the figures and the words
reaching the document are the evidence of.
"""

from __future__ import annotations

from collections.abc import Callable, Mapping
from dataclasses import replace
from datetime import datetime, timedelta
from decimal import Decimal
from typing import TypedDict, Unpack
from unittest.mock import MagicMock, call, create_autospec

import pytest
from agent_runtime import LLMClient, ModelUnavailable, ToolDefinition, Transcript, Turn
from argus_testkit import Assertion, Scenario, all_of, an_error_was_raised, attempting
from core import to_iso
from core.replay import CallType, Recorder, Replay, ReplayEntry
from incident_events import OnsetDetected
from postmortem_contract import IncidentSnapshot, PostmortemDocument
from postmortem_writing import IncidentHistory, PostmortemWriter, Sources

from postmortem_writing_test.framework.assertions import (
    reports_no_root_cause,
    reports_root_cause,
    reports_tokens_spent,
)
from postmortem_writing_test.framework.builders import (
    DONT_CARE_INCIDENT_ID,
    ENDED_AT,
    STARTED_AT,
    a_judge_flagging_nothing,
    a_model_answering,
    an_ended_incident,
    some_sources,
)

# Any incident, where all a case asks of it is that it is the one written up.
SOME_INCIDENT_ID = DONT_CARE_INCIDENT_ID

# What a write-up is noted doing, in order: waiting for people to have been told
# about an incident, and reading what it is written from.
TOLD = "waited to have told"
READ = "read"

# Where a call filed here says what it spent, for the history here to count.
TOKENS_FIELD = "tokens"

# What a write-up blames and which model answered, where nothing reads them.
DONT_CARE_ROOT_CAUSE = "dont care"
DONT_CARE_MODEL = "kuki-model"

# Whose client files a call.
THE_WRITER_S_CLIENT = "the writer's client"
THE_JUDGE_S_CLIENT = "the judge's client"


@pytest.mark.component
def test_a_postmortem_is_written_from_the_sources_it_was_handed() -> None:
    # Asserted three ways, because there are three things that could be wired
    # wrongly and still return a document: the answer has to reach the page,
    # the sources handed in have to be the ones measured against, and the
    # client has to be asked for per incident rather than shared.
    some_root_cause = "the checkout fallback flag was switched off"
    windows_asked_about: list[tuple[datetime, datetime]] = []
    clients_asked_for: list[Replay] = []
    # From an onset, since without one no loss is counted and the takings are
    # never asked for.
    some_onset = STARTED_AT - timedelta(minutes=1)
    the_incidents_own_window = (some_onset, ENDED_AT)

    Scenario() \
        .given(
            a_history := _a_history_of(an_ended_incident(followed_by=[
                OnsetDetected(incident_id=SOME_INCIDENT_ID, onset=to_iso(some_onset))
            ]))
        ) \
        .when(
            lambda: _a_postmortem_writer(
                history=a_history,
                sources=some_sources(revenue=_a_revenue_source_noting(windows_asked_about)),
                client_for=_a_model_submitting(some_root_cause, clients_asked_for)
            ).write(SOME_INCIDENT_ID)
        ) \
        .then(all_of(
            reports_root_cause(some_root_cause),
            _the_revenue_source_was_asked_about(the_incidents_own_window,
                                                windows_asked_about),
            _one_client_was_asked_for(clients_asked_for)
        ))


@pytest.mark.component
def test_a_postmortem_on_a_run_s_last_try_is_written_with_its_model_out_of_reach() -> None:
    # No later try will write it up: the incident gets its record, saying it
    # holds no answer, rather than a run failed with none.
    Scenario() \
        .given(
            a_history := _a_history_of(an_ended_incident())
        ) \
        .when(
            lambda: _a_postmortem_writer(
                history=a_history,
                client_for=_a_model_out_of_reach(),
                last_try=lambda: True
            ).write(SOME_INCIDENT_ID)
        ) \
        .then(
            reports_no_root_cause()
        )


@pytest.mark.component
def test_a_postmortem_with_tries_left_leaves_its_model_out_of_reach_to_the_run() -> None:
    # A later try can outlast the outage and write it up whole: ended here, the
    # write-up would be given up on the first try every outage reached.
    Scenario() \
        .given(
            a_history := _a_history_of(an_ended_incident())
        ) \
        .when(
            attempting(lambda: _a_postmortem_writer(
                history=a_history,
                client_for=_a_model_out_of_reach(),
                last_try=lambda: False
            ).write(SOME_INCIDENT_ID))
        ) \
        .then(
            an_error_was_raised(ModelUnavailable)
        )


@pytest.mark.component
def test_a_postmortem_counts_the_tokens_its_own_writing_spent() -> None:
    # What the incident cost Argus includes the write-up. The history answers
    # with what is filed when it is asked, so one asked before the writer ran
    # leaves the writer's own calls out of a figure that claims to be all of
    # them.
    some_tokens_a_call = 9_148
    some_tokens_spent_before_it = 1_204
    filed = [_a_model_call_spending(some_tokens_spent_before_it)]

    Scenario() \
        .given(
            a_history := _a_history_of(an_ended_incident(), counting=filed)
        ) \
        .when(
            lambda: _a_postmortem_writer(
                history=a_history,
                client_for=_a_model_spending(some_tokens_a_call),
                recorder=filed.append
            ).write(SOME_INCIDENT_ID)
        ) \
        .then(
            reports_tokens_spent(some_tokens_spent_before_it + some_tokens_a_call)
        )


@pytest.mark.component
def test_the_writer_and_the_judge_each_file_their_calls_under_the_incident() -> None:
    # The judge's calls are what the write-up cost as much as the writer's are:
    # filed anywhere else, they are left out of the tokens the document counts.
    filed: list[ReplayEntry] = []

    Scenario() \
        .given(
            a_history := _a_history_of(an_ended_incident())
        ) \
        .when(
            lambda: _a_postmortem_writer(
                history=a_history,
                client_for=_a_client_filing_as(THE_WRITER_S_CLIENT, a_model_answering()),
                judge_for=_a_client_filing_as(THE_JUDGE_S_CLIENT, a_judge_flagging_nothing()),
                recorder=filed.append
            ).write(SOME_INCIDENT_ID)
        ) \
        .then(
            _filed_under(SOME_INCIDENT_ID, filed, [THE_WRITER_S_CLIENT, THE_JUDGE_S_CLIENT])
        )


@pytest.mark.component
def test_a_postmortem_reads_its_incident_once_from_the_history_it_was_handed() -> None:
    # Once, because two reads of an incident could disagree.
    Scenario() \
        .given(
            a_history := _a_history_of(an_ended_incident())
        ) \
        .when(
            lambda: _a_postmortem_writer(history=a_history).write(SOME_INCIDENT_ID)
        ) \
        .then(
            _it_was_read_whole_once(a_history, SOME_INCIDENT_ID)
        )


@pytest.mark.component
def test_a_postmortem_waits_for_people_to_have_been_told_before_it_reads() -> None:
    # Before, not after: when people were first told is read with the rest of
    # the evidence, and a wait that came after the reading would wait for a
    # thread the document had already been written without.
    happened: list[str] = []

    Scenario() \
        .given(
            a_history := _a_history_of(an_ended_incident(), noting_into=happened)
        ) \
        .when(
            lambda: _a_postmortem_writer(
                history=a_history,
                told_first=lambda waited_for: happened.append(f"{TOLD} {waited_for}")
            ).write(SOME_INCIDENT_ID)
        ) \
        .then(
            _it_happened_in_order(happened, [f"{TOLD} {SOME_INCIDENT_ID}",
                                             f"{READ} {SOME_INCIDENT_ID}"])
        )


class _Ports(TypedDict, total=False):
    """Any of what a `PostmortemWriter` is built from, named by a case that
    means it."""

    history: IncidentHistory
    sources: Sources
    client_for: Callable[[Replay], LLMClient]
    judge_for: Callable[[Replay], LLMClient]
    recorder: Recorder
    last_try: Callable[[], bool]
    told_first: Callable[[str], None]


def _a_postmortem_writer(**instead: Unpack[_Ports]) -> PostmortemWriter:
    """A writer of an ended incident, on a run with tries left, whose sources
    all answer, whose model answers with what nobody reads, whose judge flags
    nothing, whose receipts nobody reads and who waits for nobody to be told -
    but for what a case names. Built afresh at each call, so no case hears
    another's."""
    built = PostmortemWriter(
        history=_a_history_of(an_ended_incident()),
        sources=some_sources(),
        client_for=_a_model_submitting(DONT_CARE_ROOT_CAUSE, []),
        judge_for=lambda dont_care_replay: a_judge_flagging_nothing(),
        recorder=create_autospec(Recorder, instance=True),
        last_try=lambda: False,
        told_first=lambda dont_care_incident_id: None
    )

    return replace(built, **instead)


def _a_history_of(incident: IncidentSnapshot,
                  counting: list[ReplayEntry] | None = None,
                  noting_into: list[str] | None = None) -> MagicMock:
    """The writer's port on the record, answering with `incident`, and with the
    tokens of whatever `counting` holds for the incident asked about at the
    moment it is asked - and noting `READ` in `noting_into` as the incident is
    read."""
    history: MagicMock = create_autospec(IncidentHistory, instance=True)

    def whole(incident_id: str) -> IncidentSnapshot:
        if noting_into is not None:
            noting_into.append(f"{READ} {incident_id}")

        return incident

    def tokens_spent(incident_id: str) -> int:
        return sum(tokens for entry in counting or []
                   if entry.incident_id == incident_id
                   and isinstance(tokens := entry.response[TOKENS_FIELD], int))

    history.whole.side_effect = whole
    history.tokens_spent.side_effect = tokens_spent

    return history


def _a_revenue_source_noting(
    windows_asked_about: list[tuple[datetime, datetime]]
) -> Callable[[str, datetime, datetime], Mapping[str, Decimal] | None]:
    """A revenue source that cannot answer, noting each window it was asked
    about on the way past - the evidence that it was this incident being
    measured."""
    def revenue(dont_care_service: str,
                started_at: datetime,
                ended_at: datetime) -> Mapping[str, Decimal] | None:
        windows_asked_about.append((started_at, ended_at))

        return None

    return revenue


def _a_model_submitting(root_cause: str,
                        clients_asked_for: list[Replay]) -> Callable[[Replay], LLMClient]:
    """The factory the document asks for a client, noting each time it does.

    A factory rather than a client because the receipt belongs to an incident,
    and this is where that is checked: one document, one client asked for.
    """
    def client_for(replay: Replay) -> LLMClient:
        clients_asked_for.append(replay)

        return a_model_answering(root_cause)

    return client_for


def _a_model_out_of_reach() -> Callable[[Replay], LLMClient]:
    """The factory the document asks for a client, handing back one no call
    reaches."""
    model: MagicMock = create_autospec(LLMClient, instance=True)
    model.converse.side_effect = ModelUnavailable("the model could not be reached for now")

    return lambda dont_care_replay: model


def _a_model_spending(tokens: int) -> Callable[[Replay], LLMClient]:
    """The factory the document asks for a client, handing back one that files
    each call it answers under the incident as the real client does - through
    the receipt it was handed - with the `tokens` it spent."""
    def client_for(replay: Replay) -> LLMClient:
        answering = a_model_answering()

        # The parameter names are the `LLMClient` protocol's own: a stand-in
        # whose parameters are named differently does not satisfy it.
        class Spending:
            def converse(self,
                         transcript: Transcript,
                         tools: list[ToolDefinition],
                         *,
                         within: float | None = None) -> Turn:
                replay.record(call_type=CallType.LLM,
                              target=DONT_CARE_MODEL,
                              request={},
                              response={TOKENS_FIELD: tokens})

                return answering.converse(transcript, tools, within=within)

        return Spending()

    return client_for


def _a_client_filing_as(target: str, client: LLMClient) -> Callable[[Replay], LLMClient]:
    """A factory answering with `client`, which files one call as `target`
    through the replay it is built on, as a real client files each of its own."""
    def client_for(replay: Replay) -> LLMClient:
        replay.record(call_type=CallType.LLM, target=target, request={}, response={})

        return client

    return client_for


def _a_model_call_spending(tokens: int) -> ReplayEntry:
    """A call the incident made before its write-up, as the replay log files it."""
    return ReplayEntry(incident_id=SOME_INCIDENT_ID,
                       call_type=CallType.LLM,
                       target=DONT_CARE_MODEL,
                       request={},
                       response={TOKENS_FIELD: tokens})


def _the_revenue_source_was_asked_about(
    expected: tuple[datetime, datetime],
    windows_asked_about: list[tuple[datetime, datetime]]
) -> Assertion[PostmortemDocument]:
    """The incident's own span, among the windows the source was asked about.

    Among rather than alone: the document compares what the service took while
    it was failing against a calm window before it, so the source is asked
    twice and how the baseline is chosen is the agent's business. What this
    holds is narrower and is the part that would be wrong silently - that the
    incident measured was this one, and not some other window that would come
    back looking exactly like it.
    """
    def assertion(_document: PostmortemDocument) -> bool:
        if expected not in windows_asked_about:
            raise AssertionError(
                f"Expected the revenue source to be asked about {expected}, "
                f"it was asked about {windows_asked_about}")

        return True

    return assertion


def _one_client_was_asked_for(
    clients_asked_for: list[Replay]
) -> Assertion[PostmortemDocument]:
    """One document, one client.

    A client is asked for per incident because the receipt it keeps is filed
    under one - so a path that asked for none took a shared one from somewhere,
    and one that asked twice would file one document's calls under two.
    """
    def assertion(_document: PostmortemDocument) -> bool:
        if len(clients_asked_for) != 1:
            raise AssertionError(
                f"Expected exactly one client to be asked for, "
                f"[{len(clients_asked_for)}] were.")

        return True

    return assertion


def _filed_under(incident_id: str,
                 filed: list[ReplayEntry],
                 expected: list[str]) -> Assertion[object]:
    def assertion(_document: object) -> bool:
        got = [(entry.incident_id, entry.target) for entry in filed]
        wanted = [(incident_id, target) for target in expected]

        if got != wanted:
            raise AssertionError(f"Expected calls filed as {wanted}, got {got}")

        return True

    return assertion


def _it_was_read_whole_once(history: MagicMock, incident_id: str) -> Assertion[object]:
    def assertion(_document: object) -> bool:
        expected = [call(incident_id)]

        if history.whole.call_args_list != expected:
            raise AssertionError(
                f"Expected the history to be asked for the incident whole as {expected}, "
                f"it was asked as {history.whole.call_args_list}")

        return True

    return assertion


def _it_happened_in_order(happened: list[str], expected: list[str]) -> Assertion[object]:
    def assertion(_document: object) -> bool:
        if happened != expected:
            raise AssertionError(
                f"Expected the write-up to do {expected}, in that order, and it did "
                f"{happened}")

        return True

    return assertion
