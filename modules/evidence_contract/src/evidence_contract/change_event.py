from __future__ import annotations

import re
from datetime import datetime
from enum import StrEnum
from typing import Final

from core import Moment
from pydantic import BaseModel

from evidence_contract.flag_change import FlagChange, RecordedFlagChange

# A whole commit as git names one: forty hex digits, lower case. What a deploy went to, or a
# ref asked about, may be a branch or a tag instead.
A_WHOLE_COMMIT: Final = re.compile(r"[0-9a-f]{40}")


class ChangeKind(StrEnum):
    """What sort of change an event records.

    A closed set for the same reason `FailureMode` is one: a model weighing a
    deploy against a flag flip needs them to be distinct values it can reason
    about, not free text that happens to differ.

    From the two systems that record a change to what a service does. They stay
    separate rather than collapsing into "something changed" because what
    follows differs: a toggle is answered by setting the flag back, a deploy by
    rolling back, and a change to who gets a flag that is on by a person - and
    the model is asked to weigh one against the other.
    """

    DEPLOY = "deploy"
    FLAG_TOGGLE = "flag-toggle"
    # Who gets a flag that is on was changed, and no switch moved.
    FLAG_AUDIENCE = "flag-audience"


# The two a flag provider records: a history of the flags holds both, and is empty where
# there is neither.
FLAG_KINDS: Final = frozenset({ChangeKind.FLAG_TOGGLE, ChangeKind.FLAG_AUDIENCE})


class RevisionPages(BaseModel):
    """The addresses a person opens a deployed revision at: the repository, the
    commit, its files, and the directory it was synced from at that commit.

    Addresses rather than the parts to build them from, because which page a
    commit is on is the repository host's to say, and whoever reads the change
    afterwards - a page, a PDF - would otherwise have to know whose host it is.
    `files_address` is where a file at that commit opens with its path after it,
    `None` on a change read before it was carried, and defaulted because a walk's saved
    state holds one and no step brings a saved state up. `directory_address` is `None`
    where the deploy came from the root or from nowhere said.
    """

    repository_address: str
    revision_address: str
    files_address: str | None = None
    directory_address: str | None = None


class RevisionSource(BaseModel):
    """What a deployed revision is a revision of: the repository, by the name the
    code host Argus asks knows it by, and the directory it was synced from.

    `directory` is the path as the summary names it, `None` where the deploy came
    from the root or from nowhere said. `pages` is where a person opens it, `None`
    where Argus knows no page of the repository's host. Whether the revision can be
    read never turns on that: a company's own code host is read, and no page of it is
    known.
    """

    repository: str
    directory: str | None = None
    pages: RevisionPages | None = None


class ChangeEvent(BaseModel):
    """Something that changed on the service, as Argus sees it (spec §16).

    The change channel's model, beside `MetricBucket` and the raw log line. Metrics say
    *when* an incident started and logs say what the service said about it; this says
    *what changed* - which is what a cause actually is. The lag between a change and the
    symptoms it produces is unbounded, so these are retrieved over their own much wider
    window: changes are sparse where log lines are not.

    Vendor-neutral by construction. Argo, a flag provider's audit log and a
    CI system all describe a change differently, and each gets an adapter that
    maps its shape onto this one - so nothing above the retrieval boundary
    knows which system reported what. That mapping is deterministic code, never
    a model: a hallucinated deploy is a fabricated cause.

    `occurred_at` is an instant, written as the text `core.to_iso` writes, which is
    how a prompt quotes it.
    """

    kind: ChangeKind
    occurred_at: Moment
    reference: str
    summary: str
    # Absent whenever the reporting source does not say. A change no one is
    # named for is still a real change; dropping it for want of a name would
    # lose the evidence.
    actor: str | None = None
    # What a deploy's revision is a revision of. `None` for a flag's change, and for a
    # deploy from a repository the code host Argus asks does not serve.
    revision_source: RevisionSource | None = None

    @property
    def pages(self) -> RevisionPages | None:
        """Where a person opens this change, or `None` where it has nowhere to open: a
        flag's toggle, and a deploy from no repository known or from one with no pages
        known."""
        return self.revision_source.pages if self.revision_source is not None else None


class ChangeIdentity(BaseModel, frozen=True):
    """What makes two readings one change: the same thing, moved the same way,
    at the same instant.

    The instant, however each channel spelled it: a flag's move comes back from the
    change channel and from the flag history both.

    Frozen, so it can be a key: a reader gathering what was read keeps each
    change once by it, and two readers keeping changes by two identities say
    two different things about how many changes there were.
    """

    kind: ChangeKind
    reference: str
    summary: str
    made_at: datetime


def the_identity_of_change(change: ChangeEvent) -> ChangeIdentity:
    """The identity `change` is known by, wherever one reading of a change is
    compared to another."""
    return ChangeIdentity(kind=change.kind, reference=change.reference,
                          summary=change.summary, made_at=change.occurred_at)


def as_a_change(changed: RecordedFlagChange) -> ChangeEvent:
    """One recorded change of a flag, as the change channel's own shape.

    The direction of a switch is spelled out rather than left to the reader of a
    boolean: both are real - a feature is reverted by switching it off, a
    withdrawn fallback by switching it on - and "the flag changed" leaves the
    model unable to say which state is now in effect. A change of who gets the
    flag says who did and who does, for the same reason.

    The flag's own name becomes the `reference`, verbatim. It is what
    identifies the change to everything downstream, and something acts on that
    name afterwards; a name Argus invented identifies nothing.

    The actor is carried across because it is evidence: who made a change is
    part of what the change was. Whether that was Argus (`made_by_argus`) is
    not carried - it is a fact code acts on, and a model told it would weigh
    Argus's own revert as a cause, or rule one out on Argus's say-so.

    Here rather than with either reader, because two read a flag's change as one:
    the Investigator's change channel, and the postmortem's list of what changed.
    """
    if isinstance(changed, FlagChange):
        kind = ChangeKind.FLAG_TOGGLE
        summary = f"feature flag {changed.flag} was switched {'on' if changed.enabled else 'off'}"
    else:
        kind = ChangeKind.FLAG_AUDIENCE
        summary = (f"who gets feature flag {changed.flag} was changed from {changed.before} "
                   f"to {changed.after}")

    return ChangeEvent(kind=kind,
                       occurred_at=changed.occurred_at,
                       reference=changed.flag,
                       summary=summary,
                       actor=changed.actor)
