from __future__ import annotations

from datetime import UTC, datetime
from decimal import Decimal
from typing import Any

import psycopg
import pytest
from argus_testkit import (
    Assertion,
    Scenario,
    all_of,
    an_error_was_raised,
    attempting,
    calling,
    the_error_mentioned,
)
from core import utc_now
from core.models import Alert
from core.stored import EXECUTIVE_SYNOPSIS, RowUnreadable, Shapes, Stored
from incident_record.repository import synopses
from postgres import connect_from_env
from postmortem_contract import ExecutiveSynopsis, ExecutiveSynopsisDocument, TitleCost

from incident_record_test.framework import no_column_is_empty, written_and_rolled_back
from incident_record_test.framework.assertions import each_field_of
from incident_record_test.framework.builders import an_incident_created_for

# What a step from one shape to the next writes, where no release has shipped a
# step: a value nothing here is written with, so a row carrying it was brought
# up through the step and not read as it was stored.
SOME_OVERVIEW_A_STEP_WROTE = "written by the step to the next shape"
# What a step answers that holds no columns by name.
SOME_ANSWER_THAT_IS_NO_MAPPING: Stored = ["written", "by", "the", "step"]


@pytest.mark.integration
def test_a_complete_synopsis_leaves_no_column_of_its_row_empty() -> None:
    # Both statements name every column of the synopsis, as the postmortem's
    # do, so the question is not whether a column is named but whether a
    # complete synopsis reaches its row complete.
    dont_care_overview = "dont care"
    dont_care_reason = "dont care"
    dont_care_title = "dont care"
    dont_care_shared_page = "dont care"
    dont_care_amount = Decimal("1.00")
    dont_care_currency = "usd"
    dont_care_basis = ["dont care"]
    a_complete_synopsis = ExecutiveSynopsisDocument(
        overview=dont_care_overview,
        withheld_because=dont_care_reason,
        cost_by_title=[_a_priced_row(dont_care_title)],
        responder_cost_estimate=dont_care_amount,
        responder_cost_minimum=dont_care_amount,
        responder_cost_maximum=dont_care_amount,
        responder_cost_currency=dont_care_currency,
        response_cost_basis=dont_care_basis,
        response_shared=dont_care_shared_page
    )

    with connect_from_env() as conn:
        incident_id = an_incident_created_for(conn, _an_alert())

        Scenario() \
            .when(
                lambda: synopses.record(conn, incident_id, a_complete_synopsis, at=utc_now())
            ) \
            .then(
                no_column_is_empty(conn, "executive_synopsis", "incident_id", incident_id)
            )


@pytest.mark.integration
def test_a_synopsis_is_dated_by_the_moment_given() -> None:
    # The moment of the event saying it was written, as with the postmortem:
    # one instant on one clock wherever it is said.
    some_moment = datetime(2026, 11, 9, 19, 14, 9, 456789, tzinfo=UTC)

    with connect_from_env() as conn:
        incident_id = an_incident_created_for(conn, _an_alert())

        Scenario() \
            .when(
                lambda: synopses.record(conn, incident_id, _a_synopsis(), at=some_moment)
            ) \
            .then(
                _the_stored_synopsis_was_written_at(conn, incident_id, some_moment)
            )


@pytest.mark.integration
def test_a_synopsis_written_again_replaces_the_one_before_it() -> None:
    # A synopsis step run again from its checkpoint writes the synopsis again,
    # as a postmortem step does its document. One per incident, and it is the
    # second one, dated as the second one's line is.
    the_first_moment = datetime(2026, 11, 9, 19, 14, 9, 456789, tzinfo=UTC)
    the_second_moment = datetime(2026, 11, 9, 19, 16, 2, 123456, tzinfo=UTC)
    the_first_overview = "the first attempt's overview"
    the_second_overview = "the second attempt's overview"
    one_synopsis = 1

    with connect_from_env() as conn:
        incident_id = an_incident_created_for(conn, _an_alert())

        Scenario() \
            .given(
                calling(lambda: synopses.record(
                    conn, incident_id, _a_synopsis_overviewing(the_first_overview),
                    at=the_first_moment
                ))
            ) \
            .when(
                lambda: synopses.record(
                    conn, incident_id, _a_synopsis_overviewing(the_second_overview),
                    at=the_second_moment
                )
            ) \
            .then(all_of(
                _the_incident_has_synopses(conn, incident_id, one_synopsis),
                _the_stored_synopsis_was_written_at(conn, incident_id, the_second_moment),
                _the_stored_synopsis_overviews(conn, incident_id, the_second_overview)
            ))


