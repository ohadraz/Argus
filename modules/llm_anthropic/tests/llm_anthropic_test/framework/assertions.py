"""Claims more than one of this module's suites makes about what a call
raised."""

from __future__ import annotations

from unittest.mock import Mock

from agent_runtime import Turn
from argus_testkit import Assertion
from llm_anthropic import MAX_TOKENS_KEY


def raised_as_it_came(failure: Exception, cause: Exception) -> Assertion[Exception | None]:
    """`failure` itself was raised, with `cause` still under it - nothing
    translated it on the way out."""
    def assertion(raised: Exception | None) -> bool:
        if raised is not failure or raised.__cause__ is not cause:
            raise AssertionError(
                f"Expected [{failure!r}] raised with its cause [{cause!r}], got [{raised!r}] "
                f"from [{getattr(raised, '__cause__', None)!r}].")

        return True

    return assertion


def the_vendor_was_asked_for(api: Mock, room: int) -> Assertion[Turn]:
    """That the room the client was given is what reached the API, and the only
    way it can.

    Read off the call rather than the answer, and off the streamed call
    specifically. Both halves matter and neither implies the other: a cap above
    `LARGEST_UNSTREAMED_ANSWER` can only be asked for by streaming - the SDK
    refuses an unstreamed request that large before sending it, a failure at
    the first large fix rather than at the first test - and a streamed request
    carrying the old cap is an agent that still cannot emit a file. The answer
    looks the same in every one of those cases.
    """
    def assertion(_: Turn) -> bool:
        if not api.messages.stream.called:
            asked = api.messages.create.call_args
            raise AssertionError(
                f"Expected room for [{room}] tokens, which can only be asked for by "
                f"streaming, and the request was made in one piece asking [{asked}]."
            )

        given = api.messages.stream.call_args.kwargs.get(MAX_TOKENS_KEY)
        if given != room:
            raise AssertionError(
                f"Expected the agent's own room of [{room}] tokens to reach the API, "
                f"got [{given}]."
            )

        return True

    return assertion
