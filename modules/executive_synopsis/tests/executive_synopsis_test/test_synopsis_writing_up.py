"""One incident's synopsis, from its record to the writer of it.

The record is a port and the writer is handed in, so what is under test is what
lies between them: that the incident is read and its response priced before
anything is worded, that the writer is handed the page's own words, and who is
asked for a client and under which incident.

What a price comes to is `test_synopsis_pricing.py`'s, how each figure is worded
`postmortem_rendering`'s, and what the writer makes of what it is handed
`test_synopsis_writing.py`'s - an outage on the run's last try among it, in
`test_synopsis_conversation.py`.
"""

from __future__ import annotations

import inspect
from collections.abc import Callable, Mapping
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from typing import Any
from unittest.mock import MagicMock, create_autospec

import pytest
from agent_runtime import LLMClient
from argus_testkit import (
    Assertion,
    Kept,
    Scenario,
    all_of,
    an_error_was_raised,
    attempting,
    nothing_was_collected,
    the_answer_was,
    the_error_mentioned,
    these_were_collected,
)
from conversation_contract import Report, ReportChannel
from core import new_id
from core.models import Alert, IncidentStatus
from core.replay import CallType, Replay, ReplayEntry
from executive_synopsis import WrittenUpIncidents, write_synopsis_for
from executive_synopsis.synopsis_writing import write_executive_synopsis
from incident_cost import PayBand, PayBands
from incident_events import AlertAcknowledged, IncidentEvent, StatusChanged
from postmortem_contract import (
    CitedEvidence,
    ExecutiveSynopsisDocument,
    Impact,
    ImpactExtent,
    Postmortem,
    PricedResponse,
    SynopsisFigure,
    TitleMinutes,
    WrittenUpIncident,
)
from postmortem_rendering import the_synopsis_figures_said

from executive_synopsis_test.framework.builders import (
    SOME_CURRENCY,
    a_band_source_counting_reads_into,
    a_band_source_pricing,
    a_model_answering_in_turn,
    some_money,
)

SOME_INCIDENT_ID = "6f1c2a8e-4b1d-4c6e-9a51-0d2f3b7e8c11"
SOME_ALERT = Alert(service="io-shop", alert_name="HighErrorRate")
DONT_CARE_MOMENT = datetime(2026, 10, 21, 19, 30, tzinfo=UTC)

# What the stored postmortem measured.
SOME_MINUTES = 7
SOME_SECONDS = 12
SOME_PEAK_ERROR_RATE = 0.34
SOME_LOSS = Decimal(184)
SOME_ROOT_CAUSE = "The divisor was never guarded."
SOME_LOG_MESSAGE = CitedEvidence(label="G3fa2", text="ZeroDivisionError in monthly_average")

# A working year of 2,000 hours is 120,000 minutes, so a band whose midpoint is
# that many prices a minute at one, and a response at as many as its minutes.
SOME_TITLE = "Senior Kuki"
TWO_SENIORS = TitleMinutes(title=SOME_TITLE, responders=2, minutes=30)
WORKING_YEAR = 2000.0
MINUTES_A_WORKING_YEAR = Decimal(WORKING_YEAR) * 60
A_BAND = PayBand(minimum=MINUTES_A_WORKING_YEAR / 2, midpoint=MINUTES_A_WORKING_YEAR,
                 maximum=MINUTES_A_WORKING_YEAR * 2, currency=SOME_CURRENCY)
THEIR_COST = Decimal(TWO_SENIORS.minutes)

# A person's report that ended it, which the stored postmortem holds nothing of.
SOME_PLATFORM = "PagerDuty"
SOME_REPORT = Report(by="Some Person", channel=ReportChannel.ON_CALL_PLATFORM,
                     platform=SOME_PLATFORM, note="turned the flag off by hand")
AS_THE_PAGE_SAYS_THE_REPORT = (
    f'{SOME_REPORT.by}: resolved it from {SOME_PLATFORM} - "{SOME_REPORT.note}"')

# What the page says where a postmortem holds no summary, in its words.
NO_SUMMARY_WRITTEN = "No summary was written."

