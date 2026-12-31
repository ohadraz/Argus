"""What a deployment supplies a walk with, and when it is allowed to reach out.

`against` is the only thing in the worker that knows a database can be
had, so it is the only place a graph could quietly acquire one. What keeps the
walk testable without infrastructure is not visible from inside a node:
assembling touches nothing. That nothing on the records has a default a
forgetful test could fall through to is the records' own, and is held where they
are declared (`test_collaborators`).

That every collaborator is bound whole is the type checker's, which holds the
lambda binding it to every argument the call needs. What it cannot see is
*which* provider, policy, publisher or recorder a collaborator was handed, since
the wrong one has the type of the right one - so that is most of what is
asserted below.
"""

from __future__ import annotations

import dataclasses
import logging
from collections.abc import Callable, Generator
from contextlib import AbstractContextManager, contextmanager, nullcontext
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from typing import Any, cast
from unittest.mock import MagicMock, call, create_autospec, sentinel

import psycopg
import pytest
from agent_runtime import Conversations, LLMClient, ModelPolicy, ModelProvider, Reasoning
from apps.adapters.oncall import OnCallSettings
from apps.worker.assembling import (
    Configuration,
    Models,
    Pools,
    Vendors,
    against,
    bounds_within_their_windows,
    the_models_for,
    the_money_for,
    the_pools_for,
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
    the_same_error_reached_the_caller,
    these_were_collected,
)
from codefix_agent import CodeFix, explanation_judge_policy
from core import DeclaredSettings, Fence, Holding, RunLost
from core.models import AlarmClaim, Alert
from core.replay import Recorder, Replay
from evidence_contract import EvidenceWindows, MetricsRead, ServiceScaling, Window
from exchange_rate_source.frankfurter import FrankfurterSettings
from executive_synopsis import SynopsisWriter, synopsis_policy
from incident_memory import IncidentMemorySettings, RememberedIncident
from incident_record import CHAT_RELAY
from investigation_agent import Investigator
from investigation_contract import EstablishedOnset, HowTheMinuteIsKnown
from llm_anthropic import AnthropicProvider, context_window_of
from mitigation import Arrival, Attempts, MitigationSettings, Mitigator
from mitigation_contract import FlagUndo, RevertFeatureFlag
from narration import ArgusAddressSettings
from orchestrator import Collaborators
from postgres import (
    Connections,
    DatabaseSettings,
    open_checkpoint_pool,
    open_pool,
)
from postmortem_writing import PostmortemWriter, Sources, judge_policy, postmortem_policy
from read_mcp_client import ReadTier
from write_mcp_client import WriteTier

from apps_test.framework.assembling import (
    a_configuration,
    a_read_tier_that_must_not_be_reached,
    a_tier_refusing_every_question,
    connections_that_must_not_be_opened,
    money_that_must_not_be_asked,
)
from apps_test.framework.passes import THE_DATABASE_OUT_OF_REACH

# One window of one service, which nothing here reads.
SOME_SERVICE = "io-shop"
SOME_WINDOW = Window(start=datetime(2026, 8, 29, 20, tzinfo=UTC),
                     end=datetime(2026, 8, 29, 22, 15, tzinfo=UTC))

# How long a start waits between asks, where no case waits.
DONT_CARE_PAUSE = 2.5

# Any incident, where all a case asks of it is that it is the one asked about.
SOME_INCIDENT_ID = "6f1c2a8e-4b1d-4c6e-9a51-0d2f3b7e8c11"

# Where the record keeps each reader's place, as the statement asking for one names
# it.
THE_READERS_PLACES = "event_cursor"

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

# An address with no host a name can spell, so a source asked there fails before any
# network.
AN_ADDRESS_NOBODY_CAN_DIAL = "https://.invalid"

# A page of the on-call platform's this incident is linked to, so the platform is asked
# about it and not for the pages under a key.
SOME_PLATFORM_INCIDENT = "PT4KHLK"

SOME_STRETCH = (datetime(2026, 8, 29, 20, 0, tzinfo=UTC), datetime(2026, 8, 29, 22, 15, tzinfo=UTC))

# Each source the worker asks itself, as a write-up asks it, and what that is filed as.
THE_SOURCES_ASKED = [
    pytest.param(lambda sources: sources.money.revenue(SOME_SERVICE, *SOME_STRETCH),
                 "revenue.takings", id="the-takings"),
    pytest.param(lambda sources: sources.money.rates(), "exchange_rates.latest",
                 id="the-exchange-rates"),
    pytest.param(lambda sources: sources.money.bands(), "pay_bands.by_title",
                 id="the-pay-bands"),
    pytest.param(lambda sources: sources.engagement(SOME_INCIDENT_ID),
                 "on_call.reported_incident", id="who-responded")
]


@pytest.mark.unit
def test_assembling_the_collaborators_opens_no_connection() -> None:
    # Everything derived from the connections is a closure over them rather than
    # an open connection - a walk is what opens one, when a node actually runs.
    # A source that refuses to open is both the fixture and the assertion here.
    # No vector store, for the same reason: what a process opened is handed in,
    # so assembling with none is assembling with nothing to reach.
    Scenario() \
        .given(no_connections := connections_that_must_not_be_opened()) \
        .when(lambda: against(no_connections,
                              a_read_tier_that_must_not_be_reached(),
                              _a_write_tier_that_must_not_be_reached(),
                              None,
                              Holding(),
                              settings=a_configuration(),
                              vendors=Vendors.read(as_handed),
                              models=_models_that_must_not_be_asked(),
                              money=money_that_must_not_be_asked())) \
        .then(_every_collaborator_was_supplied())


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
                against(connections_that_must_not_be_opened(), read, write,
                        None, Holding(), settings=a_configuration(),
                        vendors=Vendors.read(as_handed), models=_models_that_must_not_be_asked(),
                        money=money_that_must_not_be_asked())
            )
        ) \
        .then(all_of(
            _the_tier_was_asked_only(read, "get_change_events"),
            _the_tier_was_asked_only(write, "get_recent_flag_changes"),
            _the_flags_were_asked_for(write, SOME_SERVICE, SOME_WINDOW.start)
        ))


