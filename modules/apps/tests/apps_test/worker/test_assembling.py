"""What a deployment supplies a walk with, and when it is allowed to reach out.

`against` is the only thing in the worker that knows a database can be
had, so it is the only place a graph could quietly acquire one. Two properties
of it keep the walk testable without infrastructure, and neither is visible from
inside a node: assembling touches nothing, and every collaborator bound here is
bound *whole*. That nothing on the records has a default a forgetful test could
fall through to is the records' own, and is held where they are declared
(`test_collaborators`).

The second is the one no type checker does for us, where a collaborator is bound
with `functools.partial`: a partial that leaves a required keyword unsupplied is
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
from unittest.mock import MagicMock, create_autospec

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
    Kept,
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
from codefix_agent import CodeFix, explanation_judge_policy
from core import DeclaredSettings, Fence, Holding
from executive_synopsis import SynopsisWriter
from incident_memory import IncidentMemorySettings, RememberedIncident
from incident_record import CHAT_RELAY
from investigation_agent import Investigator
from llm_anthropic import AnthropicProvider, context_window_of
from mitigation import Attempts, Mitigator
from orchestrator import Collaborators
from postgres import Connections
from postmortem_writing import PostmortemWriter, judge_policy, postmortem_policy
from read_mcp_client import ReadTier
from write_mcp_client import WriteTier

# What the investigation node asks the deploy history: which service, where the
# window ends, and the incident's receipts. The settings and the read tier are
# the binding's.
WHAT_THE_INVESTIGATION_NODE_ASKS = frozenset({"service", "onset", "replay"})

# One window of one service, which nothing here reads.
SOME_SERVICE = "io-shop"
SOME_WINDOW_START = "2026-08-29T20:00:00Z"
SOME_WINDOW_END = "2026-08-29T22:15:00Z"

# Any incident, where all a case asks of it is that it is the one asked about.
SOME_INCIDENT_ID = "6f1c2a8e-4b1d-4c6e-9a51-0d2f3b7e8c11"

# Any run this process could hold.
SOME_FENCE = Fence(run_id="6f1c1d2e-0000-4000-8000-000000000001", epoch=3)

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
def test_the_deploy_history_is_bound_with_everything_but_the_question() -> None:
    # The investigation node asks it about a service and an onset, for an
    # incident's receipts, and nothing else - and a partial short of anything
    # more is well-typed until the first round reads it, which is in the middle
    # of an incident, after the model has been paid for.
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
    # its own brief, at the judges' model and effort. A judge bound over another
    # provider or under another policy has the type this one has, and every test
    # downstream of here stays green.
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
def test_the_agents_leave_their_receipts_where_the_walk_does() -> None:
    # What an agent read and what its model was asked are read back beside what
    # the walk read, as one incident's receipts. An agent built with a recorder
    # of its own has the type this one has, and its receipts are found by nobody.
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
            _every_agent_s_recorder_is_the_walk_s()
        )


@pytest.mark.unit
@pytest.mark.parametrize("last_try", [True, False], ids=["last-try", "tries-left"])
def test_both_writers_are_told_of_the_last_try_by_the_claim_the_process_holds(
    *, last_try: bool
) -> None:
    # On a run's last try a model out of reach ends the write-up, and on any
    # other the run. A writer that asked anywhere else would lose the write-up
    # nobody is coming to write again, or give up one a later try would write.
    holding = Holding()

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
        .when(
            lambda: _what_each_writer_is_told_while_holding(collaborators, holding,
                                                            last_try=last_try)
        ) \
        .then(
            the_answer_was({"the postmortem's writer": last_try,
                            "the synopsis's writer": last_try})
        )


@pytest.mark.unit
def test_the_postmortem_waits_for_the_chat_relay_before_it_reads_the_incident() -> None:
    # The relay is a process of its own: an incident over within seconds is read
    # before it says the first line, and written up as one nobody was told of.
    # The next connection opened is the reading's, and is refused: what was
    # asked by then is what was waited on.
    asked_about: Kept[object] = Kept()

    Scenario() \
        .given(
            collaborators := against(
                _connections_answering_once_then_refusing(asked_about, _TheDatabaseWasReached()),
                _a_read_tier_that_must_not_be_reached(),
                _a_write_tier_that_must_not_be_reached(),
                None,
                Holding(),
                settings=Configuration.read(as_handed),
                vendors=Vendors.read(as_handed),
                models=_models_that_must_not_be_asked())
        ) \
        .when(
            attempting(lambda: collaborators.closing.write_postmortem(SOME_INCIDENT_ID))
        ) \
        .then(all_of(
            an_error_was_raised(_TheDatabaseWasReached),
            _the_place_asked_for_was(CHAT_RELAY, SOME_INCIDENT_ID, asked_about)
        ))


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
    # agent has a default of its own to fall back on - so an agent built
    # without it would not start, and one built with the grounding judge's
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
def test_the_investigation_and_an_attempt_at_a_mitigation_publish_where_the_walk_does() -> None:
    # Handed to four parts of the walk, and the one publisher: an attempt bound to
    # one of its own, the Mitigator it watches the service with, or the
    # Investigator before either, could tell its part of the incident somewhere
    # the rest of the account is not.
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
        .then(_every_part_publishes_where_the_walk_does())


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


def _what_each_writer_is_told_while_holding(collaborators: Collaborators,
                                            holding: Holding,
                                            *, last_try: bool) -> dict[str, bool]:
    """Whether each writer takes the run the process holds for its last try."""
    postmortem = _the_postmortem_writer_asked_by(collaborators.closing.write_postmortem)
    synopsis = _the_synopsis_writer_asked_by(collaborators.closing.write_synopsis)

    with holding.of(SOME_FENCE, last_try=last_try):
        return {"the postmortem's writer": postmortem.last_try(),
                "the synopsis's writer": synopsis.last_try()}


def _the_attempts_of(collaborators: Collaborators) -> Attempts:
    """The Mitigator's attempts the walk was assembled with, as the root built
    them - the walk names only the port."""
    return cast(Attempts, collaborators.mitigation.attempts)


def _the_mitigator_asked_by(asking: object) -> Mitigator:
    """The Mitigator one of the attempt's ports is a method of."""
    mitigator = getattr(asking, "__self__", None)

    if not isinstance(mitigator, Mitigator):
        raise AssertionError(f"Expected a method of a Mitigator, got [{asking}].")

    return mitigator