# What a write-up is noted asking for.
THE_RECORD = "the record"
THE_PAY_BANDS = "the pay bands"
THE_WRITER_S_CLIENT = "the writer's client"
THE_JUDGE_S_CLIENT = "the judge's client"
WHETHER_IT_IS_THE_LAST_TRY = "whether it is the last try"

# The parameter a synopsis is handed its writer by.
WRITE = "write"

# What the writer handed in answers with.
A_SYNOPSIS = ExecutiveSynopsisDocument(overview="Checkout failed, and Argus turned the flag off.")


@pytest.mark.unit
def test_a_synopsis_is_written_of_the_stored_postmortem_and_handed_back_as_written() -> None:
    a_postmortem = _a_stored_postmortem()

    Scenario() \
        .given(
            the_incidents := _a_record_of(_written_up(a_postmortem)),
            a_writer := _a_writer()
        ) \
        .when(
            lambda: write_synopsis_for(
                SOME_INCIDENT_ID,
                incidents=the_incidents,
                money=some_money(),
                client_for=_a_dont_care_client(),
                judge_for=_a_dont_care_client(),
                address_of=_the_page_of,
                write=a_writer
            )
        ) \
        .then(all_of(
            the_answer_was(A_SYNOPSIS),
            _it_was_read_once(the_incidents, SOME_INCIDENT_ID),
            _written_of(a_writer, a_postmortem),
            _written_with(a_writer, {"incident_id": SOME_INCIDENT_ID,
                                     "service": SOME_ALERT.service})
        ))


@pytest.mark.unit
def test_the_figures_are_worded_as_the_page_s_tiles_with_the_response_s_cost_among_them() -> None:
    # The cost is named only where the response was priced before the figures
    # were worded: priced after, it goes unnamed and nothing says so. In order,
    # because the writer's request lists them as they come.
    Scenario() \
        .given(
            the_incidents := _a_record_of(_written_up(_a_stored_postmortem())),
            a_writer := _a_writer()
        ) \
        .when(
            lambda: write_synopsis_for(
                SOME_INCIDENT_ID,
                incidents=the_incidents,
                money=some_money(bands=a_band_source_pricing({SOME_TITLE: A_BAND}),
                                 working_hours_a_year=WORKING_YEAR),
                client_for=_a_dont_care_client(),
                judge_for=_a_dont_care_client(),
                address_of=_the_page_of,
                write=a_writer
            )
        ) \
        .then(
            _worded_in_order(a_writer, "figures", {
                SynopsisFigure.DURATION: f"{SOME_MINUTES}m {SOME_SECONDS}s",
                SynopsisFigure.PEAK_ERROR_RATE: f"{SOME_PEAK_ERROR_RATE:.1%}",
                SynopsisFigure.CUSTOMER_LOSS: _as_money(SOME_LOSS),
                SynopsisFigure.RESPONDERS: str(TWO_SENIORS.responders),
                SynopsisFigure.ENGINEER_MINUTES: f"{TWO_SENIORS.minutes} min",
                SynopsisFigure.RESPONDER_COST: _as_money(THEIR_COST)
            })
        )


@pytest.mark.unit
def test_the_figures_are_said_too_as_the_page_s_prose_says_them() -> None:
    a_postmortem = _a_stored_postmortem()
    the_response_priced = PricedResponse(responder_cost_estimate=THEIR_COST,
                                         responder_cost_currency=SOME_CURRENCY)

    Scenario() \
        .given(
            the_incidents := _a_record_of(_written_up(a_postmortem)),
            a_writer := _a_writer()
        ) \
        .when(
            lambda: write_synopsis_for(
                SOME_INCIDENT_ID,
                incidents=the_incidents,
                money=some_money(bands=a_band_source_pricing({SOME_TITLE: A_BAND}),
                                 working_hours_a_year=WORKING_YEAR),
                client_for=_a_dont_care_client(),
                judge_for=_a_dont_care_client(),
                address_of=_the_page_of,
                write=a_writer
            )
        ) \
        .then(
            _worded_in_order(a_writer, "said", the_synopsis_figures_said(
                a_postmortem, SOME_ALERT, the_response_priced))
        )


