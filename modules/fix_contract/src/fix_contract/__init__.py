"""What Code-Fix claims, writes and proposes, and the pull request it becomes.

The agent that writes a fix, the walk that asks for one, the read tier that
shows the code around it, the write tier and the code host that open it, the
record that keeps its claim and every reader that says where it went have to
agree about its shape, and a shape kept inside one of them is one the others
install it to read. So it lives here, naming nothing else in the workspace: how
Code-Fix's turn ended, the fix as claimed before it is written and as proposed,
what a search of the source answered it, what it touches outside its own patch,
the pull request opened for it, the revision that was running when the alert fired
(`RevisionThatRan`), and what asking for a fix comes to (`FixAnswer`).
A caller names this package and nothing under it.
"""

from fix_contract.answer import (
    Declined,
    FixAnswer,
    NoRepository,
    NotAnswered,
    NotTaken,
    Stopped,
)
from fix_contract.fix import (
    ClaimedFix,
    ClaimFix,
    CodeOutsideThePatch,
    CodeUse,
    FileAsItRan,
    FixClaimed,
    FixOutcome,
    ProposedFix,
    SourceSearched,
)
from fix_contract.pull_request import (
    NOTHING_RECORDED_AFTER_IT_WAS_OPENED,
    OpenedPullRequest,
)
from fix_contract.what_ran import (
    RevisionThatRan,
)

__all__ = [
    "NOTHING_RECORDED_AFTER_IT_WAS_OPENED",
    "ClaimFix",
    "ClaimedFix",
    "CodeOutsideThePatch",
    "CodeUse",
    "Declined",
    "FileAsItRan",
    "FixAnswer",
    "FixClaimed",
    "FixOutcome",
    "NoRepository",
    "NotAnswered",
    "NotTaken",
    "OpenedPullRequest",
    "ProposedFix",
    "RevisionThatRan",
    "SourceSearched",
    "Stopped"
]