def _the_investigator_asked_by(asking: object) -> Investigator:
    """The Investigator the walk's port is a method of."""
    investigator = getattr(asking, "__self__", None)

    if not isinstance(investigator, Investigator):
        raise AssertionError(f"Expected a method of an Investigator, got [{asking}].")

    return investigator


def _the_code_fix_asked_by(asking: object) -> CodeFix:
    """The Code-Fix the walk's port is a method of."""
    code_fix = getattr(asking, "__self__", None)

    if not isinstance(code_fix, CodeFix):
        raise AssertionError(f"Expected a method of a CodeFix, got [{asking}].")

    return code_fix


def _the_postmortem_writer_asked_by(asking: object) -> PostmortemWriter:
    """The postmortem's writer the walk's port is a method of."""
    writer = getattr(asking, "__self__", None)

    if not isinstance(writer, PostmortemWriter):
        raise AssertionError(f"Expected a method of a PostmortemWriter, got [{asking}].")

    return writer


def _the_synopsis_writer_asked_by(asking: object) -> SynopsisWriter:
    """The synopsis's writer the walk's port is a method of."""
    writer = getattr(asking, "__self__", None)

    if not isinstance(writer, SynopsisWriter):
        raise AssertionError(f"Expected a method of a SynopsisWriter, got [{asking}].")

    return writer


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
    investigator = _the_investigator_asked_by(collaborators.investigation.investigate)
    investigator.fetch_change_events(SOME_SERVICE, SOME_WINDOW_START, SOME_WINDOW_END)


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


def _connections_answering_once_then_refusing(asked_about: Kept[object],
                                              refusal: Exception) -> Connections:
    """A record whose every reader is where the incident's first line is, on the
    first connection opened, keeping what each statement on it asks about - and
    `refusal` from every connection after."""
    dont_care_where = 1
    cursor: MagicMock = create_autospec(psycopg.Cursor, instance=True)
    cursor.__enter__.return_value = cursor
    cursor.execute.side_effect = lambda dont_care_statement, asked: asked_about.take(asked[0])
    cursor.fetchone.return_value = (dont_care_where,)
    connection: MagicMock = create_autospec(psycopg.Connection, instance=True)
    connection.cursor.return_value = cursor
    still_to_open = [connection]

    @contextmanager
    def connections() -> Generator[psycopg.Connection]:
        if not still_to_open:
            raise refusal

        yield still_to_open.pop()

    return connections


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


