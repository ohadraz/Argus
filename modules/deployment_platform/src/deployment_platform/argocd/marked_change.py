"""One change to an object that carries Argus's mark: made, asked after, and put back.

The four questions the port asks of every such change once it is planned
(`port.ToldByItsMark`), written once for the scale-out, the autoscaler's floor and
the pin to a card. What a kind is - where its mark is kept, what it reads and writes
(`WhereItIsKept`), what it decides (`WhatIsDecided`), and what it says (`Words`) - is
its description (`MarkedKind`), in the module named for it. Its plan is worked out there
too: the three read different things, and find different things exhausted.

What is the same for all of them, and is here because it must be:

- **Each mark is read before the value it speaks for, and the value last of all.**
  A person's edit leaves the mark in place, so one made between the two reads is
  seen in the value. Read the other way round, it would be written over as Argus's
  own.
- **Whose the change is takes the mark and the value together** (`policy`), and one
  comparison answers the write, the claimed read and the performed read.
- **Every comparison is made before anything is written, and the sync is suspended
  before the value is** (`sync_switch`): a platform that reconciles the application
  sets a value straight back at its next sync.
- **It mitigates without resolving, and its undo descriptor records two things.** The
  repository still declares what stood before the change, and reconciliation is off so
  that nothing re-applies it. Both have to be put back by a withdrawal, and only the
  module that made the change ever knew either.
- **A put-back writes the value first and resumes the sync second.** The other order
  has the platform set the value back on its own, unverifiably, at a moment nothing
  here chose.
- **A put-back touches only what is still Argus's**, and reads the platform before it
  writes to find out. A value still the one Argus asked for, under the mark of the
  action that asked for it, is put back; one already back where Argus found it needs no
  write; any other - the very value Argus asked for without that mark among them - is
  somebody's change since. It is left as they set it, and the sync Argus suspended is
  left suspended too, because resuming it would have the platform re-apply git over
  them.
"""

from __future__ import annotations

import logging
from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime
from typing import Protocol

from core import said_in_its_words
from mitigation_contract import (
    AcceleratorPinUndo,
    AutoscalerUndo,
    ChangeFound,
    ChangeRefused,
    Made,
    NotMade,
    Planned,
    PutBack,
    ReplicaUndo,
    a_change_made_since,
    a_refusal_saying_what_it_left,
)

from deployment_platform.argocd.server import ArgoCdServer, Autoscaler, MarkedObject, MarkFound
from deployment_platform.argocd.sync_switch import (
    Switch,
    is_this_claim_s,
    suspend_where_it_is_to_be,
    suspension_still_stands,
    the_switch,
    this_claim_s_suspension_stands,
    tried,
)
from deployment_platform.failures import DeploymentPlatformError
from deployment_platform.policy import (
    ComparedWithItsPlan,
    WhatAPutBackDoes,
    compared_with_its_plan,
    what_a_put_back_does,
)
from deployment_platform.port import Mark
from deployment_platform.refusing import a_platform_refusal


@dataclass(frozen=True)
class Place:
    """Where a kind's value is, as far as is known before any mark is read.

    `taken_away` is what a put-back says of an object no longer there, and `None`
    for one that is: apart from the value, because a value of `None` is a real one,
    pods held to no card. `says_nothing` is a value something else moves - a count
    under an autoscaler - so that it is no evidence of whose the change is, and
    nobody's to put back.
    """

    autoscaler: Autoscaler | None = None
    taken_away: str | None = None
    says_nothing: bool = False

    @property
    def gone(self) -> bool:
        """Whether the object is no longer there."""
        return self.taken_away is not None


@dataclass(frozen=True)
class Reading[V]:
    """What a kind's value reads now, and where: `value` as the platform tells it -
    `None` for one gone, and for pods held to no card - and the `ceiling` the
    autoscaler a floor is read off declares, `None` for every other kind."""

    place: Place
    value: V | None
    ceiling: int | None = None

    def is_at(self, value: V | None) -> bool:
        """Whether the value there is `value`: never, of an object gone."""
        return not self.place.gone and self.value == value


