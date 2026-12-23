"""What a deployment supplies a walk with, and when it is allowed to reach out.

`against` is the only thing in the worker that knows a database can be
had, so it is the only place a graph could quietly acquire one. Two properties
of it keep the walk testable without infrastructure, and neither is visible from
inside a node: assembling touches nothing, and every collaborator bound here is
bound *whole*. That nothing on the records has a default a forgetful test could
fall through to is the records' own, and is held where they are declared
(`test_collaborators`).

The second is the one no type checker does for us. A collaborator is bound with
`functools.partial`, and a partial that leaves a required keyword unsupplied is
a perfectly well-typed object that raises `TypeError` the first time a node
calls it - which is in the middle of an incident, after the model has been paid
for. So what is asserted below is not that the field is present but that what is
in it can be called with what its caller actually passes.
"""

from __future__ import annotations

import dataclasses
import inspect
import logging
from collections.abc import Callable, Generator
from contextlib import AbstractContextManager, contextmanager
from dataclasses import replace
from typing import Any, cast
from unittest.mock import create_autospec

import psycopg
import pytest
from agent_runtime import ModelPolicy, ModelProvider, Reasoning
from apps.worker.assembling import (
    Configuration,
    Models,
    Vendors,
    against,
    bounds_within_their_windows,
    the_models_for,
    the_store_for,
)
from argus_testkit import (
    Assertion,
    Scenario,
    all_of,
    an_error_was_raised,
    as_handed,
    attempting,
    calling,
    one_record_was_logged,
    the_answer_was,
    the_error_mentioned,
)
from codefix_agent import explanation_judge_policy
from core import DeclaredSettings, Holding
from incident_memory.records import RememberedIncident
from incident_memory.settings import IncidentMemorySettings
from llm_anthropic import AnthropicProvider, context_window_of
from mitigation import Attempts
from orchestrator.walk.collaborators import Collaborators
from postgres import Connections
from postmortem_writing import judge_policy, postmortem_policy
from read_mcp_client import ReadTier
from write_mcp_client import WriteTier

# What the mitigation node passes when it performs an action: the policy's
# admission of it, the plan its claim carries, the moment the action is dated
# from, and three arguments that carry their own defaults. Everything else
# `take_action` declares has to have been bound at assembly, so anything still
# required beyond this is a collaborator the walk was never given.
WHAT_THE_MITIGATION_NODE_SUPPLIES = frozenset({"admitted", "plan", "acted_from"})

# What puts one change back: the descriptor recording it, and nothing else. Which
# changes to undo and in what order belong to whoever holds the records.
WHAT_AN_UNDO_IS_GIVEN = frozenset({"undo_descriptor"})

# What reads where the rule that paged stands: the rule, and nothing else. The
# read tier it is asked of is the binding's.
WHAT_A_RULE_READ_IS_GIVEN = frozenset({"rule"})

# What the investigation node asks the deploy history: which service, and where
# the window ends. The settings and the read tier are the binding's.
WHAT_THE_INVESTIGATION_NODE_ASKS = frozenset({"service", "onset"})

# One window of one service, which nothing here reads.
SOME_SERVICE = "io-shop"
SOME_WINDOW_START = "2026-08-29T20:00:00Z"
SOME_WINDOW_END = "2026-08-29T22:15:00Z"

# What the investigation node hands the Investigator positionally: the alert and
# the incident. Every channel it reads is the binding's.
WHAT_AN_INVESTIGATION_IS_GIVEN = frozenset({"alert", "incident_id"})

# Where the agents' model is reached, and where the grounding judge's is - two
# addresses, so that a binding handing one the other's provider cannot pass as
# the right one. With both left empty the grounding judge's settings equal the
# agents'.
WHERE_THE_AGENTS_ARE_ANSWERED = "http://agents.invalid"
WHERE_THE_GROUNDING_JUDGE_IS_ANSWERED = "http://grounding-judge.invalid"

# A model and an effort the judges alone are set to, every other effort at
# another - so a binding handing a judge another agent's model or effort cannot
# pass as the right one. By default the judges share Code-Fix's and the
# postmortem's model, and the answering model's effort.
THE_JUDGES_MODEL = "a-model-the-judges-alone-run-on"
THE_JUDGES_EFFORT = Reasoning.HIGHEST
EVERY_OTHER_EFFORT = Reasoning.LOW


