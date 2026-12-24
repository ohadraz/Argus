"""What is said of incident memory, as its lines read.

Asked through `build_narration`: what a context answers is not yet a line. The
minute, the address, the aside and what a read rules out are laid beside it
elsewhere, and are the subjects of `test_laying_out` and `test_ruling_out`.
"""

from __future__ import annotations

import pytest
from argus_testkit import Scenario, all_of
from core import new_id
from incident_events import (
    CandidatesReordered,
    IncidentRemembered,
    RememberingFailed,
    SimilarIncidentsRecalled,
)
from mitigation_contract import (
    DISCARD_CACHE_ENTRIES,
    PIN_AUTOSCALER,
    PIN_TO_ACCELERATOR,
    RESTART_SERVICE,
    REVERT_FEATURE_FLAG,
    ROLL_BACK_DEPLOYMENT,
    SCALE_OUT,
    ActionIdentity,
    Verdict,
)
from narration.narrating import build_narration

from narration_test.framework.assertions import (
    no_line_mentions,
    the_lines_are_credited_to,
    the_only_line_does_not_say,
    the_only_line_marks,
    the_only_line_mentions,
)
from narration_test.framework.builders import recalled
from narration_test.framework.values import ARGUS, SOME_FLAG, SOME_SERVICE


@pytest.mark.unit
def test_an_order_memory_changed_says_what_moved_and_what_moved_it() -> None:
    # A walk that tried its second-best candidate first, with nothing saying
    # why, is a walk a human reading the incident back cannot account for. The
    # action is the marked phrase because taking it again is what the walk is
    # being spared; the past incident is in the sentence, because it is the
    # reason rather than the subject.
    the_flag_that_was_moved_down = "new-checkout-flow"
    the_incident_that_moved_it = new_id()

    a_reordering = CandidatesReordered(
        incident_id=new_id(),
        action_type=REVERT_FEATURE_FLAG,
        subject=the_flag_that_was_moved_down,
        on_the_strength_of=the_incident_that_moved_it
    )

    Scenario() \
        .given(a_reordering) \
        .when(lambda: build_narration([a_reordering])) \
        .then(all_of(
            the_only_line_marks(f"reverting {the_flag_that_was_moved_down}"),
            the_only_line_mentions(the_incident_that_moved_it),
            # As the narration says a verdict - "Judged the action REFUTED" -
            # and not as a service that "did not recover", which is one of
            # three findings a refutation can rest on.
            the_only_line_mentions("refuted there"),
            the_only_line_does_not_say("did not recover"),
            the_lines_are_credited_to([ARGUS])))


@pytest.mark.unit
def test_what_memory_recalled_says_how_many_and_which_was_nearest() -> None:
    # The line that says memory was consulted at all. A reordering is written only
    # where something moved, and whether anything can move depends on how many
    # candidates the round offered - so on a walk where memory was read and did
    # find something, this is the only account of it. The count is the marked
    # phrase because it is what a reader scanning a timeline can act on; the
    # nearest incident is in the sentence, because it is the record the line after
    # this one may move a candidate on the strength of.
    the_nearest_incident = new_id()
    the_one_behind_it = new_id()
    the_incidents_recalled = [recalled(the_nearest_incident), recalled(the_one_behind_it)]

    a_recall = SimilarIncidentsRecalled(
        incident_id=new_id(),
        recalled=the_incidents_recalled
    )

    Scenario() \
        .given(a_recall) \
        .when(lambda: build_narration([a_recall])) \
        .then(all_of(
            the_only_line_marks(f"{len(the_incidents_recalled)} earlier incidents"),
            the_only_line_mentions(the_nearest_incident),
            the_lines_are_credited_to([ARGUS])))


@pytest.mark.unit
def test_a_single_recalled_incident_is_not_said_in_the_plural() -> None:
    # One match is the ordinary case - a service has usually had one incident
    # resembling this one rather than several - so the singular is the wording
    # most readers will see, and "1 earlier incidents" is the kind of line that
    # makes a reader distrust the rest of the timeline.
    the_only_incident_like_it = new_id()
    the_incidents_recalled = [recalled(the_only_incident_like_it)]

    a_recall = SimilarIncidentsRecalled(
        incident_id=new_id(),
        recalled=the_incidents_recalled
    )

    Scenario() \
        .given(a_recall) \
        .when(lambda: build_narration([a_recall])) \
        .then(all_of(
            the_only_line_marks(f"{len(the_incidents_recalled)} earlier incident"),
            no_line_mentions("earlier incidents")))