@dataclass(frozen=True, kw_only=True)
class Words[Record, V]:
    """What a kind says: what its sentences and log lines call the parts they share, and
    the sentences that are its own.

    `noun` is the value where a sentence says what carries no mark, and `half` the
    value as the put-back's answer and its steps name it. `whose_sync` is the
    application, where a sentence has to name it to say its sync. The next are what
    is logged: what a put-back is of, the change already made, refused and made,
    and the fields the values are logged under - `from_field` only where the value
    replaced is logged - with `record_field`, the record's own for what was asked,
    only where a record may lack it.

    Of the sentences, `the_change` names the change of a record from one value to the
    other, and `named` the change of an application without its values. `as_it_reads` is
    the value now, as a sentence opens with it, and `neither` the two values a third one
    is neither of. `could_not_read` and `could_not_write` open what is said of a
    platform that failed.
    """

    noun: str
    half: str
    whose_sync: str
    put_back_of: str
    already_made: str
    refused: str
    made: str
    from_field: str | None
    to_field: str
    record_field: str | None = None
    the_change: Callable[[Record], str]
    named: Callable[[str], str]
    as_it_reads: Callable[[str, Reading[V]], str]
    neither: Callable[[Record], str]
    could_not_read: Callable[[str], str]
    could_not_write: Callable[[Record], str]


class WhereItIsKept[V](Protocol):
    """What a kind of change reads and writes, each only when it is asked to."""

    def the_place(self, application: str, server: ArgoCdServer, /) -> Place:
        """Where the value is. Asked first, before any mark is read."""
        ...

    def the_value_at(self,
                     application: str,
                     place: Place,
                     server: ArgoCdServer,
                     /) -> Reading[V]:
        """The value there now. Asked last, after its mark is read - and asked of
        nothing where the object is gone."""
        ...

    def write(self,
              application: str,
              place: Place,
              value: V,
              mark: Mark,
              server: ArgoCdServer,
              /) -> datetime | None:
        """Sets the value, carrying `mark`, and answers with when the platform
        answered, by its own clock."""
        ...


class WhatIsDecided[Record, Answer, V](Protocol):
    """What a kind of change decides, from its own record and what was read. It asks the
    platform nothing, and decides nothing of whose a change is."""

    def asked_for(self, record: Record, /) -> V | None:
        """The value the change asked for. `None` is a record that does not say -
        never "held to no card", which nothing asks for - and whose the change is
        cannot be told without it: asking after one and putting one back both stop
        there."""
        ...

    def found_at(self, record: Record, /) -> V:
        """The value the plan found, which is what puts the change back - `None`
        for pods held to no card."""
        ...

    def why_the_rule_gives_no_such_plan(self,
                                        record: Record,
                                        reading: Reading[V],
                                        /) -> str | None:
        """What is wrong with a plan Argus's rule for the kind (`policy`) would not
        give, on the estate as it reads now - or `None` for one it would."""
        ...

    def what_to_write(self,
                      record: Record,
                      reading: Reading[V],
                      left_behind: Record | None,
                      /) -> tuple[Record, V]:
        """The change to make and the value to write for it: `record` and what it
        asked for - unless the value moved since the plan and that is nobody's
        change, which only a kind whose place says nothing can find. Refused where
        there is none left to make, carrying `left_behind`."""
        ...

    def answered(self, *,
                 half: bool,
                 sync: bool,
                 left_because: str | None,
                 sync_still_suspended: bool,
                 left_to_what_moves_it: bool) -> Answer:
        """What a put-back answers: whether the value is back, whether the sync
        is, and where it was left to somebody, why, and whether Argus's suspension
        still stands. `left_to_what_moves_it` is said only of a kind whose place
        says nothing."""
        ...