@pytest.mark.unit
def test_the_walks_flag_history_is_the_one_of_the_service_it_asks_about() -> None:
    # The binding is the root's own, so nothing else would notice it asking about
    # another service: a revert would then be weighed on that one's flags.
    Scenario() \
        .given(write := _a_write_tier_answering_nothing_changed()) \
        .when(
            lambda: against(connections_that_must_not_be_opened(),
                            a_read_tier_that_must_not_be_reached(), write, None, Holding(),
                            settings=a_configuration(), vendors=Vendors.read(as_handed),
                            models=_models_that_must_not_be_asked(),
                            money=money_that_must_not_be_asked())
            .investigation.fetch_flag_changes(service=SOME_SERVICE, onset=None)
        ) \
        .then(_the_flags_were_asked_for_of(write, SOME_SERVICE))


@pytest.mark.unit
def test_the_walk_looks_as_far_back_for_a_change_as_the_investigation_does() -> None:
    # One lookback to both. A walk handed a shorter one refuses, as a change nobody
    # recorded, the very flag the Investigator read of and blamed.
    some_lookback = timedelta(hours=30)
    some_onset = datetime(2026, 9, 22, 14, 0, tzinfo=UTC)
    settings = replace(a_configuration(), windows=as_handed(EvidenceWindows)(
        change_lookback_minutes=int(some_lookback.total_seconds() // 60)
    ))
    read = _a_read_tier_answering_nothing_changed()
    write = _a_write_tier_answering_nothing_changed()

    Scenario() \
        .given(
            investigation := against(connections_that_must_not_be_opened(), read, write, None,
                                     Holding(), settings=settings,
                                     vendors=Vendors.read(as_handed),
                                     models=_models_that_must_not_be_asked(),
                                     money=money_that_must_not_be_asked()).investigation
        ) \
        .when(lambda: (
            investigation.fetch_flag_changes(service=SOME_SERVICE, onset=some_onset).since,
            investigation.fetch_deployments(service=SOME_SERVICE, onset=some_onset),
            read.get_change_events.call_args.kwargs["window"].start
        )) \
        .then(the_answer_was((some_onset - some_lookback, [], some_onset - some_lookback)))


@pytest.mark.unit
def test_the_postmortem_is_written_by_a_model_given_its_brief() -> None:
    # The brief rides in the policy the postmortem's client is built with, and
    # nowhere else - so a binding that built the client from a policy of its own
    # would write every postmortem from the incident alone. The write-up would
    # still arrive in the right shape and read well, which is why nothing
    # downstream of here would notice.
    settings = a_configuration()
    vendors = Vendors.read(as_handed)

    Scenario() \
        .given(models := _models_building_a_client_each()) \
        .when(
            lambda: _the_client_the_postmortem_is_written_by(
                against(connections_that_must_not_be_opened(),
                        a_read_tier_that_must_not_be_reached(),
                        _a_write_tier_that_must_not_be_reached(),
                        None,
                        Holding(),
                        settings=settings,
                        vendors=vendors,
                        models=models,
                        money=money_that_must_not_be_asked())
            )
        ) \
        .then(
            _asked_for_one_client_under(
                postmortem_policy(vendors.model_settings.postmortem_model,
                                  settings.postmortem.postmortem_effort),
                models.agents)
        )


@pytest.mark.unit
def test_the_synopsis_is_written_under_a_policy_of_its_own() -> None:
    # Its model and effort are the postmortem's, and the two policies are bound
    # side by side - so one handed the other's differs in the brief alone, and
    # would ask for a whole postmortem where a paragraph is wanted.
    settings = a_configuration()
    vendors = Vendors.read(as_handed)

    Scenario() \
        .given(models := _models_building_a_client_each()) \
        .when(
            lambda: _the_client_the_synopsis_is_written_by(
                against(connections_that_must_not_be_opened(),
                        a_read_tier_that_must_not_be_reached(),
                        _a_write_tier_that_must_not_be_reached(),
                        None,
                        Holding(),
                        settings=settings,
                        vendors=vendors,
                        models=models,
                        money=money_that_must_not_be_asked())
            )
        ) \
        .then(
            _asked_for_one_client_under(
                synopsis_policy(vendors.model_settings.postmortem_model,
                                settings.postmortem.postmortem_effort),
                models.agents)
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
        .given(models := _models_building_a_client_each()) \
        .when(
            lambda: _the_client_judging_what_is_written_by(
                writer,
                against(connections_that_must_not_be_opened(),
                        a_read_tier_that_must_not_be_reached(),
                        _a_write_tier_that_must_not_be_reached(),
                        None,
                        Holding(),
                        settings=settings,
                        vendors=vendors,
                        models=models,
                        money=money_that_must_not_be_asked())
            )
        ) \
        .then(all_of(
            _asked_for_one_client_under(
                judge_policy(vendors.model_settings.judge_model,
                             settings.postmortem.judge_effort),
                models.grounding_judge),
            _asked_for_no_client(models.agents)
        ))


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
        .given(models := _models_building_a_client_each()) \
        .when(
            lambda: _the_judge_of_code_fix_s_explanation(
                against(connections_that_must_not_be_opened(),
                        a_read_tier_that_must_not_be_reached(),
                        _a_write_tier_that_must_not_be_reached(),
                        None,
                        Holding(),
                        settings=settings,
                        vendors=vendors,
                        models=models,
                        money=money_that_must_not_be_asked())
            )
        ) \
        .then(all_of(
            _asked_for_one_client_under(
                explanation_judge_policy(vendors.model_settings.judge_model,
                                         settings.postmortem.judge_effort),
                models.agents),
            _asked_for_no_client(models.grounding_judge)
        ))


@pytest.mark.unit
def test_every_agent_files_its_model_s_calls_in_one_log() -> None:
    # What each agent's model was asked is read back together, as one incident's.
    # An agent built with a recorder of its own has the type this one has, and
    # what it files is found by nobody.
    Scenario() \
        .given(no_connections := connections_that_must_not_be_opened()) \
        .when(lambda: against(no_connections,
                              a_read_tier_that_must_not_be_reached(),
                              _a_write_tier_that_must_not_be_reached(),
                              None,
                              Holding(),
                              settings=a_configuration(),
                              vendors=Vendors.read(as_handed),
                              models=_models_that_must_not_be_asked(),
                              money=money_that_must_not_be_asked())) \
        .then(
            _every_agent_s_recorder_is_the_same()
        )


@pytest.mark.unit
@pytest.mark.parametrize(("asking", "asked"), THE_SOURCES_ASKED)
def test_each_source_the_worker_asks_for_a_write_up_files_what_came_of_it(
    asking: Callable[[Sources], object], asked: str
) -> None:
    # Bound past what files it, a source answers all the same and nothing says that the
    # log is short of it. Asked of sources that cannot be reached, which is filed too -
    # and answered with nothing or with the failure, as each adapter has it.
    filed: Kept[tuple[str, str, str]] = Kept()
    holding = Holding()

    with _the_sources_of_a_worker_over(_a_record_filing_calls_into(filed), holding) as sources:
        Scenario() \
            .given(sources) \
            .when(attempting(lambda: _asked_while_holding(sources, asking, holding))) \
            .then(these_were_collected(filed, [(SOME_INCIDENT_ID, "lookup", asked)]))


@pytest.mark.unit
@pytest.mark.parametrize(("asking", "dont_care_asked"), THE_SOURCES_ASKED)
def test_a_run_found_lost_as_a_source_s_answer_is_filed_is_no_missing_figure(
    asking: Callable[[Sources], object], dont_care_asked: str
) -> None:
    # Every source answers a failure with "could not say", and the write-up goes on. A
    # lost run is another worker's incident, and there is to be no write-up here.
    the_run_lost = RunLost("another worker holds it")
    holding = Holding()

    def refused(dont_care_row: object) -> None:
        raise the_run_lost

    with _the_sources_of_a_worker_over(_a_record_answering(refused), holding) as sources:
        Scenario() \
            .given(sources) \
            .when(attempting(lambda: _asked_while_holding(sources, asking, holding),
                             even=RunLost)) \
            .then(the_same_error_reached_the_caller(the_run_lost))


@pytest.mark.unit
def test_both_write_ups_ask_the_same_sources_of_money() -> None:
    # The response is priced for the synopsis, by the bands: read through anything else
    # they would be filed nowhere.
    Scenario() \
        .given(
            collaborators := against(connections_that_must_not_be_opened(),
                                     a_read_tier_that_must_not_be_reached(),
                                     _a_write_tier_that_must_not_be_reached(),
                                     None,
                                     Holding(),
                                     settings=a_configuration(),
                                     vendors=Vendors.read(as_handed),
                                     models=_models_that_must_not_be_asked(),
                                     money=money_that_must_not_be_asked())
        ) \
        .when(lambda: _the_synopsis_writer_asked_by(
            collaborators.closing.write_synopsis).money) \
        .then(_it_is_the_very(_the_postmortem_writer_asked_by(
            collaborators.closing.write_postmortem).sources.money))


@pytest.mark.unit
@pytest.mark.parametrize("last_try", [True, False], ids=["last-try", "tries-left"])
def test_the_walk_and_both_writers_are_told_of_the_last_try_by_the_claim_the_process_holds(
    *, last_try: bool
) -> None:
    # On a run's last try a model or a database out of reach ends the step that
    # met it, and on any other the run. One that asked anywhere else would lose
    # the write-up nobody is coming to write again, or give up a fix, a memory
    # or a write-up a later try would make.
    holding = Holding()

    Scenario() \
        .given(
            collaborators := against(connections_that_must_not_be_opened(),
                                     a_read_tier_that_must_not_be_reached(),
                                     _a_write_tier_that_must_not_be_reached(),
                                     None,
                                     holding,
                                     settings=a_configuration(),
                                     vendors=Vendors.read(as_handed),
                                     models=_models_that_must_not_be_asked(),
                                     money=money_that_must_not_be_asked())
        ) \
        .when(
            lambda: _what_each_is_told_while_holding(collaborators, holding,
                                                     last_try=last_try)
        ) \
        .then(
            the_answer_was({"the walk's own steps": last_try,
                            "the postmortem's writer": last_try,
                            "the synopsis's writer": last_try})
        )


@pytest.mark.unit
def test_the_postmortem_waits_for_the_chat_relay_before_it_reads_the_incident() -> None:
    # The relay is a process of its own: an incident over within seconds is read
    # before it says the first line, and written up as one nobody was told of.
    # The next connection opened is the reading's, and is refused: what was
    # asked by then is what was waited on.
    asked_about: Kept[tuple[str, object]] = Kept()

    Scenario() \
        .given(
            collaborators := against(
                _connections_answering_once_then_refusing(asked_about, _TheDatabaseWasReached()),
                a_read_tier_that_must_not_be_reached(),
                _a_write_tier_that_must_not_be_reached(),
                None,
                Holding(),
                settings=a_configuration(),
                vendors=Vendors.read(as_handed),
                models=_models_that_must_not_be_asked(),
                money=money_that_must_not_be_asked())
        ) \
        .when(
            attempting(lambda: collaborators.closing.write_postmortem(SOME_INCIDENT_ID))
        ) \
        .then(all_of(
            an_error_was_raised(_TheDatabaseWasReached),
            _the_place_asked_for_was(CHAT_RELAY, SOME_INCIDENT_ID, asked_about)
        ))


@pytest.mark.unit
def test_the_synopsis_sends_its_reader_to_the_incident_s_page_where_argus_is_reached() -> None:
    # The address and the incident are text alike, so a page's address put together
    # the wrong way round has the type of the right one - and every synopsis would
    # send its reader to a page that is not there.
    where_argus_is_reached = "https://argus.invalid"
    settings = replace(a_configuration(),
                       address=as_handed(ArgusAddressSettings)(
                           argus_base_url=where_argus_is_reached))

    Scenario() \
        .given(
            collaborators := against(connections_that_must_not_be_opened(),
                                     a_read_tier_that_must_not_be_reached(),
                                     _a_write_tier_that_must_not_be_reached(),
                                     None,
                                     Holding(),
                                     settings=settings,
                                     vendors=Vendors.read(as_handed),
                                     models=_models_that_must_not_be_asked(),
                                     money=money_that_must_not_be_asked())
        ) \
        .when(
            lambda: _the_synopsis_writer_asked_by(
                collaborators.closing.write_synopsis).address_of(SOME_INCIDENT_ID)
        ) \
        .then(
            the_answer_was(f"{where_argus_is_reached}/incidents/{SOME_INCIDENT_ID}")
        )


@pytest.mark.unit
@pytest.mark.parametrize("agent", ["investigate", "propose_fix", "write_postmortem",
                                   "write_synopsis"])
def test_every_agent_is_answered_by_the_provider_the_process_chose(agent: str) -> None:
    # Which provider answers is chosen once, where the process starts, and no
    # agent has a default of its own to fall back on - so an agent built
    # without it would not start, and one built with the grounding judge's
    # would be answered from an address nobody configured for it.
    Scenario() \
        .given(models := _models_building_a_client_each()) \
        .when(
            lambda: _what_answers(
                agent,
                against(connections_that_must_not_be_opened(),
                        a_read_tier_that_must_not_be_reached(),
                        _a_write_tier_that_must_not_be_reached(),
                        None,
                        Holding(),
                        settings=a_configuration(),
                        vendors=Vendors.read(as_handed),
                        models=models,
                        money=money_that_must_not_be_asked())
            )
        ) \
        .then(all_of(
            _asked_for_one_client(models.agents),
            _asked_for_no_client(models.grounding_judge)
        ))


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
                                     a_read_tier_that_must_not_be_reached(),
                                     _a_write_tier_that_must_not_be_reached(),
                                     None,
                                     Holding(),
                                     settings=a_configuration(),
                                     vendors=Vendors.read(as_handed),
                                     models=_models_that_must_not_be_asked(),
                                     money=money_that_must_not_be_asked())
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
            collaborators := against(connections_that_must_not_be_opened(),
                                     a_read_tier_that_must_not_be_reached(),
                                     _a_write_tier_that_must_not_be_reached(),
                                     None,
                                     holding,
                                     settings=a_configuration(),
                                     vendors=Vendors.read(as_handed),
                                     models=_models_that_must_not_be_asked(),
                                     money=money_that_must_not_be_asked())
        ) \
        .when(lambda: _the_action_held_while(collaborators, some_action_id, holding)) \
        .then(the_answer_was(some_action_id))


