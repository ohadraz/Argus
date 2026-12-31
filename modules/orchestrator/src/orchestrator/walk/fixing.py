"""Looking for a permanent fix, once mitigation has done what it can."""

from __future__ import annotations

import logging
from collections.abc import Callable
from dataclasses import dataclass, replace
from functools import partial
from typing import Final, assert_never

from core import Now, said_in_its_words, utc_now
from evidence_contract import ChangeKind
from fix_contract import (
    Declined,
    FixOutcome,
    NoRepository,
    NotAnswered,
    NotTaken,
    OpenedPullRequest,
    ProposedFix,
    RevisionThatRan,
    Stopped,
)
from incident_events import FixAttempted, Narrator, Publisher
from incident_record import IsStillWanted

from orchestrator.later_tries import A_LATER_TRY_MAY_PASS
from orchestrator.walk.deltas import Narration, StateDelta
from orchestrator.walk.ports import (
    ClaimFixFor,
    FixClaimedIn,
    LeadsOf,
    ProposeFix,
    WhatArgusDidIn,
)
from orchestrator.walk.routes import POSTMORTEM_ROUTE
from orchestrator.walk.state import IncidentState, NoMitigationForTheMode

logger = logging.getLogger(__name__)

# Why a fix that was written is not kept, on the event and on the move alike.
_HELPS_ONLY_WITH_CODE_OUTSIDE: Final = ("the fix Code-Fix wrote helps only once code outside "
                                        "the repository changes as well")


@dataclass(frozen=True, kw_only=True)
class _Account:
    """What this step has to say of itself, each ending naming only what is its own:
    the rest is a fix nobody found, wrote or read any code for.

    `detail` is what the event carries and `reason` what the move does, because the
    two are read after different words: "Could not propose a fix" is the event's
    own sentence, and handed the move's reason as well it read "Could not propose a
    fix - the fix could not be proposed: ...". So the event is handed what its
    sentence leaves out, and the move the whole of why.

    `read` is what Code-Fix answered, where it answered at all. `unproposed` is a fix
    written and proposed nowhere, and `branch_written` the branch it is on - `None`
    where it is on none.
    """

    outcome: FixOutcome
    action: str
    detail: str
    reason: str
    found: bool = False
    proposal: OpenedPullRequest | None = None
    read: ProposedFix | None = None
    unproposed: bool = False
    branch_written: str | None = None


