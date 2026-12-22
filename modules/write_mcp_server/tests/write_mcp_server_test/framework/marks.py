"""Which changes are marked, and a claim to tell a call's own from.

Shared by the two suites that say which changes are marked - the fencing's, and
the assembled server's, which also asks the platform under the claim a call
names and needs another to tell it from.
"""

from __future__ import annotations

from argus_testkit import Assertion

# A claim other than the one a case's call names, whose mark an object may carry
# from an earlier change of Argus's.
ANOTHER_CLAIM = "6f1c1d2e-0000-4000-8000-0000000000b2"


def marked_are(expected: set[str]) -> Assertion[frozenset[str]]:
    """The changes registered as marked are `expected`, and no others."""
    def assertion(marked: frozenset[str]) -> bool:
        if set(marked) != expected:
            raise AssertionError(
                f"Expected [{sorted(expected)}] marked, got [{sorted(marked)}]."
            )

        return True

    return assertion
