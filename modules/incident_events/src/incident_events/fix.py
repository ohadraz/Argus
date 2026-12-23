"""The Code-Fix agent's work: the fix it attempted, and what became of it.

Internal to `incident_events`, which re-exports what a caller outside the
package names.
"""

from __future__ import annotations

from typing import ClassVar, Literal

from core.models import (
    CodeUse,
    FileAsItRan,
    FixOutcome,
    OpenedPullRequest,
)

from incident_events.event import Event


class FixAttempted(Event):
    """Argus looked at the code, and this is what came of it (spec §7.4).

    The one step whose outcome the status cannot carry. A mitigated incident is
    mitigated whether a fix was proposed, was not warranted, or could not be
    proposed at all (§10) - so without this, the only step that ends with
    somebody else's turn leaves no account of itself, and "Argus read the code
    and found nothing to change" arrives looking exactly like "Argus could not
    reach the repository".

    The pull request travels whole rather than as a link, because what a reader
    does next is open it, and the number alone identifies it to the API that
    issued it and to nobody else. It is absent for both of the outcomes that
    proposed nothing, which is why the outcome is a value of its own rather
    than something derived from whether this field is set.

    `detail` is what happened said once, in the words of whichever branch
    produced it - the address for a proposal, the refusal for a failure. It is
    not the sentence a destination shows: that is the renderer's, and three
    destinations rendering the same event differently is the point of keeping
    them apart.

    `explanation` is what Code-Fix said of the code - why this change, or why
    there was nothing to change - and `None` wherever it said nothing: the one
    account of the mechanism the walk holds, and a static reading nothing ran.

    `branch_read` is the branch Code-Fix read, and `holds_what_ran` whether it
    contains the revision running when the alert fired - `None` for either
    where it was not established. The write-up reads them: a fix written
    against a branch that does not hold what ran changes nothing that runs once
    merged, not until a deploy carries it.

    `as_it_ran` is each file the explanation names, read again at the revision
    that ran - what settles a reading made on a branch that is other text.

    `uses_outside` is how the code the patch does not touch uses what it
    changes, said by the syntax tree: what a model got wrong when it surveyed
    those readers in its own words.

    `unproposed` is a fix Code-Fix wrote that the repository would not take a
    proposal of, and `branch_written` the branch it is on - `None` where the
    branch was refused too. GitHub answered 500 to a pull request once, and
    the fix sat on its branch with nothing saying it was there to open.
    """

    kind: Literal["fix-attempted"] = "fix-attempted"
    # What Code-Fix found in the code, which may rule a change out.
    MAY_RULE_OUT: ClassVar[bool] = True
    outcome: FixOutcome
    pull_request: OpenedPullRequest | None = None
    detail: str
    explanation: str | None = None
    branch_read: str | None = None
    holds_what_ran: bool | None = None
    as_it_ran: list[FileAsItRan] = []
    uses_outside: list[CodeUse] = []
    unproposed: bool = False
    branch_written: str | None = None