@pytest.mark.integration
def test_a_withheld_synopsis_comes_back_withheld_and_saying_why() -> None:
    # No overview is the one state that posts nothing, so it has to come back
    # as no overview - not an empty string the relay would post.
    some_reason = "the overview was refused twice: it wrote out a figure"
    a_withheld_synopsis = _a_synopsis().model_copy(
        update={"overview": None, "withheld_because": some_reason}
    )

    with connect_from_env() as conn:
        incident_id = an_incident_created_for(conn, _an_alert())

        Scenario() \
            .when(
                lambda: synopses.record(conn, incident_id, a_withheld_synopsis, at=utc_now())
            ) \
            .then(
                _the_stored_synopsis_is_withheld_because(conn, incident_id, some_reason)
            )


@pytest.mark.integration
def test_the_cost_by_title_comes_back_whole() -> None:
    # A list of objects carrying amounts, a missing title and missing amounts -
    # each of which can come back as something else: a Decimal as a float, a
    # `None` title as the string "None", an unpriced row as zero.
    some_title = "site reliability engineer"
    some_other_title = "principal engineer"
    some_rows = [
        _a_priced_row(some_title),
        _a_priced_row(None),
        _an_unpriced_row(some_other_title)
    ]

    with connect_from_env() as conn:
        incident_id = an_incident_created_for(conn, _an_alert())
        a_synopsis_with_rows = _a_synopsis().model_copy(update={"cost_by_title": some_rows})

        Scenario() \
            .when(
                lambda: synopses.record(conn, incident_id, a_synopsis_with_rows, at=utc_now())
            ) \
            .then(
                _the_stored_synopsis_carries_the_rows(conn, incident_id, some_rows)
            )


@pytest.mark.integration
def test_the_response_s_totals_and_basis_come_back_whole() -> None:
    # Amounts to four places, which a float would lose, and the basis as the
    # list of lines it was written as.
    some_amount = Decimal("31.5042")
    some_currency = "usd"
    some_basis = ["Working year: annual pay bands divided by 2080 hours",
                  "Pay band: Senior Kuki priced at the midpoint of the title's band"]
    a_priced_synopsis = _a_synopsis().model_copy(update={
        "responder_cost_estimate": some_amount,
        "responder_cost_minimum": some_amount / 2,
        "responder_cost_maximum": some_amount * 2,
        "responder_cost_currency": some_currency,
        "response_cost_basis": some_basis})

    with connect_from_env() as conn:
        incident_id = an_incident_created_for(conn, _an_alert())

        Scenario() \
            .when(
                lambda: synopses.record(conn, incident_id, a_priced_synopsis, at=utc_now())
            ) \
            .then(
                _the_stored_synopsis_is_priced_as(conn, incident_id, a_priced_synopsis)
            )


@pytest.mark.integration
def test_an_incident_with_no_synopsis_has_none() -> None:
    with connect_from_env() as conn:
        incident_id = an_incident_created_for(conn, _an_alert())

        Scenario() \
            .when(
                lambda: synopses.get_by_incident(conn, incident_id)
            ) \
            .then(
                _nothing()
            )


@pytest.mark.integration
def test_a_synopsis_rolled_back_by_its_caller_leaves_none_recorded() -> None:
    # Committing is the caller's. A synopsis that committed on its own would
    # stand after its caller rolled back, and the incident would hold an
    # overview no account says was written.
    with connect_from_env() as conn:
        incident_id = an_incident_created_for(conn, _an_alert())

        Scenario() \
            .given(
                calling(written_and_rolled_back(
                    conn, lambda: synopses.record(conn, incident_id, _a_synopsis(), at=utc_now())
                ))
            ) \
            .when(
                lambda: synopses.get_by_incident(conn, incident_id)
            ) \
            .then(
                _nothing()
            )


