---
name: test-naming-style
description: Use when writing, proposing, or reviewing test code anywhere in this workspace, to name test variables so a reader can tell at a glance which values matter and which are arbitrary.
---

Every literal in a test asks the reader a question: does this value matter, or
is it filler? Answering it means tracing the value through the test to see
whether anything depends on it. That work, repeated per variable, is the
cognitive load these prefixes exist to remove - the name answers the question
before the reader starts tracing.

**`some_` - arbitrary value.** The variable holds a concrete value, but only
its *flow* matters: that it reaches the output, the assertion, the mock. Any
other value of the same type would do.

    some_service = "kuki-service"
    some_alert_name = "HighErrorRate"
    some_branch = "main"

**`dont_care_` - required but irrelevant.** The value exists only to satisfy a
signature or a constructor. Nothing asserts on it, and nothing downstream reads
it.

    dont_care_timeout = 30
    dont_care_user_id = "123"

The distinction from `some_`: a `some_` value is expected to show up somewhere
later in the test; a `dont_care_` value never is.

**Ask what the test reads, not what the value looks like.** A value can look
load-bearing and still be `dont_care_`. In a test that a message carrying only
speech asks for no tool, the speech is `dont_care_what_it_said` - the property
under test comes from the *builder* (a message that only spoke has no tool-call
block, whatever string it holds), so no string could change the outcome.
Naming it `some_no_tool_request` would claim the content is doing work it is
not, which is exactly the confusion these prefixes exist to remove.

The test to apply: could any other value of this type fail the assertion? If
not, it is `dont_care_`, however meaningful it reads. And if the answer is yes
- text shaped like a tool call that must still not become one - that is a
different test, with a `some_` value, and it deserves its own name.

**`a_`/`an_` - builders.** A function that constructs a test object or value is
named as an indefinite article phrase, so call sites read as prose.

    an_incident_state(some_alert, IncidentStatus.INVESTIGATING)
    a_metric_at(some_loud_minute, error_rate=some_anomalous_error_rate)

A value a test's body binds from a builder carries the article too, however
it is bound:

    a_postmortem = a_postmortem_document(...)
    .given(a_payload := a_grafana_payload(...))
    with a_running_double() as a_double:
    an_alert_saying_it = an_alert().model_copy(update=...)
    a_thread, a_message = _a_thread(...), _a_message(...)
    a_get, a_post = a_github_holding(...)

On a built value the article takes the place of `some_` - both say any one
will do. It cannot say that nothing reads the value, so a built value that
nothing reads stays `dont_care_`:

    dont_care_connection = a_connection(...)

**No prefix - the value is the point.** This is what the convention buys. An
unprefixed name signals "this value was chosen deliberately, read it": a
threshold, a boundary, an edge case, the specific input the behavior turns on.
Without the prefixes carrying the arbitrary cases, this signal doesn't exist
and every value looks equally significant.

    expected_statuses = ["investigating", "mitigating"]
    empty_log = []

**No magic values - derive them.** A literal whose meaning comes from its
relationship to another value must be computed from that value, never written
out. The arithmetic is the explanation.

    # bad - why 39? why 41?
    too_narrow_max_window = 39
    some_line_inside_the_window = "2026-08-20T11:41:00Z"

    # good - the expression says which side of which boundary it sits on
    too_narrow_max_window = some_lookback_minutes + some_lookahead_minutes - 1
    some_line_inside_the_window = a_log_line_at(some_alert_time - timedelta(minutes=1))

This holds for every kind of literal, not just numbers - timestamps, ids,
status strings, paths. A value that must match something else (a config
default, a fixture entry, another variable in the test) is derived from it or
imported from it, so the two cannot drift apart silently. A boundary test in
particular is worthless if a reader can't tell from the code which boundary it
is testing.

**The prefixes are for test bodies only.** They exist to tell a reader of a
test which values that test cares about - a question that only arises inside a
test. Local variables inside a helper, builder or fixture take ordinary names,
because there is no test being read there to be arbitrary *with respect to*.

    def an_alert_time() -> datetime:
        minutes_ago = random.randint(...)   # not `some_minutes_ago`
        ...

Parameters of builders are likewise named plainly (`minute`, `error_rate`,
`lookback_minutes`); the `some_`/`dont_care_` judgement is made by the caller,
at the call site, where it is visible.

Applies to proposed test code as much as to written code - the user reads a
proposal before pasting it, and the prefixes are what make it skimmable.