@pytest.mark.unit
def test_assembling_the_collaborators_opens_no_connection() -> None:
    # Everything derived from the connections is a closure over them rather than
    # an open connection - a walk is what opens one, when a node actually runs.
    # A source that refuses to open is both the fixture and the assertion here.
    # No vector store, for the same reason: what a process opened is handed in,
    # so assembling with none is assembling with nothing to reach.
    Scenario() \
        .given(no_connections := _connections_that_must_not_be_opened()) \
        .when(lambda: against(no_connections,
                              _a_read_tier_that_must_not_be_reached(),
                              _a_write_tier_that_must_not_be_reached(),
                              None,
                              Holding(),
                              settings=Configuration.read(as_handed),
                              vendors=Vendors.read(as_handed),
                              models=_models_that_must_not_be_asked())) \
        .then(_every_collaborator_was_supplied())


@pytest.mark.unit
def test_taking_an_action_is_bound_with_every_tool_it_needs() -> None:
    # The failure this exists for is quiet in every way that matters. A new kind
    # of action arrives, the agent grows a keyword-only collaborator for it, the
    # tier and the client and the agent all get their tests - and nobody adds it
    # here. Every gate stays green, because a `functools.partial` missing a
    # required keyword is well-typed until it is called; the walk then dies at
    # the mitigation node, mid-incident.
    Scenario() \
        .given(no_connections := _connections_that_must_not_be_opened()) \
        .when(lambda: against(no_connections,
                              _a_read_tier_that_must_not_be_reached(),
                              _a_write_tier_that_must_not_be_reached(),
                              None,
                              Holding(),
                              settings=Configuration.read(as_handed),
                              vendors=Vendors.read(as_handed),
                              models=_models_that_must_not_be_asked())) \
        .then(all_of(
            _taking_an_action_needs_only(WHAT_THE_MITIGATION_NODE_SUPPLIES),
            _putting_a_change_back_needs_only(WHAT_AN_UNDO_IS_GIVEN),
            _reading_the_rule_needs_only(WHAT_A_RULE_READ_IS_GIVEN)
        ))


@pytest.mark.unit
def test_the_deploy_history_is_bound_with_everything_but_the_question() -> None:
    # Bound whole for the reason taking an action is. The investigation node asks
    # it about a service and an onset and nothing else, and a partial short of
    # anything more is well-typed until the first round reads it - which is in
    # the middle of an incident, after the model has been paid for.
    Scenario() \
        .given(no_connections := _connections_that_must_not_be_opened()) \
        .when(lambda: against(no_connections,
                              _a_read_tier_that_must_not_be_reached(),
                              _a_write_tier_that_must_not_be_reached(),
                              None,
                              Holding(),
                              settings=Configuration.read(as_handed),
                              vendors=Vendors.read(as_handed),
                              models=_models_that_must_not_be_asked())) \
        .then(
            _reading_the_deploy_history_needs_only(WHAT_THE_INVESTIGATION_NODE_ASKS)
        )


@pytest.mark.unit
def test_the_investigation_is_bound_with_every_channel_it_reads() -> None:
    # Bound whole for the reason taking an action is. A channel the Investigator
    # gains and nobody binds here leaves a partial one argument short, well-typed
    # until the first round calls it - after the alert has paged and before
    # anything at all was read.
    Scenario() \
        .given(no_connections := _connections_that_must_not_be_opened()) \
        .when(lambda: against(no_connections,
                              _a_read_tier_that_must_not_be_reached(),
                              _a_write_tier_that_must_not_be_reached(),
                              None,
                              Holding(),
                              settings=Configuration.read(as_handed),
                              vendors=Vendors.read(as_handed),
                              models=_models_that_must_not_be_asked())) \
        .then(
            _investigating_needs_only(WHAT_AN_INVESTIGATION_IS_GIVEN)
        )


@pytest.mark.unit
def test_the_investigators_change_channel_asks_each_tier_for_the_history_it_keeps() -> None:
    # The read tier's deploy history alone has the change channel's shape, so a
    # binding that handed it over by itself would type-check - and the model
    # would never be shown a flag flip, which reads exactly like an incident in
    # which no flag moved. The flags are the write tier's: the provider serves
    # its audit log to admin credentials alone.
    Scenario() \
        .given(
            read := _a_read_tier_answering_nothing_changed(),
            write := _a_write_tier_answering_nothing_changed()
        ) \
        .when(
            lambda: _the_changes_read_through(
                against(_connections_that_must_not_be_opened(), read, write,
                        None, Holding(), settings=Configuration.read(as_handed),
                        vendors=Vendors.read(as_handed), models=_models_that_must_not_be_asked())
            )
        ) \
        .then(all_of(
            _the_tier_was_asked_only(read, "get_change_events"),
            _the_tier_was_asked_only(write, "get_recent_flag_changes")
        ))