def codefix_node(state: IncidentState,
                 propose_fix: ProposeFix,
                 publisher: Publisher,
                 still_wanted: IsStillWanted,
                 leads_of: LeadsOf,
                 what_argus_did: WhatArgusDidIn,
                 claimed_fix: FixClaimedIn,
                 claim_fix: ClaimFixFor,
                 last_try: Callable[[], bool],
                 now: Now = utc_now) -> StateDelta:
    """Looks for a permanent fix, once mitigation has done what it can (spec §7.4).

    What the agent answered is what this reports, and where the proposal can be
    read is the whole of the report: this is the one step in the walk that ends
    with somebody else's turn, and a line describing a fix without saying where
    it is would leave everyone hunting for a branch.

    The agent is asked even when the walk concluded nothing, about nothing.
    "I looked and found no fix" and "nobody looked" reach the same human and
    only one of them would be true. The one candidate it is not asked about is
    one the gate ruled another company's fault (`NoMitigationForTheMode`, naming
    it as `somebody_elses_fault_for`):
    there "nobody looked" is the finding, and the gate's refusal line says it.

    More than a fix or none (`FixOutcome`), because a proposal that could not be *made*
    is a different thing from one that was not warranted - and the difference
    matters to whoever reads it: "no fix was found" is a verdict on the code,
    where "the repository refused" is something somebody can go and repair
    before asking again.

    A service Argus was given no repository for is different again: nobody looked, and
    what there is to do is declare the repository.

    **It publishes its own account, rather than only narrating.** Every other
    node moves the incident, so the status it implies is written and the
    narration goes with it. This one usually does not: an incident that
    arrived here `mitigated` leaves `mitigated` whatever the agent found, so
    the narration handed up is discarded unwritten (see `narrating.with_status`)
    and the only step that ends with somebody else's turn would leave no trace
    at all. It did, and finding out why took the checkpoint tables.

    A fix stopped because the incident is no longer wanted is none of
    these. Nothing is said and nothing is reported found: an attempt announced
    for work somebody asked to stop is an account of nothing, and `fix_found`
    would route an incident nobody wants onwards. The empty delta leaves the
    walk's own check to route out.

    `leads_of` is bound to this incident for the reason `still_wanted` is: the
    agent asks without knowing which incident it is fixing. What it is told
    carries the standing the investigation gave each lead, read back from the
    record, and a lead written since the investigation answered as unweighed.

    `what_argus_did` is read once, before the agent is asked: every action is
    settled by the time a fix is looked for, so nothing it answers changes
    while the fix is worked out. Off the record rather than the state, because the
    record is what says whether each change still stands.

    `claimed_fix` and `claim_fix` are the incident's fix claim, bound to this
    incident for `still_wanted`'s reason, and the claim dated by `now`. The
    agent claims a fix before writing any of it, and a step run again - the
    interrupted step's lines taken back like any step's - pushes the claim
    rather than asking the model for another patch.

    `last_try` is asked once the agent is stopped by what a later try may get
    past: a model or a database out of reach for now, or a row a newer Argus
    wrote. On the run's last try the step says the fix could not be proposed and
    the walk goes on, since no later try is coming. The incident is then written
    up, except where the row is one of what Argus did: the next step reads the
    same rows, and the run fails there. On any other try it raises, and the run
    is tried again from this step, the model asked afresh unless a fix was
    already claimed.
    """
    narrator = Narrator(state.incident_id, publisher)

    if (state.cursor.hypothesis is not None
            and isinstance(state.ending, NoMitigationForTheMode)
            and state.ending.somebody_elses_fault_for == state.cursor.hypothesis.id):
        # Nobody looked, and on purpose: the gate ruled this candidate's fault
        # another company's, and its refusal's line already says so, whom to
        # ask, and that no code fix is looked for. That line is this step's
        # account - announcing an attempt here would say one that never was.
        # Still no fix, though, so the incident is handed over as any walk
        # with none to propose is, and the move says why.
        return StateDelta(fix_found=False,
                          narration=Narration(action="no code fix looked for"))

    try:
        answer = propose_fix(
            state.cursor.hypothesis,
            state.incident_id,
            service=state.alert.service,
            still_wanted=partial(still_wanted, state.incident_id),
            leads=partial(leads_of, state.incident_id),
            done=what_argus_did(state.incident_id),
            deployed=_what_was_running(state),
            claimed=partial(claimed_fix, state.incident_id),
            claim=lambda fix: claim_fix(state.incident_id, fix, at=now())
        )
    except Exception as error:
        # Caught deliberately, and caught broadly. What opens a pull request is
        # a tool on another process, so what arrives here is whatever the
        # transport raised - and an incident that failed at this step would
        # never reach the human it was on its way to, taking everything the
        # investigation learned with it. A bad afternoon, not a lost incident.
        #
        # Swallowed from the walk, not from the reader: what stopped it is the
        # whole value of this branch, and the one outcome somebody can act on
        # before asking again.
        #
        # Except what a later try may get past: a model or a database out of
        # reach for now, and a row a newer Argus wrote - the claim of a fix, or
        # what was done - which a worker of that release can read. Said as a fix
        # that could not be proposed, it never would be. Not on the run's last
        # try, which has nothing to wait for: raised there, any of them would
        # cost the incident its write-up as well as its fix.
        if isinstance(error, A_LATER_TRY_MAY_PASS) and not last_try():
            raise

        logger.warning("fix could not be proposed", exc_info=True)

        return _said(narrator, _the_account_of_a_failure(error))

    if isinstance(answer, Stopped):
        # Logged by the agent where it stopped, which is the one place that
        # knows whether it was between turns or before the write.
        return StateDelta()

    if isinstance(answer, NotTaken):
        # A claim a later try may get past refused nothing: a database away for a
        # moment, or a claim a newer Argus wrote. It is raised for the reason the
        # broad clause above raises any other such failure.
        if isinstance(answer.failure, A_LATER_TRY_MAY_PASS) and not last_try():
            raise answer.failure

        logger.warning("fix could not be proposed", exc_info=answer.failure)

    return _said(narrator, _the_account_of(answer, state.alert.service))


def _the_account_of(answer: ProposedFix | NoRepository | NotAnswered | Declined | NotTaken,
                    service: str) -> _Account:
    """What this step says of what Code-Fix answered, asked about `service`: every
    answer but a fix stopped, of which nothing is said."""
    match answer:
        case NoRepository():
            # Nobody was asked anything, so nothing is said of the code and nothing
            # of a repository that refused. The event names the service, which is
            # what somebody has to declare a repository for, and the move says why.
            return _Account(
                outcome=FixOutcome.NO_REPOSITORY,
                action="no code fix looked for",
                detail=service,
                reason=answer.because
            )
        case NotAnswered():
            # Says nothing about the service. The agent read until its turns ran
            # out - a bound that was too small, or a cause too wide to narrow from
            # - and reporting that as "no fix was found" would be a verdict on code
            # nobody finished looking at.
            return _Account(
                outcome=FixOutcome.NOT_ANSWERED,
                action="no code-level fix was proposed",
                detail=answer.because,
                reason=_led_into("the agent did not finish looking", answer.because)
            )
        case Declined():
            # Neither an outage to repair nor a budget to widen. With no reason
            # after it: a refusal comes with none, and the sentence that it
            # declined is the whole of what there is to say.
            return _Account(
                outcome=FixOutcome.DECLINED,
                action="no code-level fix was proposed",
                detail="",
                reason="the model declined to write one"
            )
        case NotTaken():
            # Not possible, as any refusal is, and with what came before the
            # refusal kept: what Code-Fix said of the code, and the branch the fix
            # sits on where that write landed.
            return replace(_the_account_of_a_failure(answer.failure),
                           read=answer.reading,
                           unproposed=True,
                           branch_written=answer.branch)
        case ProposedFix(needs_code_outside=True):
            # Written and not kept. Not "no fix found": the model found one and
            # said what else it needs, and that is what the explanation carries.
            return _Account(
                outcome=FixOutcome.NOT_OPENED,
                action="a code-level fix was written and not kept",
                detail=_HELPS_ONLY_WITH_CODE_OUTSIDE,
                reason=_HELPS_ONLY_WITH_CODE_OUTSIDE,
                read=answer
            )
        case ProposedFix(pull_request=OpenedPullRequest() as opened):
            where = f"a draft pull request is open at {opened.url}"
            return _Account(
                found=True,
                outcome=FixOutcome.PROPOSED,
                proposal=opened,
                action="a code-level fix was proposed",
                detail=where,
                reason=where,
                read=answer
            )
        case ProposedFix():
            # The reason alone. The move it explains is the hand-over, and every
            # place that reads it - the move's line, the postmortem's "Ended by" -
            # has said a person has it before the reason starts.
            return _Account(
                outcome=FixOutcome.NOT_WARRANTED,
                action="no code-level fix found",
                detail="no code-level fix found",
                reason="no code-level fix found",
                read=answer
            )
        case _:
            assert_never(answer)