@pytest.mark.unit
def test_every_connection_this_process_opens_is_fenced_by_what_it_is_holding() -> None:
    # Both kinds, the checkpointer's as much as a node's: a pool opened for no
    # run hands out connections the database lets write whatever they like, so
    # what a lost run wrote through one would land. And each comes back as
    # itself, since the checkpointer's commits as it goes and a node's does not.
    some_database = as_handed(DatabaseSettings)()
    holding = Holding()

    Scenario() \
        .given(
            opens_the_record := _an_opener_like(open_pool, answering=sentinel.record),
            opens_the_checkpoints := _an_opener_like(open_checkpoint_pool,
                                                     answering=sentinel.checkpoints)
        ) \
        .when(
            lambda: _what_is_held_inside(the_pools_for(
                some_database, holding, pause=DONT_CARE_PAUSE,
                opens_the_record=opens_the_record, opens_the_checkpoints=opens_the_checkpoints
            ))
        ) \
        .then(all_of(
            the_answer_was(Pools(record=sentinel.record, checkpoints=sentinel.checkpoints)),
            _it_was_opened_once_over(opens_the_record, some_database, holding),
            _it_was_opened_once_over(opens_the_checkpoints, some_database, holding)
        ))


@pytest.mark.unit
@pytest.mark.parametrize("out_of_reach_for", ["the-record", "the-checkpoints"])
def test_a_database_out_of_reach_as_the_worker_starts_is_waited_for(out_of_reach_for: str) -> None:
    # Two pools, and an outage may begin between them. What waiting is, is
    # `apps.starting.database`'s.
    some_pause = 2.5
    waited = Kept[float]()
    opens_the_record = _an_opener_like(open_pool, answering=sentinel.record)
    opens_the_checkpoints = _an_opener_like(open_checkpoint_pool, answering=sentinel.checkpoints)
    late = opens_the_record if out_of_reach_for == "the-record" else opens_the_checkpoints

    Scenario() \
        .given(calling(lambda: _it_opens_after_failing_with(THE_DATABASE_OUT_OF_REACH, late))) \
        .when(
            lambda: _what_is_held_inside(the_pools_for(
                as_handed(DatabaseSettings)(), Holding(), pause=some_pause,
                opens_the_record=opens_the_record, opens_the_checkpoints=opens_the_checkpoints,
                sleep=waited.take
            ))
        ) \
        .then(all_of(
            the_answer_was(Pools(record=sentinel.record, checkpoints=sentinel.checkpoints)),
            these_were_collected(waited, [some_pause])
        ))