@pytest.mark.unit
def test_the_postmortem_is_written_by_a_model_given_its_brief() -> None:
    # The brief rides in the policy the postmortem's client is built with, and
    # nowhere else - so a binding that built the client from a policy of its own
    # would write every postmortem from the incident alone. The write-up would
    # still arrive in the right shape and read well, which is why nothing
    # downstream of here would notice.
    settings = Configuration.read(as_handed)
    vendors = Vendors.read(as_handed)

    Scenario() \
        .given(no_connections := _connections_that_must_not_be_opened()) \
        .when(lambda: against(no_connections,
                              _a_read_tier_that_must_not_be_reached(),
                              _a_write_tier_that_must_not_be_reached(),
                              None,
                              Holding(),
                              settings=settings,
                              vendors=vendors,
                              models=_models_that_must_not_be_asked())) \
        .then(
            _the_postmortem_is_asked_under(
                postmortem_policy(vendors.model_settings.postmortem_model,
                                  settings.postmortem.postmortem_effort))
        )


@pytest.mark.unit
@pytest.mark.parametrize("writer", ["write_postmortem", "write_synopsis"])
def test_both_writers_are_read_by_the_grounding_judge_under_the_judges_model_and_its_own_provider(
    writer: str
) -> None:
    # Its own provider, so a replay serves the grounding judge from a stand-in
    # of its own; the judges' model and effort, since a reading against a
    # record is not the writing it judges.
    settings = _settings_with_the_judges_effort_alone()
    vendors = _vendors_with_the_judges_model_alone()

    Scenario() \
        .given(
            no_connections := _connections_that_must_not_be_opened(),
            models := _models_that_must_not_be_asked()
        ) \
        .when(lambda: against(no_connections,
                              _a_read_tier_that_must_not_be_reached(),
                              _a_write_tier_that_must_not_be_reached(),
                              None,
                              Holding(),
                              settings=settings,
                              vendors=vendors,
                              models=models)) \
        .then(
            _read_by_the_grounding_judge_under(
                "closing", writer,
                judge_policy(vendors.model_settings.judge_model,
                             settings.postmortem.judge_effort),
                models.grounding_judge)
        )


@pytest.mark.unit
def test_code_fix_s_explanation_is_judged_through_the_agents_provider_under_its_own_brief() -> None:
    # Through the agents' provider rather than the grounding judge's: its
    # answers are recorded in the walk's own series, in the order they were
    # given, so a recording cut at any answer cuts the judge's with it. Under
    # its own brief, at the judges' model and effort. A binding that left
    # Code-Fix its default judges nothing, and every fix goes out unjudged
    # with every test downstream of here still green.
    settings = _settings_with_the_judges_effort_alone()
    vendors = _vendors_with_the_judges_model_alone()

    Scenario() \
        .given(
            no_connections := _connections_that_must_not_be_opened(),
            models := _models_that_must_not_be_asked()
        ) \
        .when(lambda: against(no_connections,
                              _a_read_tier_that_must_not_be_reached(),
                              _a_write_tier_that_must_not_be_reached(),
                              None,
                              Holding(),
                              settings=settings,
                              vendors=vendors,
                              models=models)) \
        .then(
            _the_explanation_judged_under(
                explanation_judge_policy(vendors.model_settings.judge_model,
                                         settings.postmortem.judge_effort),
                models.agents)
        )


@pytest.mark.unit
@pytest.mark.parametrize(("record", "agent"), [
    pytest.param("investigation", "investigate", id="investigate"),
    pytest.param("fix", "propose_fix", id="propose_fix"),
    pytest.param("closing", "write_postmortem", id="write_postmortem"),
    pytest.param("closing", "write_synopsis", id="write_synopsis")
])
def test_every_agent_is_answered_by_the_provider_the_process_chose(record: str,
                                                                   agent: str) -> None:
    # Which provider answers is chosen once, where the process starts, and no
    # agent has a default of its own to fall back on - so an agent bound
    # without it would not start, and one bound with the grounding judge's
    # would be answered from an address nobody configured for it.
    Scenario() \
        .given(
            no_connections := _connections_that_must_not_be_opened(),
            models := _models_that_must_not_be_asked()
        ) \
        .when(lambda: against(no_connections,
                              _a_read_tier_that_must_not_be_reached(),
                              _a_write_tier_that_must_not_be_reached(),
                              None,
                              Holding(),
                              settings=Configuration.read(as_handed),
                              vendors=Vendors.read(as_handed),
                              models=models)) \
        .then(
            _answered_by(record, agent, models.agents)
        )