def _every_part_publishes_where_the_walk_does() -> Assertion[Collaborators]:
    """The Investigator, the attempt, and the Mitigator that watches for a change
    it takes and for one an earlier worker made. By identity: two publishers
    built alike are still two."""
    def assertion(collaborators: Collaborators) -> bool:
        attempts = _the_attempts_of(collaborators)
        walks_publisher = collaborators.walk.publisher
        elsewhere = {
            who: publisher
            for who, publisher in {
                "the Investigator": _the_investigator_asked_by(
                    collaborators.investigation.investigate).publisher,
                "the attempt": attempts.publisher,
                "the Mitigator that takes": _the_mitigator_asked_by(attempts.take).publisher,
                "the Mitigator that watches": _the_mitigator_asked_by(
                    attempts.estate.watch).publisher
            }.items()
            if publisher is not walks_publisher
        }

        if elsewhere:
            raise AssertionError(
                f"Expected every part to publish through the walk's own publisher "
                f"[{walks_publisher}], and these publish elsewhere: {elsewhere}")

        return True

    return assertion


def _every_agent_s_recorder_is_the_walk_s() -> Assertion[Collaborators]:
    """The recorder each agent was built with, by identity: two recorders built
    alike are still two."""
    def assertion(collaborators: Collaborators) -> bool:
        walks_recorder = collaborators.walk.recorder
        elsewhere = {
            who: recorder
            for who, recorder in {
                "the Investigator": _the_investigator_asked_by(
                    collaborators.investigation.investigate).recorder,
                "Code-Fix": _the_code_fix_asked_by(collaborators.fix.propose_fix).recorder,
                "the postmortem's writer": _the_postmortem_writer_asked_by(
                    collaborators.closing.write_postmortem).recorder,
                "the synopsis's writer": _the_synopsis_writer_asked_by(
                    collaborators.closing.write_synopsis).recorder
            }.items()
            if recorder is not walks_recorder
        }

        if elsewhere:
            raise AssertionError(
                f"Expected every agent to leave its receipts with the walk's own recorder "
                f"[{walks_recorder}], and these leave them elsewhere: {elsewhere}.")

        return True

    return assertion


def _the_place_asked_for_was(reader: str, incident_id: str,
                             asked_about: Kept[object]) -> Assertion[object]:
    """That `reader`'s place was asked for, and where the incident's first line
    is, whichever was asked first."""
    def assertion(_: object) -> bool:
        if set(asked_about.taken) != {reader, incident_id}:
            raise AssertionError(
                f"Expected the place of [{reader}] asked for beside the first line of the "
                f"incident [{incident_id}] before the incident was read, and what was asked "
                f"about was {asked_about.taken}.")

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


def _the_postmortem_is_asked_under(expected: ModelPolicy) -> Assertion[Collaborators]:
    """The policy the postmortem's model is built with, read off the writer.

    Off the writer because that is the only place it can be seen: the client
    is built per incident, inside the walk, and a model asked without its brief
    answers in the same shape as one asked with it.
    """
    def assertion(collaborators: Collaborators) -> bool:
        client_for = _the_postmortem_writer_asked_by(
            collaborators.closing.write_postmortem).client_for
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
    `record`, is built with, read off the writer - where alone they can be
    seen, as the postmortem's own model's are."""
    the_writer_of: dict[str, Callable[[object], PostmortemWriter | SynopsisWriter]] = {
        "write_postmortem": _the_postmortem_writer_asked_by,
        "write_synopsis": _the_synopsis_writer_asked_by
    }

    def assertion(collaborators: Collaborators) -> bool:
        asking = getattr(getattr(collaborators, record), writer)
        judge_for = the_writer_of[writer](asking).judge_for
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
    read off the object it was built into - where alone they can be seen, as
    the grounding judge's are off the writer it reads: the judge is built per
    incident, inside the walk, over the conversations its provider answers."""
    def assertion(collaborators: Collaborators) -> bool:
        judge = _the_code_fix_asked_by(collaborators.fix.propose_fix).judge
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
    read off what the agent was given it with.

    The two agents with a loop are built with a factory of conversations, whose
    client comes from a factory bound to the provider; the two writers with that
    client factory itself.
    """
    def the_one_bound_to(conversations: object) -> object:
        return getattr(conversations, "keywords", {}).get("client_for")

    the_client_factory_of: dict[str, Callable[[object], object]] = {
        "investigate": lambda asking: the_one_bound_to(
            _the_investigator_asked_by(asking).conversations),
        "propose_fix": lambda asking: the_one_bound_to(
            _the_code_fix_asked_by(asking).conversations),
        "write_postmortem": lambda asking: _the_postmortem_writer_asked_by(asking).client_for,
        "write_synopsis": lambda asking: _the_synopsis_writer_asked_by(asking).client_for
    }

    def assertion(collaborators: Collaborators) -> bool:
        asking = getattr(getattr(collaborators, record), agent)
        client_for = the_client_factory_of[agent](asking)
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
