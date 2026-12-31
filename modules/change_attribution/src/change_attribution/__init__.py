"""Which recorded change did what a candidate blames: the one rule the Mitigator and
the write-up both ask.

`the_deploys_that_carried` answers with every deploy whose own diff carries the setting
or the file a candidate blamed, `the_diffs_that_carry` the same of the diffs alone,
where the deploys may not be known, and `the_changes_named` with every change the
candidate names outright, a deployed commit by its start too (`the_change_it_is`).
`the_first_of_each_run` leaves out the syncs that changed nothing. `the_file_and_key` reads
a subject as the file it names and the key in it. A candidate is handed as whatever holds
its three facts (`Blamed`). When the incident began is not decided here: the caller hands
in the moment a deploy must have come by.
"""

from __future__ import annotations

from change_attribution.carrying import (
    Blamed,
    the_change_it_is,
    the_changes_named,
    the_deploys_that_carried,
    the_diffs_that_carry,
    the_file_and_key,
    the_first_of_each_run,
)

__all__ = [
    "Blamed",
    "the_change_it_is",
    "the_changes_named",
    "the_deploys_that_carried",
    "the_diffs_that_carry",
    "the_file_and_key",
    "the_first_of_each_run",
]
