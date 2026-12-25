"""What stops an investigation that the model would happily continue.

The loop hands the model tools and lets it decide what to read; this is the
half that decides when it has to stop. Three bounds, checked between turns,
because they fail differently and none of them implies the others - a model
reading three-hour windows is cheap in calls and ruinous in tokens, and one
looping on a narrow window is the reverse.

Nothing here asks the model anything. A bound the model could be persuaded to
respect is not a bound, so every one of these is arithmetic the loop does on
its own.
"""

from __future__ import annotations

from collections.abc import Callable

import pytest
from agent_runtime import Bound, Budget, ToolCall, Turn
from argus_testkit import Assertion, Scenario, all_of, calling, the_answer_was


@pytest.mark.unit
def test_an_investigation_that_has_done_nothing_has_reached_no_bound() -> None:
    # The state every investigation opens in. A budget that reported a bound
    # before the first turn would end every investigation before it started.
    Scenario() \
        .given(
            some_budget := _a_budget()
        ) \
        .when(
            lambda: some_budget
        ) \
        .then(
            _no_bound_was_reached()
        )


@pytest.mark.unit
def test_a_turn_inside_every_bound_reaches_none_of_them() -> None:
    # The ordinary case, and the one worth stating: recording a turn is not
    # itself what ends an investigation.
    some_generous_token_bound = 10_000
    some_generous_tool_call_bound = 10
    a_turn_well_inside_them = some_generous_token_bound // 100

    Scenario() \
        .given(
            some_budget := _a_budget(max_tool_calls=some_generous_tool_call_bound,
                                     max_tokens=some_generous_token_bound),
            calling(lambda: some_budget.record(
                _a_turn_asking_for(1, costing_each_way=a_turn_well_inside_them)))
        ) \
        .when(
            lambda: some_budget
        ) \
        .then(
            _no_bound_was_reached()
        )


@pytest.mark.unit
def test_tool_calls_are_counted_across_turns() -> None:
    # Across, not within. A model that asks for two channels a turn reaches a
    # three-call bound on its second turn, and a budget counting turns rather
    # than calls would let it read twice what it was allowed.
    some_tool_call_bound = 3
    some_slightly_below_bound_calls_a_turn = some_tool_call_bound - 1

    Scenario() \
        .given(
            some_budget := _a_budget(max_tool_calls=some_tool_call_bound),
            calling(lambda: some_budget.record(
                _a_turn_asking_for(some_slightly_below_bound_calls_a_turn))),
            calling(lambda: some_budget.record(
                _a_turn_asking_for(some_slightly_below_bound_calls_a_turn)))
        ) \
        .when(
            lambda: some_budget
        ) \
        .then(
            _the_bounds_reached_were(Bound.TOOL_CALLS)
        )


@pytest.mark.unit
def test_a_call_the_caller_does_not_count_is_charged_its_tokens_alone() -> None:
    # A caller may require calls of the model that read nothing. The other calls
    # of the same turn are counted as ever, and so is every token: a model that
    # calls nothing else has to be stopped by something.
    some_uncounted_tool = "some_tool_that_reads_nothing"
    some_tool_call_bound = 3
    counted_calls = some_tool_call_bound - 1
    costing_each_way = 50
    a_turn = _a_turn_asking_for(counted_calls, costing_each_way=costing_each_way)
    a_turn_calling_it_too = a_turn.model_copy(update={"tool_calls": [
        *a_turn.tool_calls,
        ToolCall(id="toolu_dont_care", name=some_uncounted_tool, arguments={})
    ]})

    Scenario() \
        .given(
            some_budget := _a_budget(max_tool_calls=some_tool_call_bound),
            calling(lambda: some_budget.record(a_turn_calling_it_too,
                                               not_counting=(some_uncounted_tool,)))
        ) \
        .when(
            lambda: some_budget
        ) \
        .then(
            all_of(
                _no_bound_was_reached(),
                _the_tokens_charged_were(costing_each_way * 2)
            )
        )