@pytest.mark.unit
def test_the_investigation_and_an_attempt_at_a_mitigation_publish_where_the_walk_does() -> None:
    # Handed to four parts of the walk, and the one publisher: an attempt bound to
    # one of its own, the Mitigator it watches the service with, or the
    # Investigator before either, could tell its part of the incident somewhere
    # the rest of the account is not.
    Scenario() \
        .given(no_connections := connections_that_must_not_be_opened()) \
        .when(lambda: against(no_connections,
                              a_read_tier_that_must_not_be_reached(),
                              _a_write_tier_that_must_not_be_reached(),
                              None,
                              Holding(),
                              settings=a_configuration(),
                              vendors=Vendors.read(as_handed),
                              models=_models_that_must_not_be_asked(),
                              money=money_that_must_not_be_asked())) \
        .then(_every_part_publishes_where_the_walk_does())


@pytest.mark.unit
def test_a_flag_the_walk_reverts_is_waited_for_as_long_as_the_deployment_says() -> None:
    # An arrival built without the deployment's own answer has the type of this one
    # and waits for nothing, so every verdict on a flag would be read off the minutes
    # its service still served the value Argus replaced.
    longer_than_this_case_runs = timedelta(minutes=2)
    settings = replace(a_configuration(), mitigation=as_handed(MitigationSettings)(
        mitigation_flag_in_force_after_seconds=longer_than_this_case_runs.total_seconds()
    ))

    Scenario() \
        .given(
            collaborators := against(connections_that_must_not_be_opened(),
                                     a_read_tier_that_must_not_be_reached(),
                                     _a_write_tier_that_must_not_be_reached(),
                                     None,
                                     Holding(),
                                     settings=settings,
                                     vendors=Vendors.read(as_handed),
                                     models=_models_that_must_not_be_asked(),
                                     money=money_that_must_not_be_asked())
        ) \
        .when(
            lambda: _the_mitigator_asked_by(_the_attempts_of(collaborators).take).arrivals(
                _a_flag_reverted(), None
            )()
        ) \
        .then(the_answer_was(Arrival.STILL_ARRIVING))