@pytest.mark.unit
def test_the_agents_and_the_grounding_judge_are_each_answered_where_their_settings_say() -> None:
    # Two addresses, settled where the process starts, so a replay serves the
    # grounding judge from a stand-in of its own rather than out of the
    # writer's recordings.
    model_settings = _vendors_reaching_two_addresses().model_settings

    Scenario() \
        .when(lambda: _what_is_held_inside(the_models_for(model_settings))) \
        .then(all_of(
            _the_agents_answered_by(AnthropicProvider(model_settings)),
            _the_grounding_judge_answered_by(
                AnthropicProvider(model_settings.for_the_grounding_judge()))
        ))


@pytest.mark.unit
def test_a_process_that_searches_no_memory_still_files_what_was_tried() -> None:
    # Memory switched off stops the store, never the filing: every walk files
    # its record, so a deployment that switches memory on later has every
    # incident it walked in the meantime. With no store at all, filing still
    # reaches for the database - and a filing that went nowhere would lose
    # exactly the incidents that make switching on worth it.
    Scenario() \
        .given(
            collaborators := against(_connections_that_refuse_with(_TheDatabaseWasReached()),
                                     _a_read_tier_that_must_not_be_reached(),
                                     _a_write_tier_that_must_not_be_reached(),
                                     None,
                                     Holding(),
                                     settings=Configuration.read(as_handed),
                                     vendors=Vendors.read(as_handed),
                                     models=_models_that_must_not_be_asked())
        ) \
        .when(attempting(lambda: collaborators.closing.remember_incident(_a_record()))) \
        .then(an_error_was_raised(_TheDatabaseWasReached))


@pytest.mark.unit
def test_the_action_a_walk_acts_for_is_held_by_the_process_holding_its_run() -> None:
    # Where the write client reads it as each call is made. Acting for an
    # action anywhere else would mark nothing the walk wrote.
    holding = Holding()
    some_action_id = "6f1c1d2e-0000-4000-8000-0000000000a1"

    Scenario() \
        .given(
            collaborators := against(_connections_that_must_not_be_opened(),
                                     _a_read_tier_that_must_not_be_reached(),
                                     _a_write_tier_that_must_not_be_reached(),
                                     None,
                                     holding,
                                     settings=Configuration.read(as_handed),
                                     vendors=Vendors.read(as_handed),
                                     models=_models_that_must_not_be_asked())
        ) \
        .when(lambda: _the_action_held_while(collaborators, some_action_id, holding)) \
        .then(the_answer_was(some_action_id))


@pytest.mark.unit
def test_an_attempt_at_a_mitigation_publishes_where_the_walk_does() -> None:
    # Handed to two parts of the walk, and the one publisher: an attempt bound
    # to one of its own could tell its part of the incident somewhere the rest
    # of the account is not.
    Scenario() \
        .given(no_connections := _connections_that_must_not_be_opened()) \
        .when(lambda: against(no_connections,
                              _a_read_tier_that_must_not_be_reached(),
                              _a_write_tier_that_must_not_be_reached(),
                              None,
                              Holding(),
                              settings=Configuration.read(as_handed),
                              vendors=Vendors.read(as_handed),
                              models=_models_that_must_not_be_asked())) \
        .then(_an_attempt_publishes_where_the_walk_does())


@pytest.mark.unit
def test_a_process_that_keeps_no_memory_says_so_when_it_starts(
    caplog: pytest.LogCaptureFixture
) -> None:
    # A real configuration rather than a failure, and the one setting that makes
    # two otherwise identical runs walk differently - so the log of a run says
    # which of the two it was.
    Scenario() \
        .given(
            calling(lambda: caplog.set_level(logging.INFO)),
            settings_keeping_no_memory := as_handed(IncidentMemorySettings)(
                incident_memory_enabled=False
            )
        ) \
        .when(lambda: _what_is_held_inside(the_store_for(settings_keeping_no_memory))) \
        .then(
            one_record_was_logged(caplog, "apps.worker.assembling", logging.INFO,
                                  "incident memory disabled")
        )