@pytest.mark.unit
def test_the_response_is_priced_from_the_postmortem_s_minutes_by_title() -> None:
    Scenario() \
        .given(
            the_incidents := _a_record_of(_written_up(_a_stored_postmortem())),
            a_writer := _a_writer()
        ) \
        .when(
            lambda: write_synopsis_for(
                SOME_INCIDENT_ID,
                incidents=the_incidents,
                money=some_money(bands=a_band_source_pricing({SOME_TITLE: A_BAND}),
                                 working_hours_a_year=WORKING_YEAR),
                client_for=_a_dont_care_client(),
                judge_for=_a_dont_care_client(),
                address_of=_the_page_of,
                write=a_writer
            )
        ) \
        .then(
            _priced_as(a_writer, [TWO_SENIORS], THEIR_COST)
        )


@pytest.mark.unit
def test_a_person_s_resolution_is_read_off_the_account() -> None:
    # One reported after the postmortem was stored is in the account alone.
    Scenario() \
        .given(
            the_incidents := _a_record_of(_written_up(_a_stored_postmortem(),
                                                      ended_by=SOME_REPORT)),
            a_writer := _a_writer()
        ) \
        .when(
            lambda: write_synopsis_for(
                SOME_INCIDENT_ID,
                incidents=the_incidents,
                money=some_money(),
                client_for=_a_dont_care_client(),
                judge_for=_a_dont_care_client(),
                address_of=_the_page_of,
                write=a_writer
            )
        ) \
        .then(
            _written_with(a_writer, {"resolution": (AS_THE_PAGE_SAYS_THE_REPORT,)})
        )


@pytest.mark.unit
def test_the_document_judged_against_is_the_postmortem_as_its_reader_reads_it() -> None:
    # As the page says it, not as the row holds it: a sentence the page writes
    # for an empty field, the page's own address, and who ended it are all read
    # by whoever holds the overview to the document.
    Scenario() \
        .given(
            the_incidents := _a_record_of(_written_up(_a_stored_postmortem(),
                                                      ended_by=SOME_REPORT)),
            a_writer := _a_writer()
        ) \
        .when(
            lambda: write_synopsis_for(
                SOME_INCIDENT_ID,
                incidents=the_incidents,
                money=some_money(),
                client_for=_a_dont_care_client(),
                judge_for=_a_dont_care_client(),
                address_of=_the_page_of,
                write=a_writer
            )
        ) \
        .then(
            _the_document_says(a_writer, [SOME_ROOT_CAUSE, NO_SUMMARY_WRITTEN,
                                          _the_page_of(SOME_INCIDENT_ID),
                                          str(SOME_REPORT.note)])
        )


@pytest.mark.unit
def test_the_document_is_handed_over_with_every_label_its_rows_go_by() -> None:
    Scenario() \
        .given(
            the_incidents := _a_record_of(_written_up(_a_stored_postmortem())),
            a_writer := _a_writer()
        ) \
        .when(
            lambda: write_synopsis_for(
                SOME_INCIDENT_ID,
                incidents=the_incidents,
                money=some_money(),
                client_for=_a_dont_care_client(),
                judge_for=_a_dont_care_client(),
                address_of=_the_page_of,
                write=a_writer
            )
        ) \
        .then(
            _written_with(a_writer, {"labels": frozenset({SOME_LOG_MESSAGE.label})})
        )


@pytest.mark.unit
@pytest.mark.parametrize("last_try", [True, False], ids=["last-try", "tries-left"])
def test_an_outage_ends_the_overview_on_the_run_s_last_try_alone(*, last_try: bool) -> None:
    Scenario() \
        .given(
            the_incidents := _a_record_of(_written_up(_a_stored_postmortem())),
            a_writer := _a_writer()
        ) \
        .when(
            lambda: write_synopsis_for(
                SOME_INCIDENT_ID,
                incidents=the_incidents,
                money=some_money(),
                client_for=_a_dont_care_client(),
                judge_for=_a_dont_care_client(),
                address_of=_the_page_of,
                last_try=lambda: last_try,
                write=a_writer
            )
        ) \
        .then(
            _written_with(a_writer, {"outage_ends_it": last_try})
        )


