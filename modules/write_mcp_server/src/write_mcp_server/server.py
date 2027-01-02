"""`argus-write-mcp` - the tools that change state (spec §12.1, §13).

A separate process from `argus-read-mcp`, not a separate module inside it. The
split is what makes "read-only" a property of a running process: the read server
holds no credential that could authorize a change, so a compromised or confused
caller cannot mutate anything through it, whatever tools it believes it has.

Every tool here that touches the running service performs a **generic
mitigation** (§13) - one of the closed, pre-authorised set Argus may take
unasked. The rest write to a branch nothing is running, which is how a proposed
fix reaches a human without reaching production. What has no function on this
server at all is anything that would deploy: merging a pull request, applying
infrastructure. That is tier enforcement by absence rather than by a check some
future caller could skip.

Built rather than declared, for the reason the read server is: the process that
reads configuration is the process that starts, and a server assembled at import
would have bound its credentials before anything could say which deployment it
was in. The process that serves it - its telemetry, its holds, its adapters - is
`apps.write_mcp`.
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import Final

from cache_store import CacheStore
from code_host import BranchNotWritten, CodeHostWrites, PullRequestNotOpened
from core import Moment
from deployment_platform import DeploymentPlatformWrites
from evidence_contract import RecordedFlagChange
from fix_contract import OpenedPullRequest
from flag_provider import FlagProviderUnavailable, FlagProviderWrites
from mcp_transport import WriteMcpEndpoint
from mitigation_contract import (
    ACCELERATOR_PINS,
    AUTOSCALER_PINS,
    ROLLBACKS,
    SCALE_OUTS,
    WRITE_TIER_CONTRACT,
    CacheEntriesDiscarded,
    ChangeFound,
    FlagUndo,
    Made,
    NotMade,
    Planned,
    RestartedService,
)
from target_repository import NoRepositoryDeclared, RepositoryOf, the_repository_holding

from write_mcp_server import discarding, flag_state, restarting
from write_mcp_server.changing import (
    refuse_a_table_not_served,
    serve_a_change_told_by_its_mark,
    serve_a_change_told_by_the_account,
)
from write_mcp_server.fencing import FencedMCPServer, HoldForAChange

# The failures this tier's tools raise on purpose, each in words written for
# whoever reads them, and so said without their type: a provider that would
# not answer, a fix the code host would not take, and one for a service this tier
# was given no repository for. Anything else a tool
# raises is a failure nobody foresaw, and is said with its type beside it.
_ANTICIPATED: Final[tuple[type[Exception], ...]] = (
    FlagProviderUnavailable,
    BranchNotWritten,
    PullRequestNotOpened,
    NoRepositoryDeclared
)


def build_server(endpoint: WriteMcpEndpoint,
                 flags: FlagProviderWrites,
                 code: CodeHostWrites,
                 repository_of: RepositoryOf,
                 platform: DeploymentPlatformWrites,
                 store: CacheStore,
                 hold_for_a_change: HoldForAChange,
                 *,
                 told: Mapping[str, str]) -> FencedMCPServer:
    """Registers the write tools against one deployment's configuration.

    Four ports. The discard speaks to the store a service keeps its derived
    copies in, the code tools to the code host, the flag tools to the flag
    provider, and the restart, the rollback, the scale-out, the autoscaler pin
    and the pin to a card all to the deployment platform - and each is handed
    its port rather than its settings: where each is, under what credential and
    by which routes is its adapter's, built once by the process's root
    (`apps.write_mcp`). Every credential named belongs to this tier, and none of
    them belongs in another's calls. What keeps the *tiers* apart is what each
    server is handed - the read server gets its reads ports, and no settings
    with a field any of these could arrive in - not a check made here.

    A fix is written for a service, and `repository_of` says which repository
    holds it, from what this tier's own root declared: a caller names what its
    incident is on, and never where to push. Where that is none, the write is
    refused.

    `told` is what this process was told of what it shares with the others, which
    the server says to whoever asks.

    The tool bodies stay registration only. The behaviour of every change to the
    deployment platform that leaves something to put back lives behind its port,
    and the rest - with the seams a decorated function cannot carry - in a
    module per route beside this one.

    The five tools of each of those platform changes are not written here. They
    are registered from the kind's row of `mitigation_contract`'s table and the
    port's member that makes it (`changing`), so a tool's name is found by the
    row that says it. A flag's are written by hand: each takes something the
    others do not, and its put-back is a plan and a write rather than a tool.
    Every change the table names has to be served as its row says, the flag's
    included, or the server is not built.

    Every tool that changes something is registered as a change, and made only
    for the claim that holds the run it is for - asked of `hold_for_a_change`
    (`fencing`). The reads are not: a stale walk reading the provider's
    history, asking whose a change in it was, planning a change, or asking what
    became of one, gets nothing wrong.

    A walk resumed after its worker died asks two reads per kind of change
    that leaves something to put back: whether a claim's change was made -
    each kind's write rule on the claim's plan, with the write left out, so it
    refuses where the write would - and whether a performed change is still as
    Argus left it. Each takes only what the row recorded, and the claim the
    call's `_meta` names goes to every one whose compare reads a claim's mark,
    read off `Context` as a marked change's is. Where the call names none, the
    platform is not asked: the claim is the whole of whose a mark is, so the
    read of whether a change was made is refused, and the read of whether it
    still stands answers that nobody can say (`refusing`).

    Every change that leaves something to put back is planned first, by a read
    of its own: the plan works out the change from the estate as it stands and
    dates it by the clock of the port it was read through, and changes nothing -
    so it is asked holding no run, because the walk plans before it claims. The
    write is then handed the plan back whole and takes nothing it could work out
    again: the plan is what the claim recorded, and a write that re-derived it
    would compare the estate with something nobody wrote down. On the write tier
    rather than the read one because the plan is what the write compares
    against, read through the same port the compare reads through - and the
    flag's admin read needs the admin token only this tier holds.

    The changes that write to the deployment platform and leave something to
    put back are registered as marked too: each is made only for a call naming
    the action it is for, and every write it makes carries that action's mark
    (`marking`). It is read off the call's `Context`, which the SDK hands the tool
    and leaves out of what the tool declares, so no caller is offered it as an
    argument. A restart and a discard leave nothing to put back, and the flag
    provider and the repository record whose a change was in their own way.
    """
    mcp = FencedMCPServer(
        "argus-write-mcp",
        hold_for_a_change=hold_for_a_change,
        host=endpoint.write_mcp_host,
        port=endpoint.write_mcp_port,
        anticipated=_ANTICIPATED,
        contract=WRITE_TIER_CONTRACT,
        told=told
    )

    @mcp.tool()
    def plan_flag(service: str | None, flag: str, *, enabled: bool) -> Planned[FlagUndo]:
        """Plans setting a service's feature flag on or off: the state the provider holds
        it in, which is what puts it back, dated by the provider's own clock.

        A read, and changes nothing. Refused as an exhausted action where the
        flag is already as asked. The behavior lives in `flag_state.plan_flag`;
        this is registration only."""
        return flag_state.plan_flag(service, flag, enabled=enabled, flags=flags)

    @mcp.change(marked=False)
    def set_feature_flag(planned: Planned[FlagUndo], *, enabled: bool) -> FlagUndo:
        """Sets the planned feature flag on or off in the configured
        environment, where nobody has changed it since the plan.

        A generic mitigation (§13): it is taken unasked because its kind is
        in the declared set, not because it can be undone. It does leave
        something behind, and the state it changed is recorded in the undo
        descriptor returned with it, so whoever holds that record can put the
        change back if the mitigation turns out to be refuted.

        Both directions, one tool. A flag causes an incident by changing, and
        the damaging direction is not always "on" - undoing a flag that was
        switched off means switching it back on, and undoing this call is a
        plan and this call with the state reversed.

        Answered as made, writing nothing, where Argus's own flip to the state
        asked for still stands; refused as changed since where somebody else
        changed it. Returns only once the change is visible to evaluation, and
        raises rather than reporting an unchanged flag as changed: a caller
        about to judge whether the service recovered has to know the service
        was actually changed. The behavior lives in `flag_state.set_flag`; this
        is registration only."""
        return flag_state.set_flag(planned, enabled=enabled, flags=flags)

    @mcp.change(marked=False)
    def restart_service(service: str) -> RestartedService:
        """Restarts a service and returns the start time of its newest process,
        which need not be serving yet.

        A generic mitigation (§13): the industry's most common first response
        to a resource leak, taken unasked because it is in the declared set of
        routine responses - not because it can be undone, which it cannot. It
        changes no persistent state, so it returns no undo descriptor and
        there is nothing for a withdrawal to put back.

        Returns only once the platform has made a new pod, and raises rather
        than reporting an unrestarted service as restarted: a caller about to
        judge whether the leak was reclaimed has to know the restart landed, and
        waits for the rollout before it judges. The behavior lives in
        `restarting.restart_service`; this is registration only."""
        return restarting.restart_service(service, platform)

    @mcp.change(marked=False)
    def discard_cache_entries(service: str, keys: list[str]) -> CacheEntriesDiscarded:
        """Removes the named entries from the service's cache and reports how
        many of them were there.

        A generic mitigation (§13), and the only one that reaches a datastore
        rather than a control plane: no platform offers this write, because a
        platform's own actions reach a workload's lifecycle and its size and
        none of them reaches what a cache holds.

        Takes whose cache it is, the keys, and nothing that could match a key it was
        not given - no pattern, no prefix. The entries to remove are the ones an
        incident's evidence named; a pattern would be a blast radius its caller
        could not state, and emptying the cache would discard entries nothing
        proved wrong.

        Returns no undo descriptor and there is nothing for a withdrawal to put
        back - not because no state changed, which is the restart's reason, but
        because what was removed was a copy of records this never touched.
        Whatever reads one of those entries next works it out again from those
        records, so putting the old values back would be recreating the
        incident.

        The count is the confirmation. It is the store saying which of the named
        keys existed and are now gone, which is the whole of what the incident
        was - so nothing is read back afterwards. Raises rather than reporting
        zero where the store could not be reached at all: a store that answered
        and held none of them is a divergence something else already cleared,
        and a store that never answered is a mitigation that did not happen.
        The behavior lives in `discarding.discard_cache_entries`; this is
        registration only."""
        return discarding.discard_cache_entries(service, keys, store)

    @mcp.tool()
    def get_recent_flag_changes(service: str, since: Moment) -> list[RecordedFlagChange]:
        """Returns the changes of `service`'s flags the provider recorded since `since`,
        oldest first - for each, the flag, the state it was switched to or who got it
        before the change and who gets it since, when, and who by.

        A read on the write server, which is where the credential to make it
        lives: the provider serves its history to admin tokens only, and an
        admin token can also change a flag. Issuing the read server one would
        defeat the tier split; reading from a process that can already write
        does not.

        It answers the question current state cannot - which flag changed, and
        in which direction - so that a flag switched *off* into an incident is
        distinguishable from one that was off all along. The behavior lives
        behind the flag provider's port; this is registration only."""
        return flags.changes_since(service, since)

    @mcp.tool()
    def whether_flag_was_made(planned: Planned[FlagUndo]) -> Made[FlagUndo] | NotMade[FlagUndo]:
        """Answers whether the flag change a claim planned was made: made, with
        when the provider recorded it; not made, leaving nothing behind, where
        nothing landed; refused as
        `set_feature_flag` refuses it where it would.

        The first question a walk resumed after its worker died asks of a
        claim. A read, asked holding no run. The behavior lives in
        `flag_state.whether_it_was_made`; this is registration only."""
        return flag_state.whether_it_was_made(planned, flags)

    @mcp.tool()
    def flag_still_argus_s(planned: Planned[FlagUndo], descriptor: FlagUndo) -> ChangeFound:
        """Answers whether a flag change Argus made is still as Argus left it,
        from the provider's history since the plan it was made from - both as
        the claim stored them.

        What a walk resumed after its worker died asks before it watches a
        change an earlier worker made. A read, asked holding no run. The
        behavior lives in `flag_state.still_argus_s`; this is registration
        only."""
        return flag_state.still_argus_s(planned, descriptor, flags)

    @mcp.tool()
    def was_flag_changed_by_others_since(service: str | None,
                                         flag: str,
                                         since: Moment) -> bool | None:
        """Answers whether anybody but Argus changed `service`'s `flag` at or after `since`,
        or nothing where nobody can say.

        What an undo asks before it writes: a change made after Argus's own is
        somebody's deliberate decision, and putting the flag back would
        overwrite it.

        No answer is never "nobody": the two are the difference between putting
        a change back and overwriting a person. The behavior lives behind the
        flag provider's port; this is registration only."""
        return flags.others_changed_since(service, flag, since)

    @mcp.change(marked=False)
    def commit_to_new_branch(service: str,
                             branch: str,
                             base_commit: str,
                             files: dict[str, str],
                             message: str) -> str:
        """Puts a proposed fix on a branch of its own in the service's
        repository, cut from `base_commit` - where the branch it fixes pointed
        when the fix was claimed - and returns the branch it wrote.

        `files` maps a repository path to that file's whole new content. A
        branch is the only thing this writes to - never the base - so a wrong
        patch ends up somewhere nobody is running rather than in production.

        Every file the patch names is written, tests included - a fix that
        brings the test exposing the bug is the one a person can trust. The
        behavior lives behind the code host's writes port; this is
        registration only."""
        repository = the_repository_holding(service, repository_of)

        return code.commit_to_new_branch(branch, base_commit, files, message,
                                         repository=repository.name)

    @mcp.change(marked=False)
    def open_pull_request(service: str,
                          head_branch: str,
                          base_branch: str,
                          title: str,
                          body: str) -> OpenedPullRequest:
        """Opens a draft pull request in the service's repository, proposing a
        code fix from the branch the fix sits on onto the branch it fixes.

        The half of a deploy that Argus is trusted with (§13). Opening a
        proposal changes nothing about the running service; *merging* one is
        the deploy itself, and there is no tool here that does it -
        not a guarded one, not an approval-gated one, none. That absence is the
        enforcement, and it is why this returns a place to read rather than an
        outcome: what happens next is a human's to decide.

        There is no draft parameter, because it is not the caller's choice.
        Returns the pull request's number and the address a person can read it
        at. The behavior lives behind the code host's writes port; this is
        registration only."""
        return code.propose(head_branch, base_branch, title, body,
                            repository=the_repository_holding(service, repository_of).name)

    serve_a_change_told_by_the_account(mcp, ROLLBACKS, platform.rollbacks,
                                       the_change="the rollback of {}")
    serve_a_change_told_by_its_mark(mcp, SCALE_OUTS, platform.scale_outs,
                                    the_change="the scale-out of {}")
    serve_a_change_told_by_its_mark(mcp, AUTOSCALER_PINS, platform.autoscaler_pins,
                                    the_change="the pin of {}'s autoscaler")
    serve_a_change_told_by_its_mark(mcp, ACCELERATOR_PINS, platform.accelerator_pins,
                                    the_change="the pin of {} to a card")

    refuse_a_table_not_served(mcp)

    return mcp
