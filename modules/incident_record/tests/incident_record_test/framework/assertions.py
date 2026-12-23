"""Assertions more than one of this package's suites makes."""

from __future__ import annotations

from argus_testkit import Assertion
from conversation_contract import ThreadMessage
from core.models import IncidentStatus
from incident_record import incident_conversation_over
from postgres import connect_from_env
from pydantic import BaseModel

from incident_record_test.framework.builders import EVERY_MESSAGE, SOME_NOW
from incident_record_test.framework.transactions import Seen


def the_account_was_written_inside_the_change(seen: list[Seen],
                                              status: IncidentStatus) -> Assertion[object]:
    """That the account of a change to `status` was written once, inside the
    change's own transaction: seen there as `status`, and from anywhere else as
    still acknowledged."""
    def assertion(_ended: object) -> bool:
        expected = [Seen(inside=status, outside=IncidentStatus.ACKNOWLEDGED)]

        if seen != expected:
            raise AssertionError(
                f"Expected the account to be written once, inside the change - seen "
                f"as [{status}] where it was written and still as "
                f"[{IncidentStatus.ACKNOWLEDGED}] anywhere else; it was written "
                f"{seen}."
            )

        return True

    return assertion


def the_walk_is_told_to_ask_again(*, expected: bool) -> Assertion[bool]:
    """Whether the wait tells the walk something happened it has to ask about -
    a person waited on, or the incident ended."""
    def assertion(told: object) -> bool:
        if told is not expected:
            raise AssertionError(
                f"Expected the walk {'' if expected else 'not '}told to ask again how "
                f"the incident stands, it was told [{told}]."
            )

        return True

    return assertion


def each_field_of(model: type[BaseModel]) -> Assertion[tuple[str, ...]]:
    """That the columns name each of `model`'s fields once, and nothing else.

    A field missing is one never written; a column the model has no field for
    is one no read can fill; and one named twice is written twice in the same
    statement, which the database refuses.
    """
    def assertion(columns: tuple[str, ...]) -> bool:
        fields = set(model.model_fields)
        missing = sorted(fields - set(columns))
        unknown = sorted(set(columns) - fields)
        repeated = sorted({column for column in columns if columns.count(column) > 1})

        if missing or unknown or repeated:
            raise AssertionError(
                f"Expected a column for each of [{model.__name__}]'s fields, once; "
                f"missing {missing}, with no field {unknown}, named more than once "
                f"{repeated}."
            )

        return True

    return assertion


def nothing_awaits_an_answer() -> Assertion[object]:
    return these_await_an_answer([])


def these_await_an_answer(expected: list[tuple[str, str]]) -> Assertion[object]:
    def assertion(_: object) -> bool:
        awaiting = [(written.incident_id, written.message.value) for written
                    in incident_conversation_over(connect_from_env).awaiting_an_answer(
                        SOME_NOW, EVERY_MESSAGE)]

        if awaiting != expected:
            raise AssertionError(
                f"Expected {expected} to await an answer, and {awaiting} did."
            )

        return True

    return assertion


def the_messages_are(expected: list[tuple[str, str]]) -> Assertion[list[ThreadMessage]]:
    def assertion(messages: list[ThreadMessage]) -> bool:
        found = [(written.incident_id, written.message.value) for written in messages]

        if found != expected:
            raise AssertionError(
                f"Expected the messages {expected}, and they were {found}."
            )

        return True

    return assertion