@pytest.mark.unit
def test_the_writer_and_the_judge_each_file_their_calls_under_the_incident() -> None:
    filed: Kept[ReplayEntry] = Kept()
    the_writer_s, the_judge_s = a_model_answering_in_turn(), a_model_answering_in_turn()

    Scenario() \
        .given(
            the_incidents := _a_record_of(_written_up(_a_stored_postmortem())),
            a_writer := _a_writer()
        ) \
        .when(
            lambda: write_synopsis_for(
                SOME_INCIDENT_ID,
                incidents=the_incidents,
                money=some_money(),
                client_for=_a_client_filing_as(THE_WRITER_S_CLIENT, the_writer_s),
                judge_for=_a_client_filing_as(THE_JUDGE_S_CLIENT, the_judge_s),
                address_of=_the_page_of,
                recorder=filed.take,
                write=a_writer
            )
        ) \
        .then(all_of(
            _filed_under(SOME_INCIDENT_ID, filed, [THE_WRITER_S_CLIENT, THE_JUDGE_S_CLIENT]),
            _written_with(a_writer, {"llm": the_writer_s, "judge": the_judge_s})
        ))


@pytest.mark.unit
def test_the_record_is_read_before_the_bands_and_the_last_try_asked_after_all_else() -> None:
    # The bands are another system's to answer, and nothing waits on them with
    # the incident still being read. Each is asked for once: two answers to one
    # question could disagree.
    asked_for: Kept[str] = Kept()

    Scenario() \
        .given(
            the_incidents := _a_record_of(_written_up(_a_stored_postmortem()),
                                          noting_into=asked_for)
        ) \
        .when(
            lambda: write_synopsis_for(
                SOME_INCIDENT_ID,
                incidents=the_incidents,
                money=some_money(bands=_bands_noted_in(asked_for)),
                client_for=_a_client_noted_in(asked_for, THE_WRITER_S_CLIENT),
                judge_for=_a_client_noted_in(asked_for, THE_JUDGE_S_CLIENT),
                address_of=_the_page_of,
                last_try=_a_last_try_noted_in(asked_for),
                write=_a_writer()
            )
        ) \
        .then(
            these_were_collected(asked_for, [THE_RECORD, THE_PAY_BANDS, THE_WRITER_S_CLIENT,
                                             THE_JUDGE_S_CLIENT, WHETHER_IT_IS_THE_LAST_TRY])
        )


@pytest.mark.unit
def test_an_incident_with_no_postmortem_is_refused_before_anything_is_priced_or_written() -> None:
    bands_read: Kept[None] = Kept()

    Scenario() \
        .given(
            the_incidents := _a_record_of(None),
            a_writer := _a_writer()
        ) \
        .when(
            attempting(lambda: write_synopsis_for(
                SOME_INCIDENT_ID,
                incidents=the_incidents,
                money=some_money(bands=a_band_source_counting_reads_into(bands_read)),
                client_for=_a_dont_care_client(),
                judge_for=_a_dont_care_client(),
                address_of=_the_page_of,
                write=a_writer
            ))
        ) \
        .then(all_of(
            an_error_was_raised(ValueError),
            the_error_mentioned(
                f"no postmortem for incident [{SOME_INCIDENT_ID}] to write a synopsis of"),
            nothing_was_collected(bands_read),
            _nothing_was_written(a_writer)
        ))


@pytest.mark.unit
def test_a_synopsis_is_written_by_this_package_s_own_writer_unless_handed_another() -> None:
    # Every case above hands in a writer, and none of them can say who writes
    # where nobody does.
    Scenario() \
        .when(
            lambda: inspect.signature(write_synopsis_for).parameters[WRITE].default
        ) \
        .then(
            _it_is(write_executive_synopsis)
        )