@pytest.mark.unit
def test_what_else_was_changed_during_a_wait_is_asked_of_the_tier_that_keeps_each_history(
) -> None:
    # Two reads bound as one at the root, so a history left out would type-check, and a
    # person's change in it would never be set beside Argus's.
    Scenario() \
        .given(
            read := _a_read_tier_answering_nothing_changed(),
            write := _a_write_tier_answering_nothing_changed(),
            collaborators := against(connections_that_must_not_be_opened(), read, write,
                                     None, Holding(), settings=a_configuration(),
                                     vendors=Vendors.read(as_handed),
                                     models=_models_that_must_not_be_asked(),
                                     money=money_that_must_not_be_asked())
        ) \
        .when(
            lambda: _what_the_mitigator_finds_changed(collaborators)
        ) \
        .then(all_of(
            _the_tier_was_asked_only(read, "get_change_events"),
            _the_tier_was_asked_only(write, "get_recent_flag_changes"),
            _the_flags_were_asked_for_of(write, SOME_SERVICE)
        ))


@pytest.mark.unit
def test_the_gate_asks_the_read_tier_whether_the_service_came_back() -> None:
    # Bound at the root to the reads a change is judged by afterwards. Answered from
    # nothing, every incident would read as going on and an over one be acted on.
    read = _a_read_tier_answering_nothing_changed()
    read.get_metrics_summary.return_value = MetricsRead(window=SOME_WINDOW, buckets=[])
    an_alert = Alert(service=SOME_SERVICE, alert_name="KukiIsHigh", rule="kuki-rule",
                     claim=AlarmClaim.A_SERIES_CONDITION)

    Scenario() \
        .given(
            collaborators := against(connections_that_must_not_be_opened(), read,
                                     _a_write_tier_that_must_not_be_reached(), None, Holding(),
                                     settings=a_configuration(),
                                     vendors=Vendors.read(as_handed),
                                     models=_models_that_must_not_be_asked(),
                                     money=money_that_must_not_be_asked())
        ) \
        .when(lambda: (
            collaborators.mitigation.has_come_back(an_alert, EstablishedOnset(
                minute=SOME_WINDOW.start, how_known=HowTheMinuteIsKnown.MEASURED
            )),
            read.get_metrics_summary.call_args
        )) \
        .then(the_answer_was((False, call(service=SOME_SERVICE, rule="kuki-rule"))))