@pytest.mark.unit
def test_what_memory_recalled_says_what_the_nearest_incident_tried_and_what_came_of_it() -> None:
    # An id alone sends a reader off to look the incident up, and what they
    # would find there is an action and whether it helped - here a revert this
    # incident may be about to try again, refuted there. Said in the words the
    # line that filed it used, so the two read as one fact.
    the_nearest_incident = new_id()

    a_recall = SimilarIncidentsRecalled(
        incident_id=new_id(),
        recalled=[recalled(the_nearest_incident,
                            (REVERT_FEATURE_FLAG, SOME_FLAG, Verdict.REFUTED))]
    )

    Scenario() \
        .given(a_recall) \
        .when(lambda: build_narration([a_recall])) \
        .then(the_only_line_mentions(
            f"incident {the_nearest_incident}, which tried reverting {SOME_FLAG} "
            "(refuted)"))


@pytest.mark.unit
def test_what_memory_recalled_says_each_action_the_nearest_incident_tried() -> None:
    # Every action, in the order the record holds them, each with what it came
    # to: one refuted and one confirmed are different evidence, and a reader
    # needs both.
    a_recall = SimilarIncidentsRecalled(
        incident_id=new_id(),
        recalled=[recalled(new_id(),
                            (REVERT_FEATURE_FLAG, SOME_FLAG, Verdict.REFUTED),
                            (RESTART_SERVICE, SOME_SERVICE, Verdict.CONFIRMED))]
    )

    Scenario() \
        .given(a_recall) \
        .when(lambda: build_narration([a_recall])) \
        .then(the_only_line_mentions(
            f"which tried reverting {SOME_FLAG} (refuted), "
            f"restarting {SOME_SERVICE} (confirmed)"))


@pytest.mark.unit
def test_what_memory_recalled_says_what_only_the_nearest_incident_tried() -> None:
    # The line names the nearest incident alone, so it says what that one
    # tried; another incident's actions beside it would read as the nearest's.
    a_recall = SimilarIncidentsRecalled(
        incident_id=new_id(),
        recalled=[recalled(new_id(),
                            (REVERT_FEATURE_FLAG, SOME_FLAG, Verdict.REFUTED)),
                  recalled(new_id(),
                            (RESTART_SERVICE, SOME_SERVICE, Verdict.CONFIRMED))]
    )

    Scenario() \
        .given(a_recall) \
        .when(lambda: build_narration([a_recall])) \
        .then(no_line_mentions(f"restarting {SOME_SERVICE}"))


@pytest.mark.unit
def test_an_incident_recalled_with_nothing_tried_is_named_alone() -> None:
    # A record is filed only for an incident that tried something, but the
    # line is read back from rows, and one saying "which tried" of nothing
    # would be a sentence with no end.
    the_nearest_incident = new_id()

    a_recall = SimilarIncidentsRecalled(
        incident_id=new_id(),
        recalled=[recalled(the_nearest_incident)]
    )

    Scenario() \
        .given(a_recall) \
        .when(lambda: build_narration([a_recall])) \
        .then(all_of(
            the_only_line_mentions(f"the closest match being incident {the_nearest_incident}"),
            no_line_mentions("which tried")))


@pytest.mark.unit
def test_an_order_memory_changed_names_a_restart_as_a_restart() -> None:
    # Why the event carries a kind at all. Said as its subject alone the line
    # read "moved io-shop down the list" whether io-shop was a service
    # somebody restarted or a flag somebody reverted - and those are not the
    # same evidence about the candidate being moved. Said as a gerund, because
    # the action is the one thing on this line that did not happen here.
    the_service_that_was_moved_down = SOME_SERVICE

    a_reordering = CandidatesReordered(
        incident_id=new_id(),
        action_type=RESTART_SERVICE,
        subject=the_service_that_was_moved_down,
        on_the_strength_of=new_id()
    )

    Scenario() \
        .given(a_reordering) \
        .when(lambda: build_narration([a_reordering])) \
        .then(the_only_line_marks(f"restarting {the_service_that_was_moved_down}"))


@pytest.mark.unit
def test_what_was_filed_about_this_incident_names_what_was_tried() -> None:
    # The last thing said about an incident, and the only line about a store
    # nobody reads until the next incident. The actions are the marked words
    # because they are the whole content: what a later walk gets from this
    # record is what was done here and how each one turned out.
    a_flag_that_did_not_help = "new-checkout-flow"
    a_service_that_was_restarted = SOME_SERVICE

    a_filing = IncidentRemembered(
        incident_id=new_id(),
        tried=[
            ActionIdentity(action_type=REVERT_FEATURE_FLAG,
                           subject=a_flag_that_did_not_help),
            ActionIdentity(action_type=RESTART_SERVICE,
                           subject=a_service_that_was_restarted)
        ]
    )

    Scenario() \
        .given(a_filing) \
        .when(lambda: build_narration([a_filing])) \
        .then(all_of(
            the_only_line_marks(
                f"reverting {a_flag_that_did_not_help}, "
                f"restarting {a_service_that_was_restarted}"
            ),
            the_lines_are_credited_to([ARGUS])))