def _a_stored_postmortem() -> Postmortem:
    """A stored postmortem of two seniors' response to a measured outage, with
    no summary written and nothing done to end it."""
    return Postmortem(
        id=new_id(),
        incident_id=SOME_INCIDENT_ID,
        created_at=DONT_CARE_MOMENT,
        root_cause=SOME_ROOT_CAUSE,
        executive_summary=None,
        customer_loss_estimate=SOME_LOSS,
        estimate_currency=SOME_CURRENCY,
        engineer_minutes=TWO_SENIORS.minutes,
        responders=TWO_SENIORS.responders,
        minutes_by_title=[TWO_SENIORS],
        tokens_spent=None,
        assumptions=[],
        impact=Impact(duration=timedelta(minutes=SOME_MINUTES, seconds=SOME_SECONDS),
                      extent=ImpactExtent.MEASURED,
                      peak_error_rate=SOME_PEAK_ERROR_RATE),
        log_messages_read=[SOME_LOG_MESSAGE]
    )


def _written_up(postmortem: Postmortem, ended_by: Report | None = None) -> WrittenUpIncident:
    """The incident `postmortem` is of, resolved on a person's report where
    `ended_by` is one."""
    account: list[IncidentEvent] = [
        AlertAcknowledged(incident_id=SOME_INCIDENT_ID, alert=SOME_ALERT),
        StatusChanged(incident_id=SOME_INCIDENT_ID, to_status=IncidentStatus.RESOLVED,
                      reported=ended_by)
    ]

    return WrittenUpIncident(alert=SOME_ALERT, postmortem=postmortem, account=account)


def _a_record_of(incident: WrittenUpIncident | None,
                 noting_into: Kept[str] | None = None) -> MagicMock:
    """The synopsis's port on the record, answering with `incident` and noting
    in `noting_into` that it was asked."""
    incidents: MagicMock = create_autospec(WrittenUpIncidents, instance=True)

    def written_up(incident_id: str) -> WrittenUpIncident | None:
        if noting_into is not None:
            noting_into.take(THE_RECORD)

        return incident

    incidents.written_up.side_effect = written_up

    return incidents


def _a_writer() -> MagicMock:
    """The package's writer, answering with `A_SYNOPSIS` whatever it is handed."""
    write: MagicMock = create_autospec(write_executive_synopsis)
    write.return_value = A_SYNOPSIS

    return write


def _a_dont_care_client() -> Callable[[Replay], LLMClient]:
    """A factory of clients nothing here may ask: the writer is handed in."""
    return lambda dont_care_replay: a_model_answering_in_turn()


def _a_client_filing_as(target: str, client: LLMClient) -> Callable[[Replay], LLMClient]:
    """A factory answering with `client`, which files one call as `target`
    through the replay it is built on, as a real client files each of its own."""
    def client_for(replay: Replay) -> LLMClient:
        replay.record(call_type=CallType.LLM, target=target, request={}, response={})

        return client

    return client_for


def _a_client_noted_in(asked_for: Kept[str], whose: str) -> Callable[[Replay], LLMClient]:
    def client_for(dont_care_replay: Replay) -> LLMClient:
        asked_for.take(whose)

        return a_model_answering_in_turn()

    return client_for


def _bands_noted_in(asked_for: Kept[str]) -> PayBands:
    def pay_bands() -> Mapping[str, PayBand] | None:
        asked_for.take(THE_PAY_BANDS)

        return {}

    return pay_bands


def _a_last_try_noted_in(asked_for: Kept[str]) -> Callable[[], bool]:
    def last_try() -> bool:
        asked_for.take(WHETHER_IT_IS_THE_LAST_TRY)

        return False

    return last_try


def _the_page_of(incident_id: str) -> str:
    return f"http://argus.example/incidents/{incident_id}"


def _as_money(amount: Decimal) -> str:
    """`amount` as the page writes money: to the cent, its currency after it."""
    return f"{amount:.2f} {SOME_CURRENCY.upper()}"