@dataclass(frozen=True, kw_only=True)
class MarkedKind[Record, Answer, V]:
    """A kind of change to one marked object, described: everything the three do
    not share.

    `marked` is the object its mark is kept on, `logger` its module's own, so that a
    line says which change it is about, and `refusal` what it refuses as, where it is not
    exhausted. `found_made` and `found_not_made` are the two answers to whether it was
    made, for its record.
    """

    marked: MarkedObject
    logger: logging.Logger
    refusal: type[ChangeRefused]
    found_made: type[Made[Record]]
    found_not_made: type[NotMade[Record]]
    words: Words[Record, V]
    kept: WhereItIsKept[V]
    decides: WhatIsDecided[Record, Answer, V]


@dataclass(frozen=True)
class _Found[V]:
    """What the platform says now of the thing a change was made to: its value,
    whether the application reconciles itself, and the marks on the object and on
    the Application."""

    reading: Reading[V]
    syncing_now: bool
    marked_by: MarkFound | None
    switch_marked_by: MarkFound | None


@dataclass(frozen=True)
class _Compared[Record: (ReplicaUndo, AutoscalerUndo, AcceleratorPinUndo)]:
    """A change held against what was found: where the sync switch stands, whether
    the claim's value landed, whether the change is made or somebody's since, and
    what of the claim's is out there."""

    switch: Switch
    landed: bool
    made: bool
    changed_since: bool
    left_behind: Record | None