@pytest.mark.integration
def test_a_synopsis_written_in_an_older_shape_is_brought_up_before_it_is_read() -> None:
    # Every column together, as the postmortem's are. Read with the shapes of
    # a release one step on, which reads this release's as one step behind.
    one_step_on = Shapes(upcasters={EXECUTIVE_SYNOPSIS: [_a_step_writing_the_overview]})

    with connect_from_env() as conn:
        incident_id = an_incident_created_for(conn, _an_alert())

        Scenario() \
            .given(
                calling(lambda: synopses.record(conn, incident_id, _a_synopsis(),
                                                at=utc_now()))
            ) \
            .when(
                lambda: synopses.get_by_incident(conn, incident_id, one_step_on)
            ) \
            .then(
                _its_overview_is(SOME_OVERVIEW_A_STEP_WROTE)
            )


@pytest.mark.integration
def test_a_synopsis_a_step_brought_up_as_no_mapping_is_refused_in_the_repository_s_words() -> None:
    # As the postmortem's are: the model's fields are spread from the columns
    # by name, and a value holding none is refused before it is spread, naming
    # its kind.
    one_step_on = Shapes(upcasters={EXECUTIVE_SYNOPSIS: [_a_step_answering_no_mapping]})

    with connect_from_env() as conn:
        incident_id = an_incident_created_for(conn, _an_alert())

        Scenario() \
            .given(
                calling(lambda: synopses.record(conn, incident_id, _a_synopsis(),
                                                at=utc_now()))
            ) \
            .when(
                attempting(lambda: synopses.get_by_incident(conn, incident_id, one_step_on))
            ) \
            .then(all_of(
                an_error_was_raised(RowUnreadable),
                the_error_mentioned(EXECUTIVE_SYNOPSIS),
                the_error_mentioned(type(SOME_ANSWER_THAT_IS_NO_MAPPING).__name__)
            ))


@pytest.mark.unit
def test_the_columns_written_are_the_documents_fields() -> None:
    # Named in the repository rather than read off the model, so a field
    # renamed cannot leave its column behind - and held to the model here, so
    # one added is not left unwritten.
    Scenario() \
        .when(lambda: synopses.DOCUMENT_COLUMNS) \
        .then(each_field_of(ExecutiveSynopsisDocument))


def _the_stored_synopsis_was_written_at(conn: psycopg.Connection,
                                        incident_id: str,
                                        moment: datetime) -> Assertion[Any]:
    def assertion(_: Any) -> bool:
        stored = synopses.get_by_incident(conn, incident_id)
        written_at = stored.created_at if stored is not None else None

        if written_at != moment:
            raise AssertionError(
                f"Expected the synopsis to be written at [{moment}], got [{written_at}].")

        return True

    return assertion


def _the_incident_has_synopses(conn: psycopg.Connection,
                               incident_id: str,
                               expected: int) -> Assertion[Any]:
    """How many rows the incident has - counted with SQL of its own, since
    every reader asks for the one synopsis and would find one of two."""
    def assertion(_: Any) -> bool:
        with conn.cursor() as cursor:
            cursor.execute("SELECT count(*) FROM executive_synopsis WHERE incident_id = %s",
                           (incident_id,))
            row = cursor.fetchone()

        counted = row[0] if row is not None else None

        if counted != expected:
            raise AssertionError(
                f"Expected incident [{incident_id}] to have {expected} synopsis row(s), "
                f"it had {counted}.")

        return True

    return assertion


def _the_stored_synopsis_overviews(conn: psycopg.Connection,
                                   incident_id: str,
                                   expected: str) -> Assertion[Any]:
    def assertion(_: Any) -> bool:
        stored = synopses.get_by_incident(conn, incident_id)
        overview = stored.overview if stored is not None else None

        if overview != expected:
            raise AssertionError(f"Expected the overview [{expected}], got [{overview}].")

        return True

    return assertion