@pytest.mark.unit
def test_the_walk_asks_the_read_tier_what_scales_the_service() -> None:
    # Answered from nothing, every scale-out would look to have room.
    read = create_autospec(ReadTier, instance=True)
    some_scaling = ServiceScaling(replicas_wanted=5, ceiling=5)
    read.get_service_scaling.return_value = some_scaling

    Scenario() \
        .given(
            collaborators := against(connections_that_must_not_be_opened(), read,
                                     _a_write_tier_that_must_not_be_reached(), None, Holding(),
                                     settings=a_configuration(),
                                     vendors=Vendors.read(as_handed),
                                     models=_models_that_must_not_be_asked(),
                                     money=money_that_must_not_be_asked())
        ) \
        .when(lambda: (
            collaborators.mitigation.what_scales(SOME_SERVICE),
            read.get_service_scaling.call_args
        )) \
        .then(the_answer_was((some_scaling, call(SOME_SERVICE))))


@pytest.mark.unit
def test_how_late_the_metrics_are_reported_is_one_figure_to_the_wait_and_the_write_up() -> None:
    # Declared once, beside the windows, and handed to two parts as a number that any
    # other number would pass for. A wait handed a shorter one ends before the minute
    # that decides it can be read, and a right action is put back.
    some_minutes_late = 7
    settings = replace(a_configuration(), windows=as_handed(EvidenceWindows)(
        metrics_reporting_lag_minutes=some_minutes_late
    ))

    Scenario() \
        .given(
            collaborators := against(connections_that_must_not_be_opened(),
                                     a_read_tier_that_must_not_be_reached(),
                                     _a_write_tier_that_must_not_be_reached(),
                                     None,
                                     Holding(),
                                     settings=settings,
                                     vendors=Vendors.read(as_handed),
                                     models=_models_that_must_not_be_asked(),
                                     money=money_that_must_not_be_asked())
        ) \
        .when(lambda: {
            "the wait": _the_mitigator_asked_by(
                _the_attempts_of(collaborators).take).metrics_reporting_lag_minutes,
            "the write-up": _the_postmortem_writer_asked_by(
                collaborators.closing.write_postmortem).sources.metrics_reporting_lag_minutes
        }) \
        .then(
            the_answer_was({"the wait": some_minutes_late, "the write-up": some_minutes_late})
        )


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
    as_read = a_configuration()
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
    as_read = a_configuration()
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
    settings = a_configuration()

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


@contextmanager
def _the_sources_of_a_worker_over(connections: Connections,
                                  holding: Holding) -> Generator[Sources]:
    """What a write-up asks, as the worker assembles it over `connections`, with every
    source at an address nobody can dial and a credential only where one is needed to
    be asked at all. Of use within the block, as the worker's own sources of money are."""
    vendors = replace(
        Vendors.read(as_handed),
        oncall=as_handed(OnCallSettings)(pagerduty_api_key="dont-care-key",
                                         pagerduty_base_url=AN_ADDRESS_NOBODY_CAN_DIAL),
        rates=as_handed(FrankfurterSettings)(exchange_rate_base_url=AN_ADDRESS_NOBODY_CAN_DIAL)
    )
    settings = a_configuration()

    with the_money_for(vendors, settings.costs) as money:
        collaborators = against(connections,
                                a_read_tier_that_must_not_be_reached(),
                                _a_write_tier_that_must_not_be_reached(),
                                None,
                                holding,
                                settings=settings,
                                vendors=vendors,
                                models=_models_that_must_not_be_asked(),
                                money=money)

        yield _the_postmortem_writer_asked_by(collaborators.closing.write_postmortem).sources


def _asked_while_holding(sources: Sources,
                         asking: Callable[[Sources], object],
                         holding: Holding) -> object:
    with holding.of(SOME_FENCE, incident_id=SOME_INCIDENT_ID):
        return asking(sources)


def _the_action_held_while(collaborators: Collaborators,
                           action_id: str,
                           holding: Holding) -> str | None:
    """Which action the process holds while the walk acts for `action_id`."""
    with _the_attempts_of(collaborators).acting_for(action_id):
        return holding.current_action()


def _what_each_is_told_while_holding(collaborators: Collaborators,
                                     holding: Holding,
                                     *, last_try: bool) -> dict[str, bool]:
    """Whether the walk's steps and each writer take the run the process holds
    for its last try."""
    postmortem = _the_postmortem_writer_asked_by(collaborators.closing.write_postmortem)
    synopsis = _the_synopsis_writer_asked_by(collaborators.closing.write_synopsis)

    with holding.of(SOME_FENCE, incident_id=SOME_INCIDENT_ID, last_try=last_try):
        return {"the walk's own steps": collaborators.walk.last_try(),
                "the postmortem's writer": postmortem.last_try(),
                "the synopsis's writer": synopsis.last_try()}


def _the_attempts_of(collaborators: Collaborators) -> Attempts:
    """The Mitigator's attempts the walk was assembled with, as the root built
    them - the walk names only the port."""
    return cast(Attempts, collaborators.mitigation.attempts)


def _what_the_mitigator_finds_changed(collaborators: Collaborators) -> None:
    """What the Mitigator, as assembled, reads of what somebody else changed."""
    mitigator = _the_mitigator_asked_by(_the_attempts_of(collaborators).take)
    mitigator.what_else_changed(SOME_SERVICE, since=SOME_WINDOW.start)


