"""The write-up's work: the postmortem written, and the executive synopsis
written from it or withheld.

Internal to `incident_events`, which re-exports what a caller outside the
package names.
"""

from __future__ import annotations

from typing import ClassVar, Literal

from incident_events.event import Event


class PostmortemWritten(Event):
    """The incident written up, in the few lines somebody would read first.

    The summary rather than the document. The whole postmortem is a row of its
    own and a page of its own; what an account needs is the paragraph a reader
    stops at - when and for how long, how bad, why, what was done and what is
    left - and a destination that wanted more has somewhere to send them.

    The summary as it is said off the page, without the labels that lead to
    the document's rows: an account has no rows for them to lead to. Not the
    root cause or the loss beside it, which the summary already says - the
    loss as a floor where the service was not seen back, which a figure said
    on its own would state as final. The cause in plain words is carried apart
    from the summary that contains it, as the part a reader scanning a list of
    endings is looking for.

    Every field is optional because the document's are: a postmortem written
    from an incident nobody recorded hours against is still a postmortem, and
    a zero here would claim a figure that was never measured.
    """

    kind: Literal["postmortem-written"] = "postmortem-written"
    # That the write-up was written, which rules nothing out -
    # left "may" as before, since False would change which rule-outs are dropped.
    MAY_RULE_OUT: ClassVar[bool] = True
    cause_in_plain_words: str | None = None
    executive_summary: str | None = None
    engineer_minutes: int | None = None


class ExecutiveSynopsisWritten(Event):
    """The executive synopsis was written, and waits to be sent.

    Carries no word of it. The synopsis shows what the response cost, and is
    for the people it is sent to; the account is read by everyone. A
    destination that sends it reads the stored synopsis itself.
    """

    kind: Literal["executive-synopsis-written"] = "executive-synopsis-written"
    # That the synopsis was written, which rules nothing out -
    # left "may" as before, since False would change which rule-outs are dropped.
    MAY_RULE_OUT: ClassVar[bool] = True


class ExecutiveSynopsisWithheld(Event):
    """The executive synopsis was given up, so nothing will be sent for it, and
    why - its overview could not be had. The reason names no figure: the model
    is never given an amount of pay, so nothing it wrote quotes one."""

    kind: Literal["executive-synopsis-withheld"] = "executive-synopsis-withheld"
    # That the synopsis was withheld, which rules nothing out -
    # left "may" as before, since False would change which rule-outs are dropped.
    MAY_RULE_OUT: ClassVar[bool] = True
    reason: str