def _the_stored_synopsis_is_withheld_because(conn: psycopg.Connection,
                                             incident_id: str,
                                             reason: str) -> Assertion[Any]:
    def assertion(_: Any) -> bool:
        stored = synopses.get_by_incident(conn, incident_id)

        if stored is None:
            raise AssertionError("Expected a synopsis to have been written, none was.")

        if stored.overview is not None or stored.withheld_because != reason:
            raise AssertionError(
                f"Expected no overview, withheld because [{reason}], got the overview "
                f"[{stored.overview}] withheld because [{stored.withheld_because}].")

        return True

    return assertion


def _the_stored_synopsis_carries_the_rows(conn: psycopg.Connection,
                                          incident_id: str,
                                          expected: list[TitleCost]) -> Assertion[Any]:
    def assertion(_: Any) -> bool:
        stored = synopses.get_by_incident(conn, incident_id)

        if stored is None:
            raise AssertionError("Expected a synopsis to have been written, none was.")

        if stored.cost_by_title != expected:
            raise AssertionError(
                f"Expected the synopsis to carry {expected}, and it came back carrying "
                f"{stored.cost_by_title}.")

        return True

    return assertion


def _the_stored_synopsis_is_priced_as(conn: psycopg.Connection,
                                      incident_id: str,
                                      expected: ExecutiveSynopsisDocument) -> Assertion[Any]:
    def assertion(_: Any) -> bool:
        stored = synopses.get_by_incident(conn, incident_id)

        if stored is None:
            raise AssertionError("Expected a synopsis to have been written, none was.")

        wanted = (expected.responder_cost_estimate, expected.responder_cost_minimum,
                  expected.responder_cost_maximum, expected.responder_cost_currency,
                  expected.response_cost_basis)
        got = (stored.responder_cost_estimate, stored.responder_cost_minimum,
               stored.responder_cost_maximum, stored.responder_cost_currency,
               stored.response_cost_basis)
        if got != wanted:
            raise AssertionError(
                f"Expected the synopsis priced as {wanted}, and it came back priced as {got}.")

        return True

    return assertion


def _nothing() -> Assertion[Any]:
    def assertion(found: Any) -> bool:
        if found is not None:
            raise AssertionError(f"Expected no synopsis, got {found}.")

        return True

    return assertion


def _an_alert() -> Alert:
    """The alert the incident a synopsis belongs to was opened by - the row is
    keyed by the incident, and nothing here reads the alert."""
    return Alert(service="dont-care", alert_name="dont-care")


def _a_priced_row(title: str | None) -> TitleCost:
    """A title's row priced to four places, with its bottom and top either side
    of its midpoint - the places a Decimal that came back a float would lose."""
    midpoint = Decimal("11.6667")
    spread = Decimal("2.77")
    return TitleCost(title=title, responders=2, minutes=14,
                     midpoint=midpoint, minimum=midpoint - spread,
                     maximum=midpoint + spread)


def _an_unpriced_row(title: str) -> TitleCost:
    """A title no band prices: its people and minutes known, its amounts not."""
    return TitleCost(title=title, responders=1, minutes=9,
                     midpoint=None, minimum=None, maximum=None)


def _a_synopsis() -> ExecutiveSynopsisDocument:
    """A synopsis whose only interesting field is the one under test."""
    return ExecutiveSynopsisDocument(
        overview="dont care",
        withheld_because=None,
        cost_by_title=[]
    )


def _a_synopsis_overviewing(overview: str) -> ExecutiveSynopsisDocument:
    """A synopsis told apart from another by its overview alone."""
    return _a_synopsis().model_copy(update={"overview": overview})


def _a_step_writing_the_overview(raw: Stored) -> Stored:
    """Passes on anything it cannot write to, as a shipped step does."""
    if not isinstance(raw, dict):
        return raw

    return {**raw, "overview": SOME_OVERVIEW_A_STEP_WROTE}


def _a_step_answering_no_mapping(_: Stored) -> Stored:
    """A step that answers, for any row, a value holding no columns by name."""
    return SOME_ANSWER_THAT_IS_NO_MAPPING


def _its_overview_is(expected: str) -> Assertion[ExecutiveSynopsis | None]:
    def assertion(stored: ExecutiveSynopsis | None) -> bool:
        overview = stored.overview if stored is not None else None

        if overview != expected:
            raise AssertionError(f"Expected the overview [{expected}], got [{overview}].")

        return True

    return assertion