def _the_account_of_a_failure(failure: Exception) -> _Account:
    """What this step says where `failure` stopped a fix from being proposed, in the
    failure's own words: the one outcome somebody can act on before asking again."""
    return _Account(
        outcome=FixOutcome.NOT_POSSIBLE,
        action="no code-level fix could be proposed",
        detail=said_in_its_words(failure),
        reason=_led_into("the fix could not be proposed", said_in_its_words(failure))
    )


def _what_was_running(state: IncidentState) -> RevisionThatRan | None:
    """The revision that was running when the alert fired: the newest deploy
    the alert came after, with the repository it was deployed from, or `None` where
    none is known.

    Bounded by the alert rather than by the onset. A deploy that stopped a
    series' rows lands after the last row, so the onset would name the
    revision before it; and anything deployed since the alert - a rollback of
    Argus's own among them - is not what the incident is about.

    `None` where the alert dated nothing, as well as where no deploy was read:
    with no instant to bound it, the newest deploy could be the walk's own
    rollback, and Code-Fix would be told something about a revision that
    never caused anything.
    """
    fired_at = state.alert.started_at

    if fired_at is None or not state.evidence.deployments:
        return None

    before = [deploy for deploy in state.evidence.deployments
              if deploy.kind is ChangeKind.DEPLOY and deploy.occurred_at <= fired_at]

    if not before:
        return None

    newest = max(before, key=lambda deploy: deploy.occurred_at)

    return RevisionThatRan(
        revision=newest.reference,
        repository=(newest.revision_source.repository
                    if newest.revision_source is not None else None)
    )


def _said(narrator: Narrator, account: _Account) -> StateDelta:
    """The one account of this step, published and handed up in one place -
    with what Code-Fix answered, where it answered at all: what it said of the
    code, the branch it read, and whether that held what ran. Taken off the
    answer whole, so the three cannot come from two different answers.

    Both, rather than either. The narration is what a transition would say if
    this step moved the incident, and on the road here from a refuted walk it
    does; the event is what says so when it does not. Written once so the two
    cannot disagree about what happened - which is the failure that would be
    hardest to see, because each would look right on its own.
    """
    read, proposal = account.read, account.proposal

    narrator.say(FixAttempted, incident_id=narrator.incident_id,
                 outcome=account.outcome, pull_request=proposal, detail=account.detail,
                 explanation=read.explanation if read is not None else None,
                 branch_read=read.branch_read if read is not None else None,
                 holds_what_ran=read.holds_what_ran if read is not None else None,
                 as_it_ran=read.as_it_ran if read is not None else [],
                 uses_outside=read.uses_outside if read is not None else [],
                 unproposed=account.unproposed, branch_written=account.branch_written)
    logger.info("fix attempted", extra={
        "outcome": account.outcome, "pull_request": proposal.url if proposal is not None else None
    })

    return StateDelta(
        fix_found=account.found,
        narration=Narration(action=account.action, detail=account.reason)
    )


def _led_into(lead_in: str, failure: str) -> str:
    """The move's reason where a failure stopped the fix: what happened, and the
    failure's own words where it had any."""
    return f"{lead_in}: {failure}" if failure else lead_in


def route_after_codefix(state: IncidentState) -> str:
    """Wherever it came from and however it went, the incident gets written up.

    One route, because there is one destination. This branched on `resolved`
    against everything else and both arms reached the postmortem anyway - a
    distinction the graph could not act on, and since a mitigation stopped
    being called resolved, one nothing sets either. How the incident ended is
    the status's to say; where it goes next was never in doubt.
    """
    return POSTMORTEM_ROUTE