@pytest.mark.unit
@pytest.mark.parametrize(("declared_by", "bound", "model"), [
    pytest.param("investigation", "investigation_max_tokens", "investigation_model",
                 id="investigation"),
    pytest.param("fixes", "codefix_max_tokens", "codefix_model", id="codefix")
])
def test_a_token_bound_reaching_past_its_models_window_is_refused_as_the_process_starts(
    declared_by: str, bound: str, model: str
) -> None:
    # The bound keeps each request inside the model's window only while it fits
    # there with the answer's room on top - so a bound of the whole window leaves
    # no room for an answer. Refused where the process starts, since the other
    # place a deployment would learn it is a request refused mid-incident.
    models = Vendors.read(as_handed).model_settings
    the_model = getattr(models, model)
    as_read = Configuration.read(as_handed)
    settings = replace(as_read, **{
        declared_by: getattr(as_read, declared_by).model_copy(
            update={bound: context_window_of(the_model)})
    })

    Scenario() \
        .when(attempting(lambda: bounds_within_their_windows(settings.investigation,
                                                             settings.fixes,
                                                             models))) \
        .then(
            all_of(
                an_error_was_raised(ValueError),
                the_error_mentioned(the_model)
            )
        )


@pytest.mark.unit
def test_the_token_bounds_a_deployment_is_given_by_default_fit_their_models_windows() -> None:
    # The other half: a check that refused the bounds and models a deployment
    # ships with would stop every worker from starting, for nothing anybody set.
    # The declared defaults, as each class reads them when handed nothing.
    as_read = Configuration.read(as_handed)
    investigation_by_default = as_read.investigation
    fixes_by_default = as_read.fixes
    models_by_default = Vendors.read(as_handed).model_settings

    Scenario() \
        .when(attempting(lambda: bounds_within_their_windows(investigation_by_default,
                                                             fixes_by_default,
                                                             models_by_default))) \
        .then(_nothing_was_refused())


def _nothing_was_refused() -> Assertion[Exception | None]:
    """That the process would start: the check raised nothing."""
    def assertion(raised: Exception | None) -> bool:
        if raised is not None:
            raise AssertionError(
                f"Expected the bounds a deployment is given by default to be accepted, "
                f"and they were refused: {raised}"
            )

        return True

    return assertion


def _vendors_reaching_two_addresses() -> Vendors:
    """The process's vendors' settings, with the agents' model and the
    grounding judge's at two different addresses."""
    every_vendor = Vendors.read(as_handed)

    return replace(every_vendor, model_settings=every_vendor.model_settings.model_copy(update={
        "anthropic_base_url": WHERE_THE_AGENTS_ARE_ANSWERED,
        "grounding_judge_anthropic_base_url": WHERE_THE_GROUNDING_JUDGE_IS_ANSWERED
    }))


def _settings_with_the_judges_effort_alone() -> Configuration:
    """The process's settings, with the judges asked at an effort no other
    agent is asked at - whichever module declares each effort."""
    settings = Configuration.read(as_handed)

    return replace(settings, **{
        part.name: _with_the_judges_effort_alone(getattr(settings, part.name))
        for part in dataclasses.fields(settings)
    })


def _with_the_judges_effort_alone[S: DeclaredSettings](declared: S) -> S:
    """One module's settings, with the judges' effort at the judges' alone and
    every other effort it declares at another."""
    return declared.model_copy(update={
        field: THE_JUDGES_EFFORT if field == "judge_effort" else EVERY_OTHER_EFFORT
        for field in type(declared).model_fields if field.endswith("_effort")
    })


def _vendors_with_the_judges_model_alone() -> Vendors:
    """The process's vendors' settings, with the judges on a model no other
    agent runs on."""
    every_vendor = Vendors.read(as_handed)

    return replace(every_vendor, model_settings=every_vendor.model_settings.model_copy(update={
        "judge_model": THE_JUDGES_MODEL
    }))


def _the_action_held_while(collaborators: Collaborators,
                           action_id: str,
                           holding: Holding) -> str | None:
    """Which action the process holds while the walk acts for `action_id`."""
    with _the_attempts_of(collaborators).acting_for(action_id):
        return holding.current_action()


def _the_attempts_of(collaborators: Collaborators) -> Attempts:
    """The Mitigator's attempts the walk was assembled with, as the root built
    them - the walk names only the port."""
    return cast(Attempts, collaborators.mitigation.attempts)


def _what_is_held_inside(held: AbstractContextManager[Any]) -> Any:
    with held as inside:
        return inside