class MarkedChange[Record: (ReplicaUndo, AutoscalerUndo, AcceleratorPinUndo), Answer: PutBack, V]:
    """One kind of change to a marked object, on one Argo CD server."""

    def __init__(self, kind: MarkedKind[Record, Answer, V], server: ArgoCdServer) -> None:
        self._kind: MarkedKind[Record, Answer, V] = kind
        self._server = server

    def make(self, planned: Planned[Record], mark: Mark) -> Record:
        """Makes the change `planned` describes, where the platform still stands as
        the plan found it, and reports what that cost - every write carrying `mark`.

        Every comparison is made before anything is written. A value still the one
        the plan found, under no mark of this claim's, is written; the value the
        plan asked for under this claim's mark is this change already made, answered
        with the plan and nothing written twice; anything else is somebody's change
        since, refused with nothing written, carrying the plan where this claim's
        marks show part of it landed. The sync switch is held to the same rule
        (`sync_switch`).

        The plan of a change not made yet is held to Argus's own rule again here
        rather than trusted, against what is read now, and refused plainly where it is
        not one the rule gives: the plan is the caller's data, and the rule is Argus's
        (`policy`).

        A change written here is answered dated by the platform's answer to it, on
        its own clock. One already made is answered undated: the platform keeps no
        moment of its own for a patch, and the mark's is Argus's clock.

        Raises rather than half-succeeding. A platform that refuses the change after
        sync was suspended leaves the suspension in place and says so - quietly
        restoring it would hide a state somebody has to know about.
        """
        kind, words = self._kind, self._kind.words
        record = planned.descriptor
        application = record.application
        found, compared = self._compared_with_the_plan(planned, mark)

        if compared.made:
            kind.logger.info(words.already_made, extra={
                "application": application, words.to_field: kind.decides.asked_for(record)
            })
            return record.model_copy(update={"written_at": None})

        undo, value = kind.decides.what_to_write(record, found.reading, compared.left_behind)

        suspend_where_it_is_to_be(application, compared.switch, self._server, mark,
                                  self._refusing_the_suspension)

        try:
            answered_at = kind.kept.write(application, found.reading.place, value, mark,
                                          self._server)
        except DeploymentPlatformError as error:
            kind.logger.warning(words.refused, extra={
                "application": application, "sync_suspended": undo.was_reconciling_itself,
                "failure": said_in_its_words(error)
            })
            raise self._refusing(
                f"{words.could_not_write(undo)}: {said_in_its_words(error)}", error,
                asked_to_change=True,
                left_behind=undo if undo.was_reconciling_itself else None
            ) from error

        kind.logger.info(words.made, extra={
            "application": application,
            **({} if words.from_field is None else {words.from_field: kind.decides.found_at(undo)}),
            words.to_field: value
        })

        return undo.model_copy(update={"written_at": answered_at})

    def was_made(self,
                 planned: Planned[Record],
                 action_id: str) -> Made[Record] | NotMade[Record]:
        """Whether the change `planned` describes was made under the claim
        `action_id` - the write's own rule on the plan, with the write left out,
        for a walk resumed after the worker that claimed it died.

        Made is answered with what the write would answer, dated by the moment the
        claim's mark on the object says it was written - the only record of when,
        and `None` where the mark says none. The value still where the plan found
        it, under no mark of the claim's, is nothing landed: the write is still to
        make - carrying the plan where the claim's suspension of the sync stands,
        since that is the claim's all the same. Anything else is refused exactly as
        the write refuses it on the same estate, since the two are one compare.
        Writes nothing.
        """
        found, compared = self._compared_with_the_plan(planned, action_id)

        if not compared.made:
            return self._kind.found_not_made(left_behind=compared.left_behind)

        return self._kind.found_made(
            descriptor=planned.descriptor.model_copy(update={"written_at": None}),
            made_at=None if found.marked_by is None else found.marked_by.written_at
        )

    def still_argus_s(self, record: Record, action_id: str) -> ChangeFound:
        """Whether the change `record` tells of is still as Argus left it - the
        write's own "made" rule, read and not acted on, for a walk resumed after
        the worker that made it died.

        The value it asked for under the claim `action_id`'s mark, and the sync
        switch where the change left it, is still Argus's. Anything else is
        somebody's change since, saying what was found. A read that never came
        back, and a record that does not say what the change asked for, are
        questions nobody can answer. Writes nothing.
        """
        kind = self._kind
        application = record.application

        if kind.decides.asked_for(record) is None:
            return ChangeFound(
                still_argus_s=None,
                found=f"{kind.words.named(application)} was recorded without the "
                      f"{kind.words.noun} it asked for"
            )

        try:
            found = self._what_is_there(application)
        except DeploymentPlatformError as error:
            kind.logger.warning("change ownership check failed", exc_info=True,
                                extra={"application": application})
            return ChangeFound(
                still_argus_s=None,
                found=f"{kind.words.could_not_read(application)}: {said_in_its_words(error)}"
            )

        compared = self._compared(record, found, action_id)

        if compared.made:
            return ChangeFound(still_argus_s=True)

        return ChangeFound(still_argus_s=False,
                           found=self._what_became_of_it(record, found, compared))

    def put_back(self, record: Record, mark: Mark) -> Answer:
        """Puts back both of the things the change moved, where they are still
        Argus's, and says which it managed - every write carrying `mark`, as the
        change's did.

        A pair rather than an exception: a put-back can half-succeed, and the half
        that fails is the quiet one. The caller turns the pair into a verdict; this
        reports facts.

        The platform is read before anything is written, and what it says decides
        how much is (`policy.what_a_put_back_does`). Where the value is somebody's
        since - an object they took away among it - nothing is written, sync is not
        resumed, and the answer says what was found and whether Argus's suspension
        still stands. Writing over it would be this module deciding that somebody
        else's change should not stand, which is not its question to answer. Where
        the value is something else's to move, no value is written whatever it
        reads, and the sync, which is still Argus's, is resumed.

        A read that never came back writes nothing and claims nothing - neither half
        back, nothing found - and neither does a record that does not say what the
        change asked for. A put-back made blind is the one the check exists to
        prevent.
        """
        kind, words = self._kind, self._kind.words
        application = record.application
        asked_for, found_at = kind.decides.asked_for(record), kind.decides.found_at(record)

        if asked_for is None:
            kind.logger.error(
                "change not restored: whose it is cannot be told",
                extra={"application": application, "put_back_of": words.put_back_of,
                       "missing": words.record_field}
            )
            return self._nothing_established(application)

        try:
            place = kind.kept.the_place(application, self._server)
        except DeploymentPlatformError:
            return self._nothing_established(application, unread="the autoscaler")

        if place.taken_away is not None:
            return self._left_as_somebody_set_it(place.taken_away, record)

        if place.says_nothing:
            kind.logger.info("change left to its autoscaler", extra={
                "application": application,
                "put_back_of": words.put_back_of,
                "autoscaler": None if place.autoscaler is None else place.autoscaler.name
            })
            return self._with_the_sync_put_back(record, mark, half=True,
                                                left_to_what_moves_it=True)

        try:
            marked_by = self._server.mark_on(application, kind.marked)
            reading = kind.kept.the_value_at(application, place, self._server)
        except DeploymentPlatformError:
            return self._nothing_established(application, unread=f"the {words.half} and its mark")

        as_asked = reading.is_at(asked_for)

        match what_a_put_back_does(ours=is_this_claim_s(marked_by, mark), as_asked=as_asked,
                                   as_found=reading.is_at(found_at)):
            case WhatAPutBackDoes.WRITES_IT_BACK:
                return self._with_the_sync_put_back(record, mark, half=tried(
                    application, words.half,
                    lambda: kind.kept.write(application, place, found_at, mark, self._server),
                    kind.logger
                ))
            case WhatAPutBackDoes.FINDS_IT_BACK:
                return self._with_the_sync_put_back(record, mark, half=True)
            case WhatAPutBackDoes.LEAVES_IT:
                which = (f"the {words.noun} Argus asked for, without this action's mark on it"
                         if as_asked else words.neither(record))

                return self._left_as_somebody_set_it(
                    f"{words.as_it_reads(application, reading)}, which is {which}", record
                )

    def _what_is_there(self, application: str) -> _Found[V]:
        """The reads a change is compared with, in the one order they may be made:
        where the value is, each mark before what it speaks for, and the value last.
        Raises `DeploymentPlatformError` where any of them fails."""
        kind, server = self._kind, self._server
        place = kind.kept.the_place(application, server)
        switch_marked_by = server.mark_on(application, MarkedObject.APPLICATION)
        marked_by = server.mark_on(application, kind.marked)
        syncing_now = server.is_syncing_itself(application)

        return _Found(
            reading=kind.kept.the_value_at(application, place, server),
            syncing_now=syncing_now,
            marked_by=marked_by,
            switch_marked_by=switch_marked_by
        )

    def _compared(self,
                  record: Record,
                  found: _Found[V],
                  claim: Mark | str) -> _Compared[Record]:
        """The one rule the write, the claimed read and the performed read share:
        the comparison `policy` makes of the value and `claim`'s mark, with the
        switch where the change needs it."""
        kind, reading = self._kind, found.reading
        says_nothing = reading.place.says_nothing
        landed = is_this_claim_s(found.marked_by, claim)
        stands = compared_with_its_plan(
            ours=landed,
            as_asked=says_nothing or reading.is_at(kind.decides.asked_for(record)),
            as_found=says_nothing or reading.is_at(kind.decides.found_at(record))
        )
        switch = the_switch(was_reconciling_itself=record.was_reconciling_itself,
                            syncing_now=found.syncing_now,
                            marked_by=found.switch_marked_by, claim=claim)
        suspension_stands = this_claim_s_suspension_stands(
            was_reconciling_itself=record.was_reconciling_itself,
            syncing_now=found.syncing_now,
            marked_by=found.switch_marked_by, claim=claim
        )
        made = stands is ComparedWithItsPlan.MADE
        changed_since = (stands is ComparedWithItsPlan.CHANGED_SINCE
                         or switch is Switch.CHANGED_SINCE
                         or (made and switch is Switch.TO_SUSPEND))

        return _Compared(switch=switch, landed=landed, made=made and not changed_since,
                         changed_since=changed_since,
                         left_behind=record if landed or suspension_stands else None)

    def _compared_with_the_plan(self,
                                planned: Planned[Record],
                                claim: Mark | str) -> tuple[_Found[V], _Compared[Record]]:
        """What the platform is now, held against `planned` for `claim` - every
        comparison the write makes before it writes, raising as it raises.

        The reads come first, so that whatever is refused says what of the claim's
        is out there. A read that fails is refused as the platform's failure says; a
        plan Argus's rule would not give, plainly; and somebody's change since, as
        changed since.

        The rule is asked of a change still to be made and not of one already made:
        what it gives turns on how the service is declared (`deployed`), and a
        declaration changed since the write unmakes nothing.
        """
        kind = self._kind
        record = planned.descriptor
        application = record.application

        try:
            found = self._what_is_there(application)
        except DeploymentPlatformError as error:
            raise self._refusing(
                f"{kind.words.could_not_read(application)}: {said_in_its_words(error)}", error,
                asked_to_change=False, left_behind=None
            ) from error

        compared = self._compared(record, found, claim)

        if compared.made:
            return found, compared

        no_such_plan = kind.decides.why_the_rule_gives_no_such_plan(record, found.reading)

        if no_such_plan is not None:
            raise kind.refusal(a_refusal_saying_what_it_left(no_such_plan, compared.left_behind))

        if compared.changed_since:
            raise kind.refusal(a_change_made_since(
                self._where_it_was_overtaken(record, found, compared),
                compared.left_behind,
                performed=compared.landed
            ))

        return found, compared

    def _refusing(self, said: str, error: DeploymentPlatformError, *,
                  asked_to_change: bool,
                  left_behind: Record | None) -> ChangeRefused:
        """The kind's refusal, of the kind `a_platform_refusal` decides.
        `left_behind` is what the failure cost: a suspension that landed before the
        value did not travels on it, so a caller still knows an application is
        sitting un-reconciled."""
        return self._kind.refusal(a_platform_refusal(
            said, error, asked_to_change=asked_to_change, left_behind=left_behind
        ))

    def _refusing_the_suspension(self, said: str,
                                 error: DeploymentPlatformError) -> ChangeRefused:
        """The kind's refusal of the first change asked for, with nothing before it
        left behind."""
        return self._refusing(said, error, asked_to_change=True, left_behind=None)

    def _what_became_of_it(self,
                           record: Record,
                           found: _Found[V],
                           compared: _Compared[Record]) -> str:
        """What was found, for a change that was made and is no longer as Argus left
        it: the mark that is missing where all else stands as it was left, and
        otherwise that it does not."""
        as_it_stands = self._as_it_stands(record.application, found)

        if self._is_where_the_change_leaves_it(record, found):
            return f"{as_it_stands}, {self._the_missing_mark(record, compared)}"

        return f"{as_it_stands}, which is not where {self._kind.words.the_change(record)} left it"

    def _where_it_was_overtaken(self,
                                record: Record,
                                found: _Found[V],
                                compared: _Compared[Record]) -> str:
        """What was found, for a change somebody has overtaken since its plan.

        Where the value and the sync stand as the change leaves them, only the marks
        say who put them there, so the one that is missing is what is said. Where
        they stand as the plan found them, this action's mark says it was here before
        somebody put them back. Anywhere else is where neither would have them."""
        as_it_stands = self._as_it_stands(record.application, found)
        the_change = self._kind.words.the_change(record)

        if self._is_where_the_change_leaves_it(record, found):
            return f"{as_it_stands}, {self._the_missing_mark(record, compared)}"

        if (found.reading.is_at(self._kind.decides.found_at(record))
                and found.syncing_now is record.was_reconciling_itself):
            undone = the_change if compared.landed else f"the suspension for {the_change}"

            return (f"{as_it_stands}, which is where {the_change} found it, and by this "
                    f"action's mark {undone} was made and undone since - by whom, nothing says")

        return f"{as_it_stands}, which is not where {the_change} found it or would leave it"

    def _is_where_the_change_leaves_it(self, record: Record, found: _Found[V]) -> bool:
        """Whether the value and the sync both read as the change leaves them,
        whoever put them there."""
        return found.reading.is_at(self._kind.decides.asked_for(record)) and not found.syncing_now

    def _the_missing_mark(self, record: Record, compared: _Compared[Record]) -> str:
        """What sets a value and a sync standing where the change leaves them apart
        from the change itself: which of the two carries no mark of this action's."""
        unmarked = [*([] if compared.landed else [self._kind.words.noun]),
                    *(["sync"] if compared.switch is Switch.CHANGED_SINCE else [])]

        return (f"which is where {self._kind.words.the_change(record)} leaves it, without this "
                f"action's mark on the {' or the '.join(unmarked)}")

    def _as_it_stands(self, application: str, found: _Found[V]) -> str:
        """The value and the application's reconciliation, as a sentence says them."""
        return (f"{self._kind.words.as_it_reads(application, found.reading)} and "
                f"{self._kind.words.whose_sync}{'is' if found.syncing_now else 'is not'} "
                f"syncing itself")

    def _with_the_sync_put_back(self,
                                record: Record,
                                mark: Mark, *,
                                half: bool,
                                left_to_what_moves_it: bool = False) -> Answer:
        """The answer once the value's half is settled as `half`: the sync resumed
        where Argus suspended it, carrying `mark`.

        Sync that was already off when Argus found it is left off, and that *is* the
        restore. Turning it on because that is the usual arrangement would be Argus
        starting something it did not stop."""
        application = record.application

        return self._said(self._kind.decides.answered(
            half=half,
            sync=not record.was_reconciling_itself or tried(
                application, "automated sync",
                lambda: self._server.resume_sync(application, mark),
                self._kind.logger
            ),
            left_because=None, sync_still_suspended=False,
            left_to_what_moves_it=left_to_what_moves_it
        ), application)

    def _left_as_somebody_set_it(self, because: str, record: Record) -> Answer:
        """The answer for a value somebody changed since: nothing written, sync not
        resumed, `because` said - and whether the reconciliation Argus suspended
        still stands (`suspension_still_stands`). Where that cannot be read, the
        answer claims nothing."""
        application = record.application
        still_suspended = suspension_still_stands(
            application, self._server, self._kind.logger,
            was_reconciling_itself=record.was_reconciling_itself
        )

        if still_suspended is None:
            return self._nothing_established(application)

        return self._said(self._kind.decides.answered(
            half=False, sync=False, left_because=because,
            sync_still_suspended=still_suspended, left_to_what_moves_it=False
        ), application)

    def _nothing_established(self, application: str, *, unread: str | None = None) -> Answer:
        """The answer where whose the value is could not be found out: nothing
        written, neither half back, nothing found. `unread` is the read that failed,
        where one did, told to the log from inside the failure's own handler."""
        if unread is not None:
            self._kind.logger.exception("restore check failed",
                                        extra={"application": application, "read": unread})

        return self._said(self._kind.decides.answered(
            half=False, sync=False, left_because=None, sync_still_suspended=False,
            left_to_what_moves_it=False
        ), application)

    def _said(self, answer: Answer, application: str) -> Answer:
        """`answer`, once the log has been told how much of it there is."""
        words, logger = self._kind.words, self._kind.logger

        if answer.left_because is not None:
            logger.warning("change left as somebody set it", extra={
                "application": application,
                "put_back_of": words.put_back_of,
                "found": answer.left_because,
                "reconciliation_still_suspended": answer.reconciliation_still_suspended
            })
        elif answer.its_own_half_put_back and answer.reconciliation_put_back:
            logger.info("change restored", extra={
                "application": application, "put_back_of": words.put_back_of
            })
        else:
            logger.warning("change not fully restored", extra={
                "application": application,
                "put_back_of": words.put_back_of,
                "its_own_half_put_back": answer.its_own_half_put_back,
                "reconciliation_put_back": answer.reconciliation_put_back
            })

        return answer