@pytest.mark.unit
def test_tokens_are_counted_across_turns() -> None:
    # The bound a wide window blows through while the call count still looks
    # healthy. Both directions count: what the model was sent is most of the
    # spend, because every turn resends the whole transcript.
    some_token_bound = 500
    # Both directions are counted, so a turn costs twice this. One turn stays
    # inside the bound and two pass it - which is what makes this a test of
    # accumulation rather than of a single expensive turn.
    some_turn_costing_less_than_the_bound = some_token_bound // 4 + 10
    a_turn_the_bound_allows = _a_turn_asking_for(
        1, costing_each_way=some_turn_costing_less_than_the_bound
    )

    Scenario() \
        .given(
            some_budget := _a_budget(max_tokens=some_token_bound),
            calling(lambda: some_budget.record(a_turn_the_bound_allows)),
            calling(lambda: some_budget.record(a_turn_the_bound_allows))
        ) \
        .when(
            lambda: some_budget
        ) \
        .then(
            _the_bounds_reached_were(Bound.TOKENS)
        )


@pytest.mark.unit
def test_a_prompt_that_arrived_from_cache_is_charged_once() -> None:
    # Caching changes where a prompt arrives from, not how much of it there
    # was. `input_tokens` is the whole prompt and the cache read is part of it,
    # so a budget adding the read on top charges the cached part twice - and
    # overstates a turn most where the caching worked best.
    some_token_bound = 1_000
    # Charged once, a turn costs twice this, inside the bound; charged twice
    # over its cached part, it would pass the bound.
    some_tokens_each_way = 400
    most_of_its_prompt = some_tokens_each_way - 10
    a_turn_whose_prompt_came_back_warm = _a_turn_asking_for(
        1, costing_each_way=some_tokens_each_way, read_from_cache=most_of_its_prompt
    )

    Scenario() \
        .given(
            some_budget := _a_budget(max_tokens=some_token_bound),
            calling(lambda: some_budget.record(a_turn_whose_prompt_came_back_warm))
        ) \
        .when(
            lambda: some_budget
        ) \
        .then(
            _no_bound_was_reached()
        )


@pytest.mark.unit
def test_a_prompt_written_to_cache_is_charged_once() -> None:
    # The other part, and the one a fix dropping only the read would miss. A
    # cache write is part of what the model read too, not a second prompt.
    some_token_bound = 1_000
    some_tokens_each_way = 400
    most_of_its_prompt = some_tokens_each_way - 10
    a_turn_that_laid_the_transcript_down = _a_turn_asking_for(
        1, costing_each_way=some_tokens_each_way, written_to_cache=most_of_its_prompt
    )

    Scenario() \
        .given(
            some_budget := _a_budget(max_tokens=some_token_bound),
            calling(lambda: some_budget.record(a_turn_that_laid_the_transcript_down))
        ) \
        .when(
            lambda: some_budget
        ) \
        .then(
            _no_bound_was_reached()
        )


@pytest.mark.unit
def test_what_a_budget_has_charged_can_be_read_without_binding_it() -> None:
    # What the model read and what it wrote, as one figure, from a budget
    # nowhere near its bounds. This is the number `get_tokens_spent` reports
    # afterwards, and the two are the same arithmetic on purpose - a bound
    # that stopped an investigation at one figure while a human was shown
    # another would be two answers to what the incident cost.
    some_cache_read_tokens = 4_100
    some_cache_write_tokens = 850
    some_uncached_tokens = 300
    some_tokens_each_way = some_uncached_tokens + some_cache_read_tokens + some_cache_write_tokens
    everything_the_turn_cost = some_tokens_each_way * 2

    Scenario() \
        .given(
            some_budget := _a_budget(),
            calling(lambda: some_budget.record(_a_turn_asking_for(
                1,
                costing_each_way=some_tokens_each_way,
                read_from_cache=some_cache_read_tokens,
                written_to_cache=some_cache_write_tokens
            )))
        ) \
        .when(
            lambda: some_budget
        ) \
        .then(
            _the_tokens_charged_were(everything_the_turn_cost)
        )


@pytest.mark.unit
def test_time_runs_out_even_when_nothing_has_been_spent() -> None:
    # The bound that has nothing to do with what the model did. An incident
    # has a human waiting on it, and an investigation that is cheap and slow
    # has still failed them.
    some_time_bound_seconds = 60.0
    a_clock = a_clock_that_reads(0.0)

    Scenario() \
        .given(
            some_budget := _a_budget(max_seconds=some_time_bound_seconds, now=a_clock),
            calling(lambda: a_clock.moves_to(some_time_bound_seconds))
        ) \
        .when(
            lambda: some_budget
        ) \
        .then(
            _the_bounds_reached_were(Bound.TIME)
        )


