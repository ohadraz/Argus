"""Which recorded change did what a candidate blames: the one rule the Mitigator and
the write-up both ask.

`the_deploys_that_carried` answers with every deploy whose own diff carries the setting
or the file a candidate blamed, `the_diffs_that_carry` the same of the diffs alone,
where the deploys may not be known, and `names_the_change` whether the candidate names a
change outright. `the_file_and_key` reads a subject as the file it names and the key in
it. A candidate is handed as whatever holds its three facts (`Blamed`). When the incident
began is not decided here: the caller hands in the moment a deploy must have come by.
"""

from __future__ import annotations

from change_attribution.carrying import (
    Blamed,
    names_the_change,
    the_deploys_that_carried,
    the_diffs_that_carry,
    the_file_and_key,
)

__all__ = [
    "Blamed",
    "names_the_change",
    "the_deploys_that_carried",
    "the_diffs_that_carry",
    "the_file_and_key",
]
