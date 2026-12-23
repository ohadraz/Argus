"""What an executive synopsis is written from, read off its incident's rows.

The synopsis's writer holds no connection and reads no rows. What it is handed -
the stored postmortem, the incident and its account - is read here, at one
moment, and what the postmortem's page says of them is worded here too.

Driven with no payment provider, no HR source and no model: every one of those is
a plain function in this file. What the postmortem itself is written from is
`postmortem_writing`'s.
"""

from __future__ import annotations

from collections.abc import Callable, Iterator, Mapping
from contextlib import contextmanager

import psycopg
import pytest
from agent_runtime import (
    FLAGS_FIELD,
    Ask,
    LLMClient,
    ModelUnavailable,
    ToolCall,
    ToolDefinition,
    Transcript,
    Turn,
)
from argus_testkit import Assertion, Scenario, an_error_was_raised, attempting
from core import new_id, utc_now
from core.models import Alert, IncidentStatus
from core.replay import Replay
from executive_synopsis import OVERVIEW_FIELD
from incident_cost import MoneySources
from incident_events import AlertAcknowledged, StatusChanged
from incident_record.repository import events, incidents, postmortems
from orchestrator.gathering import ReadingAt, write_synopsis_for
from postgres import Connections, UnitOfWork, connect_from_env
from postmortem_contract import ExecutiveSynopsisDocument, PostmortemDocument

# How many hours a year the bands are divided by, and what the money is said
# in. Any will do: no source here answers, so nothing is priced.
DONT_CARE_WORKING_YEAR = 1800.0
DONT_CARE_CURRENCY = "USD"

# What a stored postmortem blames, where nothing reads it.
DONT_CARE_ROOT_CAUSE = "dont care"

# What the page says where a postmortem holds no summary, in its words.
NO_SUMMARY_WRITTEN = "No summary was written."


@pytest.mark.component
def test_a_synopsis_reads_what_it_is_written_from_at_the_moment_it_is_handed(
    a_clean_database: None
) -> None:
    entered: list[Connections] = []

    with connect_from_env() as conn:
        incident_id = _an_incident_that_ended(conn)
        postmortems.record(conn, incident_id, _a_postmortem_saying(DONT_CARE_ROOT_CAUSE),
                           at=utc_now())

    Scenario() \
        .given(
            incident_id
        ) \
        .when(
            lambda: write_synopsis_for(
                incident_id,
                connections=connect_from_env,
                money=_money_nobody_can_answer_for(),
                client_for=_a_model_overviewing(),
                judge_for=_a_judge_reading_into([]),
                address_of=_the_page_of,
                reading_at=_a_moment_noted_in(entered)
            )
        ) \
        .then(
            _read_at_a_moment_of(entered, [connect_from_env])
        )


@pytest.mark.component
def test_an_overview_is_judged_against_the_stored_postmortem_as_its_reader_reads_it(
    a_clean_database: None
) -> None:
    # As the page says it, not as the row holds it: the judge holds the
    # overview to the document a reader of both would read, sentences the
    # page writes for an empty field among it.
    some_root_cause = "The divisor was never guarded."
    the_judge_read: list[Transcript] = []

    with connect_from_env() as conn:
        incident_id = _an_incident_that_ended(conn)
        postmortems.record(conn, incident_id, _a_postmortem_saying(some_root_cause),
                           at=utc_now())

    Scenario() \
        .given(
            incident_id
        ) \
        .when(
            lambda: write_synopsis_for(
                incident_id,
                connections=connect_from_env,
                money=_money_nobody_can_answer_for(),
                client_for=_a_model_overviewing(),
                judge_for=_a_judge_reading_into(the_judge_read),
                address_of=_the_page_of
            )
        ) \
        .then(
            _the_judge_read(the_judge_read, [some_root_cause, NO_SUMMARY_WRITTEN])
        )