@pytest.mark.unit
def test_a_memory_that_could_not_be_written_says_so_and_why() -> None:
    # A store that is down costs the next incident an advantage and costs this
    # one nothing - which is exactly why it has to be said out loud. Silence
    # here is indistinguishable from an incident that had nothing to file, and
    # the two call for different things from whoever reads it.
    why_it_could_not_be_written = "connection refused"

    a_failed_filing = RememberingFailed(
        incident_id=new_id(),
        refusal=why_it_could_not_be_written
    )

    Scenario() \
        .given(a_failed_filing) \
        .when(lambda: build_narration([a_failed_filing])) \
        .then(all_of(the_only_line_marks(why_it_could_not_be_written),
                     the_lines_are_credited_to([ARGUS])))


@pytest.mark.unit
def test_an_order_memory_changed_names_a_rollback_as_a_rollback() -> None:
    # The gerund form, for the two lines that talk about an action without it
    # having happened here: what memory demoted, and what was filed.
    the_application_that_was_moved_down = SOME_SERVICE

    a_reordering = CandidatesReordered(
        incident_id=new_id(),
        action_type=ROLL_BACK_DEPLOYMENT,
        subject=the_application_that_was_moved_down,
        on_the_strength_of=new_id()
    )

    Scenario() \
        .given(a_reordering) \
        .when(lambda: build_narration([a_reordering])) \
        .then(the_only_line_marks(
            f"rolling {the_application_that_was_moved_down} back"
        ))


@pytest.mark.unit
def test_an_order_memory_changed_names_a_scale_out_as_a_scale_out() -> None:
    # The gerund form, for the two lines that talk about an action without it
    # having happened here: what memory demoted, and what was filed. A
    # deployment already scaled out on an earlier incident is the one case where
    # this line matters most - the reader is being told why Argus is not
    # reaching for capacity again.
    the_application_that_was_moved_down = SOME_SERVICE

    a_reordering = CandidatesReordered(
        incident_id=new_id(),
        action_type=SCALE_OUT,
        subject=the_application_that_was_moved_down,
        on_the_strength_of=new_id()
    )

    Scenario() \
        .given(a_reordering) \
        .when(lambda: build_narration([a_reordering])) \
        .then(the_only_line_marks(
            f"scaling {the_application_that_was_moved_down} out"
        ))


@pytest.mark.unit
def test_an_order_memory_changed_names_a_pin_as_a_floor_raised() -> None:
    # The gerund form, for the two lines that talk about an action without it
    # having happened here. It matters most of all for this kind: a reader told
    # that Argus is not reaching for a pin again has to be able to tell that from
    # Argus not reaching for capacity again, and the two are one word apart.
    the_application_that_was_moved_down = SOME_SERVICE

    a_reordering = CandidatesReordered(
        incident_id=new_id(),
        action_type=PIN_AUTOSCALER,
        subject=the_application_that_was_moved_down,
        on_the_strength_of=new_id()
    )

    Scenario() \
        .given(a_reordering) \
        .when(lambda: build_narration([a_reordering])) \
        .then(the_only_line_marks(
            f"holding {the_application_that_was_moved_down}'s autoscaler still"
        ))


@pytest.mark.unit
def test_an_order_memory_changed_names_a_discard_as_copies_thrown_away() -> None:
    # The gerund form. This kind needs it for a reason the pin's does not: a
    # reader told Argus is not reaching for a discard again has to be able to
    # tell that from Argus not reaching for a restart again, and both are
    # answers to a service whose symptom is nothing moving at all.
    the_service_that_was_moved_down = SOME_SERVICE

    a_reordering = CandidatesReordered(
        incident_id=new_id(),
        action_type=DISCARD_CACHE_ENTRIES,
        subject=the_service_that_was_moved_down,
        on_the_strength_of=new_id()
    )

    Scenario() \
        .given(a_reordering) \
        .when(lambda: build_narration([a_reordering])) \
        .then(the_only_line_marks(
            f"discarding {the_service_that_was_moved_down}'s stale cached figures"
        ))


@pytest.mark.unit
def test_an_order_memory_changed_names_a_pin_to_an_accelerator_as_pods_held_to_a_card() -> None:
    # The gerund form, and without the card: the identity memory reorders by is
    # the kind and the application, so which card an earlier incident held the
    # pods to is not something this line has to say.
    the_application_that_was_moved_down = SOME_SERVICE

    a_reordering = CandidatesReordered(
        incident_id=new_id(),
        action_type=PIN_TO_ACCELERATOR,
        subject=the_application_that_was_moved_down,
        on_the_strength_of=new_id()
    )

    Scenario() \
        .given(a_reordering) \
        .when(lambda: build_narration([a_reordering])) \
        .then(the_only_line_marks(
            f"holding {the_application_that_was_moved_down}'s pods to one accelerator card"
        ))
