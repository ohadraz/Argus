"""What a write tool's read says where the call named no claim to compare with.

The claim is the whole of whose a mark is, so a read of whether a claim's change
was made, or still stands as Argus left it, has nothing to put to the platform
where the call names none. Nobody can say: no evidence anybody acted, so not a
change made since, and nothing it can vouch for about what landed.
"""

from __future__ import annotations

import pytest
from argus_testkit import Assertion, Scenario, all_of
from mcp_transport import ACTION_META_KEY
from mitigation_contract import ChangeRefusal, ChangeRefusalKind
from write_mcp_server.refusing import no_claim_to_compare_with

from write_mcp_server_test.framework.refusals import it_left_behind, its_kind_is

SOME_CHANGE = "the rollback of [io-shop]"


@pytest.mark.unit
def test_a_read_that_named_no_claim_vouches_for_nothing_and_is_not_a_change_made_since() -> None:
    # Not changed since: a question nobody could ask is no evidence anybody
    # acted, and a refusal said so would hand the incident to a person.
    Scenario() \
        .when(lambda: no_claim_to_compare_with(SOME_CHANGE)) \
        .then(all_of(
            its_kind_is(ChangeRefusalKind.UNACCOUNTED),
            it_left_behind(None)
        ))


@pytest.mark.unit
def test_a_read_that_named_no_claim_names_the_change_and_where_it_looked_for_one() -> None:
    # The key, as a marked write refused for the same names it: the caller's
    # fix is to send the claim under it.
    Scenario() \
        .when(lambda: no_claim_to_compare_with(SOME_CHANGE)) \
        .then(_it_says(SOME_CHANGE, ACTION_META_KEY))


def _it_says(*expected: str) -> Assertion[ChangeRefusal]:
    def assertion(refusal: ChangeRefusal) -> bool:
        missing = [each for each in expected if each not in refusal.words]

        if missing:
            raise AssertionError(
                f"Expected the refusal to say [{list(expected)}], and it said "
                f"[{refusal.words}]."
            )

        return True

    return assertion