def _a_read_tier_that_must_not_be_reached() -> ReadTier:
    """The read tier, every question to which fails.

    The parallel of the connections above, and it holds for the same reason:
    assembling binds the tier's reads and asks none of them, so anything that
    asked one would fail here rather than quietly be answered.
    """
    tier: ReadTier = _a_tier_refusing_every_question(ReadTier)

    return tier


def _a_write_tier_that_must_not_be_reached() -> WriteTier:
    """The write tier, every question to which fails, for the read tier's
    reason."""
    tier: WriteTier = _a_tier_refusing_every_question(WriteTier)

    return tier


def _a_tier_refusing_every_question(tier: type[object]) -> Any:
    stood_in = create_autospec(tier, instance=True)

    for name in dir(tier):
        if not name.startswith("_") and callable(getattr(tier, name)):
            getattr(stood_in, name).side_effect = AssertionError(
                f"Assembling must not ask the tier [{name}].")

    return stood_in


def _a_read_tier_answering_nothing_changed() -> Any:
    """The read tier, whose deploy history is empty, recording what it is asked."""
    read = create_autospec(ReadTier, instance=True)
    read.get_change_events.return_value = []

    return read


def _a_write_tier_answering_nothing_changed() -> Any:
    """The write tier, whose flag history is empty, recording what it is asked."""
    write = create_autospec(WriteTier, instance=True)
    write.get_recent_flag_changes.return_value = []

    return write


def _the_changes_read_through(collaborators: Collaborators) -> None:
    """The Investigator's change channel, as assembled, asked about one window."""
    investigate = collaborators.investigation.investigate
    fetch_change_events = getattr(investigate, "keywords", {})["fetch_change_events"]
    fetch_change_events(SOME_SERVICE, SOME_WINDOW_START, SOME_WINDOW_END)


def _the_tier_was_asked_only(tier: Any, history: str) -> Assertion[None]:
    """That `history` was the one question the tier was asked, and asked once."""
    def assertion(dont_care_read: None) -> bool:
        asked = [name for name, dont_care_args, dont_care_keywords in tier.method_calls]

        if asked != [history]:
            raise AssertionError(
                f"Expected the tier to be asked for [{history}] alone, got {asked}.")

        return True

    return assertion


def _connections_that_must_not_be_opened() -> Connections:
    @contextmanager
    def no_connections() -> Generator[psycopg.Connection]:
        raise AssertionError("Assembling must not open a connection.")
        yield  # unreachable, and what makes this a generator

    return no_connections


class _TheDatabaseWasReached(Exception):
    """Raised by a source of connections the moment one is asked for - so a
    collaborator that reached the database says so, and one that did nothing
    says nothing."""


def _connections_that_refuse_with(refusal: Exception) -> Connections:
    @contextmanager
    def refusing() -> Generator[psycopg.Connection]:
        raise refusal
        yield  # unreachable, and what makes this a generator

    return refusing


def _a_record() -> RememberedIncident:
    """What one incident tried, as a finished walk composes it."""
    dont_care_incident = "0f5c4d6e-3a1b-4c2d-8e9f-1a2b3c4d5e6f"
    dont_care_description = "checkout began failing after a flag was switched on"

    return RememberedIncident(
        incident_id=dont_care_incident,
        described_as=dont_care_description,
        service="io-shop",
        alert_name="HighErrorRate",
        tried=[]
    )


def _every_collaborator_was_supplied() -> Assertion[Collaborators]:
    """That every record came back whole.

    Looked for inside each of the records, since that is where the collaborators
    are: the records themselves are always there.

    A frozen dataclass with no defaults cannot be built short, so this is really
    an assertion that `against` returned at all - which, given the source it was
    handed, is the assertion that it reached for nothing.
    """
    def assertion(collaborators: Collaborators) -> bool:
        records = {record.name: getattr(collaborators, record.name)
                   for record in dataclasses.fields(collaborators)}
        missing = [f"{name}.{field.name}" for name, record in records.items()
                   for field in dataclasses.fields(record)
                   if getattr(record, field.name) is None]

        if missing:
            raise AssertionError(f"Assembled without {sorted(missing)}")

        return True

    return assertion


def _an_attempt_publishes_where_the_walk_does() -> Assertion[Collaborators]:
    """By identity: two publishers built alike are still two."""
    def assertion(collaborators: Collaborators) -> bool:
        attempts_publisher = _the_attempts_of(collaborators).publisher
        walks_publisher = collaborators.walk.publisher

        if attempts_publisher is not walks_publisher:
            raise AssertionError(
                f"Expected an attempt to publish through the walk's own publisher "
                f"[{walks_publisher}], got [{attempts_publisher}].")

        return True

    return assertion