def _it_was_read_once(incidents: MagicMock, incident_id: str) -> Assertion[object]:
    def assertion(_: object) -> bool:
        asked_about = [asked.args for asked in incidents.written_up.call_args_list]
        if asked_about != [(incident_id,)]:
            raise AssertionError(
                f"Expected the record asked once, for the incident [{incident_id}], "
                f"it was asked for {asked_about}")

        return True

    return assertion


def _the_one_writing(write: MagicMock) -> Any:
    """What the writer was called with, where it was called exactly once."""
    if write.call_count != 1:
        raise AssertionError(
            f"Expected the synopsis written once, it was written [{write.call_count}] times.")

    return write.call_args


def _written_of(write: MagicMock, expected: Postmortem) -> Assertion[object]:
    def assertion(_: object) -> bool:
        written_of = _the_one_writing(write).args
        if written_of != (expected,):
            raise AssertionError(
                f"Expected the synopsis written of the stored postmortem [{expected}], "
                f"it was written of {written_of}")

        return True

    return assertion


def _written_with(write: MagicMock, expected: Mapping[str, object]) -> Assertion[object]:
    """That the writer was handed each of `expected`, by the name it takes it
    by, whatever else it was handed."""
    def assertion(_: object) -> bool:
        handed = _the_one_writing(write).kwargs
        wrong = {name: (wanted, handed.get(name)) for name, wanted in expected.items()
                 if handed.get(name) != wanted}
        if wrong:
            raise AssertionError(
                f"Expected the writer handed {expected}, and it differed in (expected, got) "
                f"{wrong}")

        return True

    return assertion


def _worded_in_order(write: MagicMock,
                     name: str,
                     expected: Mapping[str, str]) -> Assertion[object]:
    """That the writer was handed exactly these figures as `name`, in this
    order - which two equal mappings need not share."""
    def assertion(_: object) -> bool:
        worded = list(_the_one_writing(write).kwargs[name].items())
        if worded != list(expected.items()):
            raise AssertionError(
                f"Expected the writer handed the {name} {list(expected.items())}, in that "
                f"order, got {worded}")

        return True

    return assertion


def _priced_as(write: MagicMock,
               titles: list[TitleMinutes],
               estimate: Decimal) -> Assertion[object]:
    def assertion(_: object) -> bool:
        cost: PricedResponse = _the_one_writing(write).kwargs["cost"]
        priced = [TitleMinutes(title=row.title, responders=row.responders, minutes=row.minutes)
                  for row in cost.cost_by_title]
        if priced != titles or cost.responder_cost_estimate != estimate:
            raise AssertionError(
                f"Expected the writer handed the cost of {titles}, at [{estimate}] in all, "
                f"got the cost of {priced}, at [{cost.responder_cost_estimate}].")

        return True

    return assertion


def _the_document_says(write: MagicMock, expected: list[str]) -> Assertion[object]:
    def assertion(_: object) -> bool:
        document = _the_one_writing(write).kwargs["document"]
        missing = [text for text in expected if text not in document]
        if missing:
            raise AssertionError(
                f"Expected the document to say each of {expected}, and {missing} were not in "
                f"[{document}].")

        return True

    return assertion


def _filed_under(incident_id: str,
                 filed: Kept[ReplayEntry],
                 expected: list[str]) -> Assertion[object]:
    def assertion(_: object) -> bool:
        got = [(entry.incident_id, entry.target) for entry in filed.taken]
        wanted = [(incident_id, target) for target in expected]
        if got != wanted:
            raise AssertionError(f"Expected calls filed as {wanted}, got {got}")

        return True

    return assertion


def _nothing_was_written(write: MagicMock) -> Assertion[object]:
    def assertion(_: object) -> bool:
        if write.called:
            raise AssertionError(
                f"Expected no synopsis written, it was written with {write.call_args_list}")

        return True

    return assertion


def _it_is(expected: object) -> Assertion[object]:
    def assertion(found: object) -> bool:
        if found is not expected:
            raise AssertionError(
                f"Expected a synopsis to be written by [{expected}] unless handed another, and "
                f"it is written by [{found}].")

        return True

    return assertion
