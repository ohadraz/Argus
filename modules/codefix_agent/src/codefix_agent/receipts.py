"""The names Code-Fix's receipts are filed under (spec §4 principle 6).

Every call out of the process is written to the replay log, with what was asked
and what came back, so a run can be examined later without reaching the
repository again. Code-Fix reads the repository in two ways - when the model
asks, and on its own: the branch's head, which every other read is made at, the
listing and the commit read's history for the opening, the index's freshness,
the code outside a patch, and the files as they ran - and each is a call to the
read tier all the same. And it writes twice, to the write tier: the branch the
fix is committed to, and the draft pull request.

The receipt itself is kept around each call by `core.replay.receipted`, one
place every call passes through, as the Investigator's dispatcher is for its
channels. What lives here is the vocabulary: the tiers' names for the calls
that are never offered to the model, and for the arguments they are asked by.
"""

from __future__ import annotations

from typing import Final

# The read tier's names for the four reads Code-Fix makes that are never
# offered to its model. The other four are offered, and named in `tools`.
CONTAINS_TOOL: Final = "branch_contains_revision"
INDEX_FRESHNESS_TOOL: Final = "get_repository_index_freshness"
CODE_OUTSIDE_TOOL: Final = "get_code_outside_the_patch"
BRANCH_HEAD_TOOL: Final = "get_branch_head"

# And the arguments those four are asked by that the four offered are not. The
# membership read is asked by `tools.REF_ARGUMENT`, the commit read, as the
# offered four are; only the head is asked of a branch by name.
BRANCH_ARGUMENT: Final = "branch"
REVISION_ARGUMENT: Final = "revision"
FILES_ARGUMENT: Final = "files"

# The write tier's names for the two writes a fix makes. Each is asked by
# keyword, so its receipt files every argument under its own name.
WRITE_BRANCH_TOOL: Final = "commit_to_new_branch"
OPEN_PULL_REQUEST_TOOL: Final = "open_pull_request"