@pytest.mark.component
def test_an_overview_on_a_run_s_last_try_is_given_up_with_its_model_out_of_reach(
    a_clean_database: None
) -> None:
    # No later try will write it: the synopsis is kept without one, saying why,
    # rather than a run failed after its write-up.
    with connect_from_env() as conn:
        incident_id = _an_incident_that_ended(conn)
        postmortems.record(conn, incident_id, _a_postmortem_saying(DONT_CARE_ROOT_CAUSE),
                           at=utc_now())

    Scenario() \
        .given(
            incident_id
        ) \
        .when(
            lambda: write_synopsis_for(
                incident_id,
                connections=connect_from_env,
                money=_money_nobody_can_answer_for(),
                client_for=_a_model_out_of_reach(),
                judge_for=_a_judge_reading_into([]),
                address_of=_the_page_of,
                last_try=lambda: True
            )
        ) \
        .then(
            _the_overview_withheld_saying("the model could not be reached")
        )


@pytest.mark.component
def test_an_overview_with_tries_left_leaves_its_model_out_of_reach_to_the_run(
    a_clean_database: None
) -> None:
    # A later try can outlast the outage and write it: given up here, every
    # outage would leave the synopsis without an overview on the first try.
    with connect_from_env() as conn:
        incident_id = _an_incident_that_ended(conn)
        postmortems.record(conn, incident_id, _a_postmortem_saying(DONT_CARE_ROOT_CAUSE),
                           at=utc_now())

    Scenario() \
        .given(
            incident_id
        ) \
        .when(
            attempting(lambda: write_synopsis_for(
                incident_id,
                connections=connect_from_env,
                money=_money_nobody_can_answer_for(),
                client_for=_a_model_out_of_reach(),
                judge_for=_a_judge_reading_into([]),
                address_of=_the_page_of,
                last_try=lambda: False
            ))
        ) \
        .then(
            an_error_was_raised(ModelUnavailable)
        )


def _an_incident_that_ended(conn: psycopg.Connection) -> str:
    """An incident with both a row and an account of itself, ended resolved.

    The events as well as the rows, because the synopsis words the resolution
    off the account rather than off the status column.
    """
    alert = Alert(service="io-shop", alert_name="HighErrorRate")
    incident_id = incidents.create(conn, alert, at=utc_now())
    events.record(conn, AlertAcknowledged(incident_id=incident_id, alert=alert))
    incidents.transition(conn, incident_id, IncidentStatus.RESOLVED, at=utc_now())
    events.record(conn, StatusChanged(incident_id=incident_id,
                                      to_status=IncidentStatus.RESOLVED))

    return incident_id


def _a_postmortem_saying(root_cause: str) -> PostmortemDocument:
    """A written postmortem saying `root_cause`, and nothing else a section is
    written from."""
    return PostmortemDocument(root_cause=root_cause, executive_summary=None,
                              customer_loss_estimate=None, estimate_currency=None,
                              engineer_minutes=None, responders=None, tokens_spent=None,
                              assumptions=[])


def _the_page_of(incident_id: str) -> str:
    return f"http://argus.example/incidents/{incident_id}"


def _money_nobody_can_answer_for() -> MoneySources:
    """Every port the response is priced through, answered without reaching
    anything: each says it could not answer, which is a real state and the one
    that needs no arithmetic to be right."""
    return MoneySources(revenue=lambda dont_care_start, dont_care_end: None,
                        rates=lambda: None,
                        bands=lambda: None,
                        working_hours_a_year=DONT_CARE_WORKING_YEAR,
                        reporting_currency=DONT_CARE_CURRENCY)


def _a_moment_noted_in(entered: list[Connections]) -> ReadingAt:
    """A stand-in for the moment a synopsis is read at, noting in `entered` the
    connections each was taken over, and handing out one of theirs."""
    @contextmanager
    def a_moment(connections: Connections) -> Iterator[UnitOfWork]:
        entered.append(connections)
        with connections() as work:
            yield work

    return a_moment