@pytest.mark.unit
def test_the_time_left_is_the_time_bound_less_the_time_taken() -> None:
    # What a call in flight may take: the rest of the bound, on the budget's
    # own clock, so no call outlasts the agent it was made for.
    some_time_bound_seconds = 60.0
    some_seconds_taken = 25.0
    a_clock = a_clock_that_reads(0.0)

    Scenario() \
        .given(
            some_budget := _a_budget(max_seconds=some_time_bound_seconds, now=a_clock),
            calling(lambda: a_clock.moves_to(some_seconds_taken))
        ) \
        .when(
            lambda: some_budget.seconds_left()
        ) \
        .then(
            the_answer_was(some_time_bound_seconds - some_seconds_taken)
        )


@pytest.mark.unit
def test_the_time_left_goes_below_nothing_once_the_bound_has_passed() -> None:
    # Said as it is rather than floored at nothing: a caller told "none left"
    # and one told "five seconds over" make the same decision, and the figure
    # is the honest one.
    some_time_bound_seconds = 60.0
    some_overrun_seconds = 5.0
    a_clock = a_clock_that_reads(0.0)

    Scenario() \
        .given(
            some_budget := _a_budget(max_seconds=some_time_bound_seconds, now=a_clock),
            calling(lambda: a_clock.moves_to(some_time_bound_seconds + some_overrun_seconds))
        ) \
        .when(
            lambda: some_budget.seconds_left()
        ) \
        .then(
            the_answer_was(-some_overrun_seconds)
        )


@pytest.mark.unit
def test_the_last_turn_is_known_before_the_bound_binds() -> None:
    # So the model can be told. A turn's warning is what lets it spend its
    # last one answering instead of reading - and the loop can only warn if it
    # can see the bound coming rather than only having hit it.
    some_tool_call_bound = 3

    Scenario() \
        .given(
            some_budget := _a_budget(max_tool_calls=some_tool_call_bound),
            calling(lambda: some_budget.record(_a_turn_asking_for(some_tool_call_bound - 1)))
        ) \
        .when(
            lambda: some_budget
        ) \
        .then(
            _it_is_the_last_turn_available()
        )


@pytest.mark.unit
def test_a_budget_with_room_to_spare_is_not_on_its_last_turn() -> None:
    # The other side of the same question, and the one that would break
    # quietly: a loop warning every turn teaches the model to ignore warnings.
    some_tool_call_bound = 10

    Scenario() \
        .given(
            some_budget := _a_budget(max_tool_calls=some_tool_call_bound),
            calling(lambda: some_budget.record(_a_turn_asking_for(1)))
        ) \
        .when(
            lambda: some_budget
        ) \
        .then(
            _it_is_not_the_last_turn_available()
        )


@pytest.mark.unit
def test_a_budget_the_next_turn_would_spend_past_is_on_its_last_turn() -> None:
    # The bound that actually binds Code-Fix, and the one nothing warned about.
    # It reads whole files, so tokens run out long before calls do - and a run
    # that reaches the token bound unwarned throws away everything it read,
    # which reaches a human as a verdict on code nobody finished looking at.
    #
    # Measured rather than guessed, which is what the docstring's objection to
    # warning on tokens was about: how much the *next* turn will cost is
    # unknowable, but how much the most expensive turn so far cost is a figure
    # this budget already has. A turn of that size not fitting in what is left
    # is the last honest moment to say so.
    some_token_bound = 1000

    Scenario() \
        .given(
            some_budget := _a_budget(max_tokens=some_token_bound),
            calling(lambda: some_budget.record(
                _a_turn_asking_for(1, costing_each_way=300)
            ))
        ) \
        .when(
            lambda: some_budget
        ) \
        .then(
            _it_is_the_last_turn_available()
        )


@pytest.mark.unit
def test_a_budget_with_tokens_to_spare_is_not_on_its_last_turn() -> None:
    # The other side of it, for the reason the call-bound pair has one: a
    # warning on every turn is a warning the model learns to read past. Two
    # turns of the size charged so far still fit in what is left here.
    some_token_bound = 1000

    Scenario() \
        .given(
            some_budget := _a_budget(max_tokens=some_token_bound),
            calling(lambda: some_budget.record(
                _a_turn_asking_for(1, costing_each_way=50)
            ))
        ) \
        .when(
            lambda: some_budget
        ) \
        .then(
            _it_is_not_the_last_turn_available()
        )


