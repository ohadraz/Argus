"""Claims more than one of this module's suites makes about what a call
raised."""

from __future__ import annotations

from argus_testkit import Assertion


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