def _taking_an_action_needs_only(supplied: frozenset[str]) -> Assertion[Collaborators]:
    def assertion(collaborators: Collaborators) -> bool:
        _nothing_beyond(supplied, _still_required_of(_the_attempts_of(collaborators).take),
                        "take an action")

        return True

    return assertion


def _putting_a_change_back_needs_only(supplied: frozenset[str]) -> Assertion[Collaborators]:
    """The undo bound *inside* the action, which the check above cannot see.

    Supplying `undo` satisfies `take_action`'s own signature however short the
    undo itself was bound, so the two are separate questions - and the undo's is
    asked on the path a refuted mitigation takes, which is the path nobody
    watches.
    """
    def assertion(collaborators: Collaborators) -> bool:
        undo = getattr(_the_attempts_of(collaborators).take, "keywords", {}).get("undo")

        if undo is None:
            raise AssertionError(
                "Taking an action was bound without an undo, so a refuted "
                "mitigation has nothing to put itself back with."
            )

        _nothing_beyond(supplied, _still_required_of(undo), "put a change back")

        return True

    return assertion


def _reading_the_rule_needs_only(supplied: frozenset[str]) -> Assertion[Collaborators]:
    """The rule reader, which `take_action` defaults to none.

    So the check on the action cannot see it missing: the action is callable
    without it, and an incident paged by a series alert is then judged by the
    levels rather than by the rule that paged - a wrong verdict, not a
    `TypeError`, and so the quieter of the two.
    """
    def assertion(collaborators: Collaborators) -> bool:
        read_rule = getattr(_the_attempts_of(collaborators).take, "keywords", {}).get(
            "read_rule")

        if read_rule is None:
            raise AssertionError(
                "Taking an action was bound without a way to read the alert "
                "rule, so a mitigation on a series alert is judged by the "
                "levels rather than by the rule that paged."
            )

        _nothing_beyond(supplied, _still_required_of(read_rule), "read the rule that paged")

        return True

    return assertion


def _reading_the_deploy_history_needs_only(
    supplied: frozenset[str]
) -> Assertion[Collaborators]:
    def assertion(collaborators: Collaborators) -> bool:
        _nothing_beyond(
            supplied,
            _still_required_of(collaborators.investigation.fetch_deployments),
            "read what was deployed"
        )

        return True

    return assertion


def _investigating_needs_only(supplied: frozenset[str]) -> Assertion[Collaborators]:
    def assertion(collaborators: Collaborators) -> bool:
        _nothing_beyond(
            supplied,
            _still_required_of(collaborators.investigation.investigate),
            "investigate"
        )

        return True

    return assertion


def _the_postmortem_is_asked_under(expected: ModelPolicy) -> Assertion[Collaborators]:
    """The policy the postmortem's model is built with, read off the binding.

    Off the binding because that is the only place it can be seen: the client
    is built per incident, inside the walk, and a model asked without its brief
    answers in the same shape as one asked with it.
    """
    def assertion(collaborators: Collaborators) -> bool:
        write_postmortem = collaborators.closing.write_postmortem
        client_for = getattr(write_postmortem, "keywords", {}).get("client_for")
        policy = getattr(client_for, "keywords", {}).get("policy")

        if policy != expected:
            raise AssertionError(
                f"Expected the postmortem to be written by a model asked under "
                f"[{expected}], got [{policy}].")

        return True

    return assertion


def _models_that_must_not_be_asked() -> Models:
    """The agents' provider and the grounding judge's, two of them, neither
    of which builds a client.

    Assembling binds each provider and asks neither for a client - a walk
    does that, per incident - so anything that asked would fail here rather
    than quietly be answered.
    """
    return Models(agents=_a_provider_that_must_not_be_asked("the agents'"),
                  grounding_judge=_a_provider_that_must_not_be_asked(
                      "the grounding judge's"))


def _a_provider_that_must_not_be_asked(whose: str) -> ModelProvider:
    stood_in = create_autospec(ModelProvider, instance=True)
    stood_in.client.side_effect = AssertionError(
        f"Assembling must not ask {whose} provider for a client.")
    provider: ModelProvider = stood_in

    return provider