@pytest.mark.unit
def test_the_room_after_a_turn_is_the_bound_less_the_spend_the_resend_and_an_answer() -> None:
    # What the results may take so the next request and its answer stay inside
    # the bound: the next request resends everything the last turn was sent and
    # what it wrote, and its answer is reserved at the longest so far - which
    # is not the last turn's here, so a reserve read off the last turn fails.
    some_token_bound = 10_000
    a_first_turn = _a_turn_charged(sent=1_000, wrote=700)
    a_second_turn = _a_turn_charged(sent=2_000, wrote=300)
    spent = (a_first_turn.input_tokens + a_first_turn.output_tokens
             + a_second_turn.input_tokens + a_second_turn.output_tokens)
    resent = a_second_turn.input_tokens + a_second_turn.output_tokens
    the_longest_answer = a_first_turn.output_tokens

    Scenario() \
        .given(
            some_budget := _a_budget(max_tokens=some_token_bound),
            calling(lambda: some_budget.record(a_first_turn)),
            calling(lambda: some_budget.record(a_second_turn))
        ) \
        .when(
            lambda: some_budget.room_after(a_second_turn)
        ) \
        .then(
            the_answer_was(some_token_bound - spent - resent - the_longest_answer)
        )


@pytest.mark.unit
def test_an_attempt_that_failed_before_a_turn_is_charged_with_it() -> None:
    # It was billed, so a bound that did not count it would let a run spend
    # past what it was given.
    some_failed_attempt_tokens = 4_004
    a_turn = _a_turn_charged(sent=2_000, wrote=300)
    a_turn_sent_twice = a_turn.model_copy(
        update={"failed_attempt_tokens": some_failed_attempt_tokens})
    what_the_turn_cost = a_turn.input_tokens + a_turn.output_tokens

    Scenario() \
        .given(
            some_budget := _a_budget(),
            calling(lambda: some_budget.record(a_turn_sent_twice))
        ) \
        .when(
            lambda: some_budget
        ) \
        .then(
            _the_tokens_charged_were(what_the_turn_cost + some_failed_attempt_tokens)
        )


@pytest.mark.unit
def test_an_attempt_that_failed_before_a_turn_takes_its_cost_from_the_room_once() -> None:
    # It is no part of the conversation: the next request does not resend it,
    # and it is no guide to how long the next answer will be.
    some_token_bound = 20_000
    some_failed_attempt_tokens = 4_004
    a_turn = _a_turn_charged(sent=2_000, wrote=300)
    a_turn_sent_twice = a_turn.model_copy(
        update={"failed_attempt_tokens": some_failed_attempt_tokens})
    what_the_turn_cost = a_turn.input_tokens + a_turn.output_tokens
    what_the_next_request_resends = what_the_turn_cost
    the_longest_answer = a_turn.output_tokens

    Scenario() \
        .given(
            some_budget := _a_budget(max_tokens=some_token_bound),
            calling(lambda: some_budget.record(a_turn_sent_twice))
        ) \
        .when(
            lambda: some_budget.room_after(a_turn_sent_twice)
        ) \
        .then(
            the_answer_was(some_token_bound - what_the_turn_cost - some_failed_attempt_tokens
                           - what_the_next_request_resends - the_longest_answer)
        )


@pytest.mark.unit
def test_an_attempt_that_failed_does_not_make_the_next_turn_look_dearer() -> None:
    # One more turn of this turn's size fits in what is left, and one of both
    # attempts' together would not: counted as the dearest turn so far, they
    # would have the model told a turn too soon that it is on its last.
    a_turn = _a_turn_charged(sent=2_000, wrote=300)
    what_the_turn_cost = a_turn.input_tokens + a_turn.output_tokens
    what_the_failed_attempt_cost = what_the_turn_cost
    a_turn_sent_twice = a_turn.model_copy(
        update={"failed_attempt_tokens": what_the_failed_attempt_cost})
    a_bound_one_more_turn_fits = (
        what_the_turn_cost + what_the_failed_attempt_cost + what_the_turn_cost + 1)

    Scenario() \
        .given(
            some_budget := _a_budget(max_tokens=a_bound_one_more_turn_fits),
            calling(lambda: some_budget.record(a_turn_sent_twice))
        ) \
        .when(
            lambda: some_budget
        ) \
        .then(
            _it_is_not_the_last_turn_available()
        )


def _no_bound_was_reached() -> Assertion[Budget]:
    """An investigation the loop may carry on with - nothing has run out."""
    def assertion(budget: Budget) -> bool:
        reached = budget.bounds_reached()
        if reached:
            raise AssertionError(f"Expected no bound to be reached, got {reached}.")

        return True

    return assertion