def _a_flag_reverted() -> RevertFeatureFlag:
    """An action of the one kind whose service may hold what it changes."""
    dont_care_flag = "kuki-flag"

    return RevertFeatureFlag(
        flag=dont_care_flag,
        enabled=False,
        undo_descriptor=FlagUndo(flag=dont_care_flag, was_enabled=True)
    )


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


def _it_is_the_very(expected: object) -> Assertion[object]:
    """Asserts that what came back is `expected` itself, and not one equal to it."""
    def assertion(answered: object) -> bool:
        if answered is not expected:
            raise AssertionError(f"Expected the very [{expected}], got [{answered}].")

        return True

    return assertion


def _what_is_held_inside(held: AbstractContextManager[Any]) -> Any:
    with held as inside:
        return inside


def _an_opener_like(opener: Callable[..., object], *, answering: object) -> Any:
    """Opens `answering` as `opener` would open a pool, with no database."""
    opening = create_autospec(opener)
    opening.return_value = nullcontext(answering)

    return opening


def _it_opens_after_failing_with(failure: Exception, opener: Any) -> None:
    """Has `opener` fail with `failure` once, and then open what it opened."""
    opener.side_effect = [failure, opener.return_value]


def _it_was_opened_once_over(opener: Any, database: DatabaseSettings,
                             holding: Holding) -> Assertion[object]:
    def assertion(_: object) -> bool:
        wanted = [call(database, holding=holding)]

        if opener.call_args_list != wanted:
            raise AssertionError(
                f"Expected the pool to be opened with {wanted}, got {opener.call_args_list}"
            )

        return True

    return assertion


def _a_write_tier_that_must_not_be_reached() -> WriteTier:
    """The write tier, every question to which fails, for the read tier's
    reason."""
    tier: WriteTier = a_tier_refusing_every_question(WriteTier)

    return tier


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
    investigator.reads.changes(SOME_SERVICE, SOME_WINDOW)


def _the_flags_were_asked_for(write: Any, service: str, since: datetime) -> Assertion[None]:
    """Whose flags, and from when: the window's start, and never its end, which would be
    a history of nothing."""
    def assertion(dont_care_read: None) -> bool:
        asked = write.get_recent_flag_changes.call_args_list

        if asked != [call(service, since)]:
            raise AssertionError(f"Expected the flag history asked once for [{service}] since "
                                 f"[{since}], and it was asked {asked}.")

        return True

    return assertion


def _the_flags_were_asked_for_of(write: Any, service: str) -> Assertion[object]:
    def assertion(dont_care_history: object) -> bool:
        asked = [each.kwargs.get("service")
                 for each in write.get_recent_flag_changes.call_args_list]

        if asked != [service]:
            raise AssertionError(f"Expected the flag history asked once, of [{service}], and it "
                                 f"was asked of {asked}.")

        return True

    return assertion


def _the_tier_was_asked_only(tier: Any, history: str) -> Assertion[None]:
    """That `history` was the one question the tier was asked, and asked once."""
    def assertion(dont_care_read: None) -> bool:
        asked = [name for name, dont_care_args, dont_care_keywords in tier.method_calls]

        if asked != [history]:
            raise AssertionError(
                f"Expected the tier to be asked for [{history}] alone, got {asked}.")

        return True

    return assertion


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


def _connections_answering_once_then_refusing(asked_about: Kept[tuple[str, object]],
                                              refusal: Exception) -> Connections:
    """A record whose every reader is where the incident's first line is, on the
    first connection opened, keeping each statement on it with what it asks about -
    and `refusal` from every connection after."""
    dont_care_where = 1
    cursor: MagicMock = create_autospec(psycopg.Cursor, instance=True)
    cursor.__enter__.return_value = cursor
    cursor.execute.side_effect = lambda statement, asked: asked_about.take((statement, asked[0]))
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


def _a_record_filing_calls_into(filed: Kept[tuple[str, str, str]]) -> Connections:
    """A record keeping whose, of which kind and of what each call filed in it is."""
    def keep(row: Any) -> None:
        dont_care_id, incident_id, call_type, target, *dont_care_rest = row
        filed.take((incident_id, str(call_type), target))

    return _a_record_answering(keep)


def _a_record_answering(filing: Callable[[Any], None]) -> Connections:
    """A record that hands each call filed in it to `filing`, links the incident to the
    one page, and holds nothing else."""
    cursor: MagicMock = create_autospec(psycopg.Cursor, instance=True)
    cursor.__enter__.return_value = cursor

    def execute(statement: str, asked: Any) -> None:
        if "INTO replay_log" in statement:
            filing(asked)

        cursor.fetchall.return_value = (
            [(SOME_PLATFORM_INCIDENT,)] if "FROM incident_reference" in statement else [])

    cursor.execute.side_effect = execute
    connection: MagicMock = create_autospec(psycopg.Connection, instance=True)
    connection.cursor.return_value = cursor

    @contextmanager
    def connections() -> Generator[psycopg.Connection]:
        yield connection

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


def _every_agent_s_recorder_is_the_same() -> Assertion[Collaborators]:
    """The recorder each agent was built with, by identity: two recorders built
    alike are still two."""
    def assertion(collaborators: Collaborators) -> bool:
        recorders = {
            "the Investigator": _the_investigator_asked_by(
                collaborators.investigation.investigate).recorder,
            "Code-Fix": _the_code_fix_asked_by(collaborators.fix.propose_fix).recorder,
            "the postmortem's writer": _the_postmortem_writer_asked_by(
                collaborators.closing.write_postmortem).recorder,
            "the synopsis's writer": _the_synopsis_writer_asked_by(
                collaborators.closing.write_synopsis).recorder
        }

        if len({id(recorder) for recorder in recorders.values()}) != 1:
            raise AssertionError(
                f"Expected every agent built with the one recorder, and they were built with "
                f"{recorders}.")

        return True

    return assertion