def _read_by_the_grounding_judge_under(record: str, writer: str, policy: ModelPolicy,
                                       provider: ModelProvider) -> Assertion[Collaborators]:
    """The policy and the provider the grounding judge of `writer`, a field of
    `record`, is built with, read off the binding - where alone they can be
    seen, as the postmortem's own model's are."""
    def assertion(collaborators: Collaborators) -> bool:
        binding = getattr(getattr(collaborators, record), writer)
        judge_for = getattr(binding, "keywords", {}).get("judge_for")
        bound = getattr(judge_for, "keywords", {})
        reached = next(iter(getattr(judge_for, "args", ())), None)

        if bound.get("policy") != policy or reached is not provider:
            raise AssertionError(
                f"Expected [{writer}] read by the grounding judge asked under [{policy}] over "
                f"[{provider}], got [{bound.get('policy')}] over [{reached}].")

        return True

    return assertion


def _the_explanation_judged_under(policy: ModelPolicy,
                                  provider: ModelProvider) -> Assertion[Collaborators]:
    """The policy and the provider Code-Fix's explanation judge is built with,
    read off the binding - where alone they can be seen, as the grounding
    judge's are: the judge is built per incident, inside the walk, over the
    conversations its provider answers."""
    def assertion(collaborators: Collaborators) -> bool:
        judge = getattr(collaborators.fix.propose_fix, "keywords", {}).get("judge")
        bound = getattr(judge, "keywords", {})
        conversations = next(iter(getattr(judge, "args", ())), None)
        client_for = getattr(conversations, "keywords", {}).get("client_for")
        reached = next(iter(getattr(client_for, "args", ())), None)

        if bound.get("policy") != policy or reached is not provider:
            raise AssertionError(
                f"Expected Code-Fix's explanation judged under [{policy}] over "
                f"[{provider}], got [{bound.get('policy')}] over [{reached}].")

        return True

    return assertion


def _answered_by(record: str, agent: str,
                 provider: ModelProvider) -> Assertion[Collaborators]:
    """The provider the model of `agent`, a field of `record`, is built over,
    read off the binding.

    The two agents with a loop are handed a factory of conversations, whose
    client comes from a factory bound to the provider; the two writers are
    handed the client factory itself.
    """
    def assertion(collaborators: Collaborators) -> bool:
        bound = getattr(getattr(getattr(collaborators, record), agent), "keywords", {})
        conversations = bound.get("conversations")
        client_for = (getattr(conversations, "keywords", {}).get("client_for")
                      if conversations is not None else bound.get("client_for"))
        reached = next(iter(getattr(client_for, "args", ())), None)

        if reached is not provider:
            raise AssertionError(
                f"Expected [{agent}] answered by [{provider}], got [{reached}].")

        return True

    return assertion


def _the_agents_answered_by(expected: AnthropicProvider) -> Assertion[Models]:
    """That every agent's provider is reached where `expected` is."""
    def assertion(models: Models) -> bool:
        if models.agents != expected:
            # By address alone: the settings carry the key.
            raise AssertionError(
                f"Expected the agents answered at [{_the_address_of(expected)}], got "
                f"[{_the_address_of(models.agents)}].")

        return True

    return assertion


def _the_grounding_judge_answered_by(expected: AnthropicProvider) -> Assertion[Models]:
    """That the grounding judge's provider is reached where `expected` is."""
    def assertion(models: Models) -> bool:
        if models.grounding_judge != expected:
            # By address alone: the settings carry the key.
            raise AssertionError(
                f"Expected the grounding judge answered at [{_the_address_of(expected)}], "
                f"got [{_the_address_of(models.grounding_judge)}].")

        return True

    return assertion


def _the_address_of(provider: object) -> object:
    """Where a provider reaches its model, and nothing else it was built with."""
    return getattr(getattr(provider, "settings", None), "anthropic_base_url", None)


def _still_required_of(call: Callable[..., Any]) -> set[str]:
    """Every parameter the call has left, after whatever was bound into it.

    `inspect.signature` resolves a partial's bound keywords into defaults, so
    what comes back here is exactly what a caller would still have to pass -
    which is the question being asked.
    """
    return {
        name for name, parameter in inspect.signature(call).parameters.items()
        if parameter.default is inspect.Parameter.empty
        and parameter.kind not in (
            inspect.Parameter.VAR_POSITIONAL, inspect.Parameter.VAR_KEYWORD
        )
    }


def _nothing_beyond(supplied: frozenset[str], required: set[str], what: str) -> None:
    unbound = required - supplied

    if unbound:
        raise AssertionError(
            f"Assembling left {sorted(unbound)} unbound, so the walk would "
            f"raise TypeError the first time it tried to {what} - and every "
            f"gate would pass until it did."
        )