def _the_bounds_reached_were(*bounds: Bound) -> Assertion[Budget]:
    """Every bound that ran out, not the first one noticed.

    All of them, because the escalation summary names them to a human and two
    bounds running together is a different account of the incident than one.
    Reporting a single winner would also make the answer depend on the order
    the checks happen to be written in, which is not a fact about the
    investigation.
    """
    def assertion(budget: Budget) -> bool:
        reached = budget.bounds_reached()
        if reached != list(bounds):
            raise AssertionError(
                f"Expected the bounds {list(bounds)} to be reached, got {reached}."
            )

        return True

    return assertion


def _the_tokens_charged_were(tokens: int) -> Assertion[Budget]:
    """The figure the budget has charged, rather than a verdict about it.

    Read as a number because a number is what it has to agree with:
    `get_tokens_spent` reports the same arithmetic from the other side of the
    system, and two totals that must match are only comparable if both can be
    said. A total learnable only by moving a bound until it binds is one
    nothing can be checked against, and one whose disagreement could only ever
    be reported as "it bound when it should not have".
    """
    def assertion(budget: Budget) -> bool:
        charged = budget.tokens_spent()
        if charged != tokens:
            raise AssertionError(
                f"Expected [{tokens}] tokens to have been charged, got [{charged}]."
            )

        return True

    return assertion


def _it_is_the_last_turn_available() -> Assertion[Budget]:
    def assertion(budget: Budget) -> bool:
        if not budget.is_on_its_last_call():
            raise AssertionError("Expected the budget to be on its last turn, and it was not.")

        return True

    return assertion


def _it_is_not_the_last_turn_available() -> Assertion[Budget]:
    def assertion(budget: Budget) -> bool:
        if budget.is_on_its_last_call():
            raise AssertionError("Expected the budget to have room to spare, and it did not.")

        return True

    return assertion


class a_clock_that_reads:
    """A clock a test moves by hand.

    A real one cannot be made to run out inside a unit test without the test
    sleeping for the bound it is checking. Injected as a plain callable, so
    the production default is `time.monotonic` and nothing is patched.
    """

    def __init__(self, seconds: float) -> None:
        self.seconds = seconds

    def __call__(self) -> float:
        return self.seconds

    def moves_to(self, seconds: float) -> None:
        self.seconds = seconds


def _a_budget(max_tool_calls: int = 100,
              max_tokens: int = 1_000_000,
              max_seconds: float = 3600.0,
              now: Callable[[], float] | None = None) -> Budget:
    """A budget whose unnamed bounds are far enough away to stay out of the way.

    Each test names the one bound it is about, so the others must not reach
    first - a default that happened to bind would make the test pass for the
    wrong reason.
    """
    return Budget(
        max_tool_calls=max_tool_calls,
        max_tokens=max_tokens,
        max_seconds=max_seconds,
        now=now if now is not None else a_clock_that_reads(0.0)
    )


def _a_turn_charged(sent: int, wrote: int) -> Turn:
    """A turn asking for one tool, sent `sent` tokens and writing `wrote` -
    for a test where the two directions have to differ."""
    return _a_turn_asking_for(1).model_copy(update={"input_tokens": sent,
                                                    "output_tokens": wrote})


def _a_turn_asking_for(calls: int,
                       costing_each_way: int = 1,
                       read_from_cache: int = 0,
                       written_to_cache: int = 0) -> Turn:
    """A turn requesting `calls` tools, charged `costing_each_way` in and out.

    Named for both directions because a turn is billed twice: what the model
    was sent, and what it wrote. A parameter called `costing` would say a turn
    costs half what it does.

    The cache counts default to nothing, which is the turn a run against a
    model that does not cache reports. Where they are named, they are parts of
    what was sent: `costing_each_way` is the whole prompt, cached or not, so a
    turn with a cache count is not a turn with extra tokens bolted on - it is
    one whose prompt arrived partly from somewhere else.
    """
    dont_care_what_it_said = "dont care what it said"

    return Turn(
        text=dont_care_what_it_said,
        tool_calls=[
            ToolCall(id=f"toolu_{position}", name="get_logs", arguments={})
            for position in range(calls)
        ],
        input_tokens=costing_each_way,
        output_tokens=costing_each_way,
        cache_read_tokens=read_from_cache,
        cache_write_tokens=written_to_cache
    )
