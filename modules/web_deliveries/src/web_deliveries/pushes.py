"""The push that tells Argus its index of the service's source is behind (§11).

The edge in an edge-triggered notification, level-triggered reconciliation
pair. It records that the repository has moved and does no work of its own:
the catch-up pass compares what is recorded here with what the index describes
and closes the gap, so a delivery that never arrives costs a delay rather than
a permanently stale index.

It cannot do the work even if it wanted to. `web_deliveries` hears a delivery without
installing an agent, and indexing here would put an ONNX runtime and a
vector-store client into the process that answers every sender - the same argument
the alert webhook already makes about walking an incident.

Which host sent it, and how it proves so, is the push source's: this is handed
a push already verified, in git's own terms, and decides only whether it is
news - for a deployment that keeps an index, in a repository it indexes, of the
branch of it that is deployed.
"""

from __future__ import annotations

import logging
from collections.abc import Mapping
from dataclasses import dataclass
from typing import Final, Protocol

from push_source import Pushed, PushSource
from target_repository import CodeSearch, TargetRepository

logger = logging.getLogger(__name__)

# What a branch's ref looks like, in full. Matched as a prefix rather than by
# taking the last segment: a tag named `main` is `refs/tags/main`, and a
# comparison against the segment alone would index a tag as though somebody
# had deployed it.
BRANCH_REF_PREFIX: Final = "refs/heads/"


@dataclass(frozen=True)
class WatchedRepositories:
    """What this endpoint watches: every repository this deployment declares -
    its name, as its host's pushes name it, and the branch that is deployed -
    and the ways this deployment searches code, which say whether it keeps an
    index for a push to be news to.

    One entry for each service, so a repository that holds two of them is here
    twice. Its commit is recorded once all the same: where a repository is does
    not depend on how many services are read in it.

    Neither is this endpoint's to declare, so both are handed over as their
    owners declared them, by the webhook process's root. No credential that reads
    or writes a repository, and not even the secret a delivery is verified
    under - that is the push source's, which is handed a delivery first.
    Nothing here fetches anything - it is handed what happened and writes one
    string.

    Where this deployment keeps no index, nothing ever reads what is written
    here - the read tier registers no tool to search an index and the catch-up
    pass exits before it opens a store - and a mechanism switched off
    everywhere but its bookkeeping is one that leaves rows nobody can account
    for.
    """

    repositories: tuple[TargetRepository, ...]
    code_search: CodeSearch


class Watermark(Protocol):
    """How this endpoint says where the repository now is.

    A seam rather than the write itself, because the row belongs to the index
    and is asserted against a real database there. What belongs here is which
    pushes reach it at all.
    """

    def __call__(self, repository: str, sha: str, /) -> None: ...


def receive_push(body: bytes,
                 headers: Mapping[str, str],
                 *,
                 watched: WatchedRepositories,
                 source: PushSource,
                 record_pushed: Watermark) -> str | None:
    """Records the commit a verified push moved the deployed branch to.

    Answers the commit it recorded, or `None` for a push there was nothing to
    record about - another branch, a tag, another repository, a delivery
    naming no commit, or a deployment that keeps no index at all. All are
    accepted deliveries: the host is told the delivery was received either way,
    because a webhook that answers an error for news it simply does not need is
    a webhook somebody eventually disables.

    Raises `PushUnverified` when the source cannot vouch for the delivery, and
    `PushUnreadable` when it vouches for one it cannot read - news it does
    need. Asked first, and over the raw body and its headers, which is why this
    takes `bytes` rather than a parsed payload: re-serializing a document to
    verify it is verifying a different document.
    """
    push = source.parse_delivery(body, headers)

    if push is None or not watched.code_search.keeps_an_index:
        return None

    moved = _the_repository_whose_deployed_branch_moved(push, watched)

    if moved is None:
        return None

    # Under the name it was declared by, which is the one the index looks for.
    record_pushed(moved.name, push.after)

    logger.info("push recorded", extra={"repository": moved.name, "sha": push.after})

    return push.after


def _the_repository_whose_deployed_branch_moved(
        push: Pushed,
        watched: WatchedRepositories
) -> TargetRepository | None:
    """The repository this deployment indexes whose running branch this push moved,
    as it was declared, or `None` where it moved none.

    The branch is asked of the repository that was pushed to: two repositories may
    deploy from branches of different names, and one's is nothing to the other. A
    push to any other branch changes nothing about what is deployed, and recorded
    it would have the index chase a commit running nowhere while reporting itself
    current.

    The repository is found by its name without its case, as its host finds it: a
    delivery spells it as the host does, and whoever declared it may not have.

    A webhook pointed at the wrong deployment is answered as received and recorded
    nowhere, so it is said, whichever branch moved: it would otherwise look exactly
    like one that works.
    """
    pushed_to = [one for one in watched.repositories
                 if one.name.casefold() == push.repository.casefold()]

    if not pushed_to:
        logger.warning("push for another repository", extra={"repository": push.repository})
        return None

    return next((one for one in pushed_to
                 if push.ref == f"{BRANCH_REF_PREFIX}{one.deployed_branch}"), None)