def _the_place_asked_for_was(reader: str, incident_id: str,
                             asked_about: Kept[tuple[str, object]]) -> Assertion[object]:
    """That `reader`'s place was asked for, and where the incident's first line
    is, whichever was asked first."""
    def assertion(_: object) -> bool:
        places = {asked for statement, asked in asked_about.taken
                  if THE_READERS_PLACES in statement}
        first_lines = {asked for statement, asked in asked_about.taken
                       if THE_READERS_PLACES not in statement}

        if (places, first_lines) != ({reader}, {incident_id}):
            raise AssertionError(
                f"Expected the place of [{reader}] asked for beside the first line of the "
                f"incident [{incident_id}] before the incident was read, and what was asked "
                f"for was the place of {places} and the first line of {first_lines}.")

        return True

    return assertion


def _the_client_the_postmortem_is_written_by(collaborators: Collaborators) -> LLMClient:
    """The client one incident's postmortem is written by, built as the writer
    builds it: a model asked without its brief answers in the same shape as one
    asked with it, so what the client is asked for under is all there is to see."""
    writer = _the_postmortem_writer_asked_by(collaborators.closing.write_postmortem)

    return writer.client_for(_receipts_nobody_reads())


def _the_client_the_synopsis_is_written_by(collaborators: Collaborators) -> LLMClient:
    """The client one incident's synopsis is written by, built as the writer builds
    it."""
    writer = _the_synopsis_writer_asked_by(collaborators.closing.write_synopsis)

    return writer.client_for(_receipts_nobody_reads())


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


def _the_client_judging_what_is_written_by(writer: str,
                                           collaborators: Collaborators) -> LLMClient:
    """The client the grounding judge of `writer`, a field of the closing's record,
    reads one incident with, built as the writer builds it."""
    the_writer_of: dict[str, Callable[[object], PostmortemWriter | SynopsisWriter]] = {
        "write_postmortem": _the_postmortem_writer_asked_by,
        "write_synopsis": _the_synopsis_writer_asked_by
    }
    asking = getattr(collaborators.closing, writer)

    return the_writer_of[writer](asking).judge_for(_receipts_nobody_reads())


def _the_judge_of_code_fix_s_explanation(collaborators: Collaborators) -> object:
    """The judge of one incident's explanation, built as Code-Fix builds it: over a
    conversation of its own, whose client is built with it."""
    code_fix = _the_code_fix_asked_by(collaborators.fix.propose_fix)

    return code_fix.judge(SOME_INCIDENT_ID, create_autospec(Recorder, instance=True))


def _what_answers(agent: str, collaborators: Collaborators) -> object:
    """What `agent` asks its model through for one incident, built as the agent
    builds it.

    The two agents with a loop are built with a factory of conversations, whose
    client is built with each; the two writers with a factory of clients itself.
    """
    def a_conversation_from(conversations: Conversations) -> object:
        return conversations(SOME_INCIDENT_ID, create_autospec(Recorder, instance=True),
                             policy=ModelPolicy(model="dont-care-model"))

    what_answers: dict[str, Callable[[], object]] = {
        "investigate": lambda: a_conversation_from(_the_investigator_asked_by(
            collaborators.investigation.investigate).conversations),
        "propose_fix": lambda: a_conversation_from(_the_code_fix_asked_by(
            collaborators.fix.propose_fix).conversations),
        "write_postmortem": lambda: _the_client_the_postmortem_is_written_by(collaborators),
        "write_synopsis": lambda: _the_client_the_synopsis_is_written_by(collaborators)
    }

    return what_answers[agent]()


def _receipts_nobody_reads() -> Replay:
    """What one incident's client files its receipts through."""
    return Replay(SOME_INCIDENT_ID, create_autospec(Recorder, instance=True))


def _models_building_a_client_each() -> Models:
    """The agents' provider and the grounding judge's, each building whatever client
    it is asked for and keeping what it was asked for it under."""
    return Models(agents=create_autospec(ModelProvider, instance=True),
                  grounding_judge=create_autospec(ModelProvider, instance=True))


def _asked_for_one_client_under(policy: ModelPolicy,
                                provider: ModelProvider) -> Assertion[object]:
    """That `provider` was asked for one client, under `policy`."""
    def assertion(dont_care_built: object) -> bool:
        asked = _the_clients_asked_of(provider)

        if asked != [call(policy)]:
            raise AssertionError(
                f"Expected the provider asked for one client, under [{policy}], got {asked}.")

        return True

    return assertion


def _asked_for_one_client(provider: ModelProvider) -> Assertion[object]:
    """That `provider` was asked for one client, whatever it was asked under."""
    def assertion(dont_care_built: object) -> bool:
        asked = _the_clients_asked_of(provider)

        if len(asked) != 1:
            raise AssertionError(f"Expected the provider asked for one client, got {asked}.")

        return True

    return assertion


def _asked_for_no_client(provider: ModelProvider) -> Assertion[object]:
    """That `provider`, the one the case is not about, was asked for none."""
    def assertion(dont_care_built: object) -> bool:
        asked = _the_clients_asked_of(provider)

        if asked:
            raise AssertionError(f"Expected the other provider asked for no client, got {asked}.")

        return True

    return assertion


def _the_clients_asked_of(provider: ModelProvider) -> Any:
    """Each call that asked `provider` for a client, in order."""
    return cast(MagicMock, provider).client.call_args_list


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