class _AModelSubmitting:
    """A stand-in that answers with one submission, first time.

    The parameter names are the `LLMClient` protocol's own rather than this
    file's `dont_care_` convention: a stand-in whose parameters are named
    differently does not satisfy the protocol, and satisfying it is the point.

    It names no tool of its own. Which tool to call comes from the list it is
    offered, so this knows nothing about what the agent asks for - only that
    whatever was offered is what an answer goes back as.
    """

    def __init__(self, answering: Mapping[str, str]) -> None:
        self._answering = answering

    def converse(self,
                 transcript: Transcript,
                 tools: list[ToolDefinition],
                 max_tokens: int | None = None, *,
                 within: float | None = None) -> Turn:
        return Turn(
            text="",
            tool_calls=[ToolCall(id=new_id(),
                                 name=tools[0].name,
                                 arguments=dict(self._answering))],
            input_tokens=0,
            output_tokens=0
        )


def _a_model_overviewing() -> Callable[[Replay], LLMClient]:
    """The factory the overview's writer is asked for by, handing back one
    that writes an overview naming no figure - the postmortem it is of has
    none to name."""
    def client_for(replay: Replay) -> LLMClient:
        return _AModelSubmitting({OVERVIEW_FIELD: "Checkout failed, and Argus turned the "
                                                  "flag off."})

    return client_for


def _a_model_out_of_reach() -> Callable[[Replay], LLMClient]:
    """The factory the overview's writer is asked for by, handing back one no
    call reaches."""
    class OutOfReach:
        def converse(self,
                     transcript: Transcript,
                     tools: list[ToolDefinition],
                     max_tokens: int | None = None, *,
                     within: float | None = None) -> Turn:
            raise ModelUnavailable("the model could not be reached for now")

    def client_for(dont_care_replay: Replay) -> LLMClient:
        return OutOfReach()

    return client_for


class _AJudgeReading:
    """A grounding judge that flags nothing, keeping each transcript it was
    asked to read.

    The parameter names are the `LLMClient` protocol's own, for the reason
    `_AModelSubmitting` gives.
    """

    def __init__(self, read: list[Transcript]) -> None:
        self._read = read

    def converse(self,
                 transcript: Transcript,
                 tools: list[ToolDefinition],
                 max_tokens: int | None = None, *,
                 within: float | None = None) -> Turn:
        self._read.append(transcript)

        return Turn(text="",
                    tool_calls=[ToolCall(id=new_id(), name=tools[0].name,
                                         arguments={FLAGS_FIELD: []})],
                    input_tokens=0,
                    output_tokens=0)


def _a_judge_reading_into(read: list[Transcript]) -> Callable[[Replay], LLMClient]:
    """The factory the grounding judge is asked for by, handing back one that
    flags nothing and keeps what it read in `read`."""
    def judge_for(replay: Replay) -> LLMClient:
        return _AJudgeReading(read)

    return judge_for


def _read_at_a_moment_of(entered: list[Connections],
                         expected: list[Connections]) -> Assertion[object]:
    def assertion(_written: object) -> bool:
        if entered != expected:
            raise AssertionError(
                f"Expected what the synopsis is written from read at one moment, over "
                f"{expected}, and it was read at {len(entered)}, over {entered}."
            )

        return True

    return assertion


def _the_judge_read(read: list[Transcript], expected: list[str]) -> Assertion[object]:
    """That the judge read the overview once, against a document saying each
    of these."""
    def assertion(_: object) -> bool:
        said = ["\n".join(exchange.text for exchange in transcript if isinstance(exchange, Ask))
                for transcript in read]
        missing = [text for text in expected if not said or text not in said[0]]

        if len(said) != 1 or missing:
            raise AssertionError(
                f"Expected the judge to read once, against a document saying each of "
                f"{expected}; it read {len(said)} times, and {missing} were not in {said}.")

        return True

    return assertion


def _the_overview_withheld_saying(expected: str) -> Assertion[ExecutiveSynopsisDocument]:
    def assertion(synopsis: ExecutiveSynopsisDocument) -> bool:
        if synopsis.overview is not None or expected not in (synopsis.withheld_because or ""):
            raise AssertionError(
                f"Expected no overview, withheld for a reason saying [{expected}], got "
                f"[{synopsis.overview}] withheld because [{synopsis.withheld_because}].")

        return True

    return assertion
