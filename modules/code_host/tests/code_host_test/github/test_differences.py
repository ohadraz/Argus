"""What one deployment changed, read as the difference between two commits.

The evidence that tells a bad deployment from a broken configuration, and the
only evidence that does. Both arrive as a deployment, both move the same signals,
and both are put right by returning the deployment - what separates them is
whether the commit that landed touched source code or the values it shipped with,
which is a fact about a diff and about nothing else Argus retrieves.

Beside `comparing.py`'s question rather than inside it, because the two want
opposite things at the same ceiling. A catch-up pass handed three hundred files
must reconsider the repository entire, so it is told nothing can be said; an
investigation handed three hundred files has learned something worth acting on -
this deployment changed a great deal, source included - and being told nothing
would be worse than being told the first three hundred.

Every path, with no scope applied. The directories holding the service's own
source are what a search is narrowed to and are the wrong thing here: the
configuration a deployment ships lives outside the source tree by definition, so
a narrowed comparison hides the one file that answers the question - and hides it
as an empty answer, which reads as a deployment that changed nothing.
"""

from __future__ import annotations

from http import HTTPStatus
from typing import Any
from unittest.mock import Mock

import httpx2
import pytest
from argus_testkit.assertions import (
    Assertion,
    all_of,
    an_error_was_raised,
    the_error_mentioned,
)
from argus_testkit.scenario import Scenario, attempting
from code_host import ChangedFile, Relation, RepositoryUnreadable, SourceDifference
from code_host.github.comparing import MOST_FILES_A_COMPARISON_LISTS
from code_host.github.differences import COMPARISON_TIMEOUT_SECONDS, the_difference_between
from evidence_contract import FileStatus

from code_host_test.framework.refusals import a_refusal_of
from code_host_test.framework.requests import an_api_over, the_addresses_asked_of
from code_host_test.framework.settings import DONT_CARE_REPOSITORY, some_settings
from code_host_test.framework.waiting import it_waited_for_an_answer_for

THE_REVISION_DEPLOYED_BEFORE = "544cef36a8eaf45c5b030c3d5c21473d8176cef3"
THE_REVISION_DEPLOYED = "0d8e826225f0de73958a8a8dd3d867b2ae249e72"

DONT_CARE_BASE = THE_REVISION_DEPLOYED_BEFORE
DONT_CARE_HEAD = THE_REVISION_DEPLOYED

# The two shapes the whole channel exists to tell apart: a value that moved in a
# file the deployment carried, and source code that was rewritten.
THE_CONFIGURATION_FILE = "deploy/values-production.yaml"
THE_SOURCE_FILE = "src/io_shop/spend_summary.py"

THE_PORT_THAT_MOVED = (
    "@@ -24,4 +24,4 @@ cache:\n"
    "   host: cache.io-shop.svc.cluster.local\n"
    "-  port: 6379\n"
    "+  port: 6380\n"
)

SOME_PATCH = "@@ -1,3 +1,4 @@\n-    return cached\n+    return recomputed\n"

SOME_IMAGE = "src/target_app/assets/logo.png"

SOME_FILE_RENAMED_FROM = "src/io_shop/summaries.py"
SOME_FILE_RENAMED_TO = "src/io_shop/spending.py"

# A template rather than a path: the one test that uses it wants three hundred
# distinct files and cares about nothing else about them.
A_NUMBERED_MODULE = "src/io_shop/module_{number}.py"

# Where two lines of history part, for the deploys that are not ahead of what
# ran before them.
THE_MERGE_BASE = "a97029318f2d4c6b8e0a1c3e5f7092b4d6f8a0c2"

# A file the revision deployed before had and the one deployed does not: what a
# deploy back to an ancestor takes away, as the base's side of the comparison
# says it and as the deploy did it.
THE_SCRAPE_CONFIGURATION = "deploy/scrape.yaml"
THE_SCRAPE_ADDED = "@@ -0,0 +1,2 @@\n+scrape:\n+  port: metrics\n"
THE_SCRAPE_REMOVED = "@@ -1,2 +0,0 @@\n-scrape:\n-  port: metrics\n"

# The port that moved, put back: what a deploy took away when the base's side
# moved it.
THE_PORT_MOVED_BACK = (
    "@@ -24,4 +24,4 @@ cache:\n"
    "   host: cache.io-shop.svc.cluster.local\n"
    "-  port: 6380\n"
    "+  port: 6379\n"
)

# The same change to a file that ends with no newline, each way round: git says so
# under the line it is about, on both sides.
THE_PORT_THAT_MOVED_AT_THE_FILE_S_END = (
    "@@ -1 +1 @@\n"
    "-port: 6379\n"
    "\\ No newline at end of file\n"
    "+port: 6380\n"
    "\\ No newline at end of file"
)
THE_PORT_MOVED_BACK_AT_THE_FILE_S_END = (
    "@@ -1 +1 @@\n"
    "-port: 6380\n"
    "\\ No newline at end of file\n"
    "+port: 6379\n"
    "\\ No newline at end of file"
)


@pytest.mark.unit
def test_a_changed_file_comes_back_with_its_path_and_what_changed_in_it() -> None:
    # The patch is the whole point. A path alone leaves a reader inferring
    # configuration from a directory name, which is the inference that fails;
    # `port: 6379` becoming `port: 6380` is evidence instead of a cue.
    compared = a_comparison_of({
        "filename": THE_CONFIGURATION_FILE,
        "status": "modified",
        "patch": THE_PORT_THAT_MOVED
    })

    Scenario() \
        .when(
            lambda: the_difference_between(
                DONT_CARE_BASE,
                DONT_CARE_HEAD,
                some_settings(),
                github=an_api_over(compared),
                repository=DONT_CARE_REPOSITORY
            )
        ) \
        .then(all_of(
            _the_files_that_changed_are([THE_CONFIGURATION_FILE]),
            _the_change_to(THE_CONFIGURATION_FILE, was=THE_PORT_THAT_MOVED),
            _the_status_of(THE_CONFIGURATION_FILE, was=FileStatus.MODIFIED)
        ))


@pytest.mark.unit
@pytest.mark.parametrize(("as_github_says_it", "status"), [
    ("added", FileStatus.ADDED),
    ("removed", FileStatus.REMOVED),
    ("modified", FileStatus.MODIFIED),
    ("renamed", FileStatus.RENAMED),
    ("copied", FileStatus.COPIED),
    ("changed", FileStatus.CHANGED),
    ("unchanged", FileStatus.UNCHANGED)
])
def test_each_word_github_has_for_what_became_of_a_file_is_argus_s_own(
        as_github_says_it: str, status: FileStatus) -> None:
    # GitHub's list, whole: a word left out is a comparison refused that could have
    # been read.
    compared = a_comparison_of({"filename": THE_SOURCE_FILE, "status": as_github_says_it})

    Scenario() \
        .when(
            lambda: the_difference_between(
                DONT_CARE_BASE,
                DONT_CARE_HEAD,
                some_settings(),
                github=an_api_over(compared),
                repository=DONT_CARE_REPOSITORY
            )
        ) \
        .then(_the_status_of(THE_SOURCE_FILE, was=status))


@pytest.mark.unit
@pytest.mark.parametrize("went_back", [False, True], ids=["brought", "taken-away"])
def test_a_word_github_does_not_document_is_a_comparison_that_could_not_be_read(
        *, went_back: bool) -> None:
    # The word is what a model would read of that file. Passed on, it says something
    # nobody knows the meaning of, and left out, a file that changed is not named.
    a_file = {"filename": THE_SOURCE_FILE, "status": "dont-care-word"}
    compared = (two_comparisons({"status": "behind", "files": []},
                                {"status": "ahead", "files": [a_file]})
                if went_back else a_comparison_of(a_file))

    Scenario() \
        .when(
            attempting(
                lambda: the_difference_between(
                    DONT_CARE_BASE,
                    DONT_CARE_HEAD,
                    some_settings(),
                    github=an_api_over(compared),
                    repository=DONT_CARE_REPOSITORY
                )
            )
        ) \
        .then(all_of(
            an_error_was_raised(RepositoryUnreadable),
            the_error_mentioned("a status GitHub does not document")
        ))


@pytest.mark.unit
def test_what_a_deployment_changed_is_waited_for_longer_than_its_paths_alone() -> None:
    # Every patch is in the answer, so it is larger, and somebody is waiting for it.
    compared = a_comparison_of()

    Scenario() \
        .when(
            lambda: the_difference_between(
                DONT_CARE_BASE,
                DONT_CARE_HEAD,
                some_settings(),
                github=an_api_over(compared),
                repository=DONT_CARE_REPOSITORY
            )
        ) \
        .then(it_waited_for_an_answer_for(compared, COMPARISON_TIMEOUT_SECONDS))


@pytest.mark.unit
def test_a_file_outside_the_service_s_own_source_is_reported_like_any_other() -> None:
    # THE ONE THAT INVERTS THE ANSWER IF IT IS EVER GOT WRONG. The read tier
    # narrows what it searches and what it indexes to the directories holding
    # the service itself, and every deployment's configuration is outside them.
    # Narrowed here, the cache scenario's entire diagnosis disappears - and it
    # disappears as an empty comparison, which is not a weaker answer than the
    # truth but its opposite: the deployment changed nothing, so rule it out.
    compared = a_comparison_of({
        "filename": THE_CONFIGURATION_FILE,
        "status": "modified",
        "patch": THE_PORT_THAT_MOVED
    })

    Scenario() \
        .when(
            lambda: the_difference_between(
                DONT_CARE_BASE,
                DONT_CARE_HEAD,
                some_settings(),
                github=an_api_over(compared),
                repository=DONT_CARE_REPOSITORY
            )
        ) \
        .then(_the_files_that_changed_are([THE_CONFIGURATION_FILE]))


@pytest.mark.unit
def test_a_file_the_api_gave_no_patch_for_says_so_rather_than_reading_as_unchanged()\
        -> None:
    # A binary file, or a diff the API judged too large, arrives with every
    # other field and no `patch` at all. Read as an empty change, it says the
    # file was touched and nothing happened to it - and a reader weighing "did
    # any source change" would count it as a no.
    compared = a_comparison_of({"filename": SOME_IMAGE, "status": "modified"})

    Scenario() \
        .when(
            lambda: the_difference_between(
                DONT_CARE_BASE,
                DONT_CARE_HEAD,
                some_settings(),
                github=an_api_over(compared),
                repository=DONT_CARE_REPOSITORY
            )
        ) \
        .then(all_of(
            _the_files_that_changed_are([SOME_IMAGE]),
            _the_change_to(SOME_IMAGE, was=None)
        ))


@pytest.mark.unit
def test_a_renamed_file_names_where_it_was_as_well_as_where_it_is() -> None:
    # A rename is a deletion and an addition wearing one entry. Named only by
    # where the file went, a reader cannot tell a file that moved from one that
    # appeared - and the two say different things about what a deployment did.
    compared = a_comparison_of({
        "filename": SOME_FILE_RENAMED_TO,
        "status": "renamed",
        "previous_filename": SOME_FILE_RENAMED_FROM,
        "patch": SOME_PATCH
    })

    Scenario() \
        .when(
            lambda: the_difference_between(
                DONT_CARE_BASE,
                DONT_CARE_HEAD,
                some_settings(),
                github=an_api_over(compared),
                repository=DONT_CARE_REPOSITORY
            )
        ) \
        .then(all_of(
            _the_files_that_changed_are([SOME_FILE_RENAMED_TO]),
            _the_file_was_previously_at(SOME_FILE_RENAMED_TO, SOME_FILE_RENAMED_FROM)
        ))


@pytest.mark.unit
@pytest.mark.parametrize(("sent", "lines_changed"), [
    ({"changes": 0}, 0),
    ({"changes": 412}, 412),
    ({}, None),
    ({"changes": None}, None)
], ids=["none-changed", "many-changed", "no-count", "a-null-count"])
def test_how_many_lines_of_a_file_changed_is_as_github_counts_them(
        sent: dict[str, Any], lines_changed: int | None) -> None:
    # What tells a file that was only moved from one whose diff GitHub left out for its
    # size. A count that never came is not a count of none.
    compared = a_comparison_of({"filename": SOME_FILE_RENAMED_TO, "status": "renamed",
                                "previous_filename": SOME_FILE_RENAMED_FROM, **sent})

    Scenario() \
        .when(
            lambda: the_difference_between(
                DONT_CARE_BASE,
                DONT_CARE_HEAD,
                some_settings(),
                github=an_api_over(compared),
                repository=DONT_CARE_REPOSITORY
            )
        ) \
        .then(_the_lines_changed_in(SOME_FILE_RENAMED_TO, were=lines_changed))


@pytest.mark.unit
def test_two_commits_with_nothing_between_them_differ_in_no_file() -> None:
    # A real answer, and one an investigation acts on: this deployment changed
    # nothing, so it did not cause this. Distinct from the comparison that could
    # not be made, which is two tests below and means the opposite.
    compared = a_comparison_of()

    Scenario() \
        .when(
            lambda: the_difference_between(
                DONT_CARE_BASE,
                DONT_CARE_HEAD,
                some_settings(),
                github=an_api_over(compared),
                repository=DONT_CARE_REPOSITORY
            )
        ) \
        .then(all_of(
            _the_files_that_changed_are([]),
            _every_file_was_listed()
        ))


@pytest.mark.unit
def test_a_comparison_at_the_api_s_ceiling_says_there_were_more_than_it_listed()\
        -> None:
    # Where this parts company with `paths_changed_between`, deliberately. That
    # one answers "I cannot say", because a pass that indexed three hundred of a
    # thousand files would record the index as current over passages nobody
    # updated. An investigation has no such trap: three hundred files is itself
    # the finding - this deployment changed a great deal - and refusing to say so
    # would throw away the answer to keep a purity nothing here needs.
    compared = a_comparison_of(*(
        {
            "filename": A_NUMBERED_MODULE.format(number=number),
            "status": "modified",
            "patch": SOME_PATCH
        }
        for number in range(MOST_FILES_A_COMPARISON_LISTS)
    ))

    Scenario() \
        .when(
            lambda: the_difference_between(
                DONT_CARE_BASE,
                DONT_CARE_HEAD,
                some_settings(),
                github=an_api_over(compared),
                repository=DONT_CARE_REPOSITORY
            )
        ) \
        .then(all_of(
            _there_were_more_files_than_were_listed(),
            _this_many_files_were_listed(MOST_FILES_A_COMPARISON_LISTS)
        ))


@pytest.mark.unit
def test_a_comparison_within_the_ceiling_says_every_file_was_listed() -> None:
    # The other side of the flag, and the reason it is a flag rather than a
    # count: a reader has to be able to tell a complete answer from a cut-off
    # one, and a short list is what both look like.
    compared = a_comparison_of({
        "filename": THE_SOURCE_FILE,
        "status": "modified",
        "patch": SOME_PATCH
    })

    Scenario() \
        .when(
            lambda: the_difference_between(
                DONT_CARE_BASE,
                DONT_CARE_HEAD,
                some_settings(),
                github=an_api_over(compared),
                repository=DONT_CARE_REPOSITORY
            )
        ) \
        .then(_every_file_was_listed())


@pytest.mark.unit
def test_a_comparison_that_could_not_be_made_raises() -> None:
    # Not an empty difference. "This deployment changed nothing" rules the
    # deployment out as a cause, and a repository nobody could reach supports no
    # such conclusion - it must not arrive looking like one that does.
    refused = Mock()
    refused.side_effect = httpx2.ConnectError("no route to host")

    Scenario() \
        .when(
            attempting(
                lambda: the_difference_between(
                    DONT_CARE_BASE,
                    DONT_CARE_HEAD,
                    some_settings(),
                    github=an_api_over(refused),
                    repository=DONT_CARE_REPOSITORY
                )
            )
        ) \
        .then(an_error_was_raised(RepositoryUnreadable))


@pytest.mark.unit
def test_a_deployment_the_repository_holds_no_commit_of_is_refused_and_says_so() -> None:
    # The catch-up pass reads the same answer as "reconsider everything". Here it is a
    # deployment whose change nobody can read, and whoever weighs it is told why.
    unheld = a_refusal_of(HTTPStatus.NOT_FOUND)

    Scenario() \
        .when(
            attempting(
                lambda: the_difference_between(
                    DONT_CARE_BASE,
                    DONT_CARE_HEAD,
                    some_settings(),
                    github=an_api_over(unheld),
                    repository=DONT_CARE_REPOSITORY
                )
            )
        ) \
        .then(all_of(
            an_error_was_raised(RepositoryUnreadable),
            the_error_mentioned("the repository holds no commit by one of those names")
        ))


@pytest.mark.unit
def test_the_comparison_asked_for_is_the_one_between_the_two_commits() -> None:
    # Ordered, and it matters: reversed, the difference describes putting the
    # deployment back rather than making it - and a port that moved reads as a
    # port that was fixed.
    compared = a_comparison_of()

    Scenario() \
        .when(
            lambda: the_difference_between(
                THE_REVISION_DEPLOYED_BEFORE,
                THE_REVISION_DEPLOYED,
                some_settings(),
                github=an_api_over(compared),
                repository=DONT_CARE_REPOSITORY
            )
        ) \
        .then(_the_request_ended_with(
            compared,
            f"/compare/{THE_REVISION_DEPLOYED_BEFORE}...{THE_REVISION_DEPLOYED}"
        ))


@pytest.mark.unit
def test_the_difference_names_the_two_revisions_it_was_taken_between() -> None:
    # Carried in the answer rather than left with whoever asked. What a model
    # reads is this difference, and a diff that does not say what it is a diff
    # of is one the model has to trust it was handed correctly.
    compared = a_comparison_of()

    Scenario() \
        .when(
            lambda: the_difference_between(
                THE_REVISION_DEPLOYED_BEFORE,
                THE_REVISION_DEPLOYED,
                some_settings(),
                github=an_api_over(compared),
                repository=DONT_CARE_REPOSITORY
            )
        ) \
        .then(_the_revisions_compared_were(
            base=THE_REVISION_DEPLOYED_BEFORE, head=THE_REVISION_DEPLOYED
        ))


@pytest.mark.unit
def test_a_deploy_back_to_an_earlier_revision_says_what_it_took_away() -> None:
    # A comparison lists what the head added since the two commits parted, and
    # a deploy back to an ancestor added nothing - so it read as a deploy that
    # changed no file at all, and ruled itself out. What it took away is what
    # the base added, asked the other way round and read as the deploy did it.
    compared = two_comparisons(
        {"status": "behind", "merge_base_commit": {"sha": THE_REVISION_DEPLOYED},
         "files": []},
        {"status": "ahead", "merge_base_commit": {"sha": THE_REVISION_DEPLOYED},
         "files": [{"filename": THE_SCRAPE_CONFIGURATION, "status": "added",
                    "patch": THE_SCRAPE_ADDED}]})

    Scenario() \
        .when(
            lambda: the_difference_between(
                THE_REVISION_DEPLOYED_BEFORE,
                THE_REVISION_DEPLOYED,
                some_settings(),
                github=an_api_over(compared),
                repository=DONT_CARE_REPOSITORY
            )
        ) \
        .then(all_of(
            _the_files_that_changed_are([]),
            _the_relation_was(Relation.BEHIND),
            _what_was_taken_away_is([ChangedFile(path=THE_SCRAPE_CONFIGURATION,
                                                 status=FileStatus.REMOVED,
                                                 patch=THE_SCRAPE_REMOVED)]),
            _the_request_ended_with(
                compared,
                f"/compare/{THE_REVISION_DEPLOYED}...{THE_REVISION_DEPLOYED_BEFORE}")
        ))


@pytest.mark.unit
def test_a_deploy_from_another_line_says_what_it_brought_and_what_it_took_away() -> None:
    # Cut from before the revision that ran, a deploy brings its own side and
    # takes away the other's, and listed by its own side alone it was half of
    # what changed. Each change taken away reads in the deploy's direction: as
    # the base's side wrote it, a port the deploy put back reads as one moved.
    compared = two_comparisons(
        {"status": "diverged", "merge_base_commit": {"sha": THE_MERGE_BASE},
         "files": [{"filename": THE_SOURCE_FILE, "status": "modified", "patch": SOME_PATCH}]},
        {"status": "diverged", "merge_base_commit": {"sha": THE_MERGE_BASE},
         "files": [{"filename": THE_CONFIGURATION_FILE, "status": "modified",
                    "patch": THE_PORT_THAT_MOVED}]})

    Scenario() \
        .when(
            lambda: the_difference_between(
                DONT_CARE_BASE,
                DONT_CARE_HEAD,
                some_settings(),
                github=an_api_over(compared),
                repository=DONT_CARE_REPOSITORY
            )
        ) \
        .then(all_of(
            _the_files_that_changed_are([THE_SOURCE_FILE]),
            _the_relation_was(Relation.DIVERGED),
            _the_merge_base_was(THE_MERGE_BASE),
            _what_was_taken_away_is([ChangedFile(path=THE_CONFIGURATION_FILE,
                                                 status=FileStatus.MODIFIED,
                                                 patch=THE_PORT_MOVED_BACK)])
        ))


@pytest.mark.unit
def test_a_no_newline_note_on_the_side_taken_away_stays_under_its_own_line() -> None:
    # Turned round, the two lines change places. A note left where it was reads
    # as said of the other line, or of no line at all, and the patch is not one
    # git would write.
    compared = two_comparisons(
        {"status": "behind", "merge_base_commit": {"sha": DONT_CARE_HEAD}, "files": []},
        {"status": "ahead", "merge_base_commit": {"sha": DONT_CARE_HEAD},
         "files": [{"filename": THE_CONFIGURATION_FILE, "status": "modified",
                    "patch": THE_PORT_THAT_MOVED_AT_THE_FILE_S_END}]})

    Scenario() \
        .when(
            lambda: the_difference_between(
                DONT_CARE_BASE,
                DONT_CARE_HEAD,
                some_settings(),
                github=an_api_over(compared),
                repository=DONT_CARE_REPOSITORY
            )
        ) \
        .then(
            _what_was_taken_away_is([ChangedFile(path=THE_CONFIGURATION_FILE,
                                                 status=FileStatus.MODIFIED,
                                                 patch=THE_PORT_MOVED_BACK_AT_THE_FILE_S_END)])
        )


@pytest.mark.unit
def test_a_file_renamed_on_the_side_taken_away_is_renamed_back() -> None:
    # The base's side moved it; the deploy moved it back to where it was. As many lines
    # changed one way as the other.
    compared = two_comparisons(
        {"status": "behind", "merge_base_commit": {"sha": DONT_CARE_HEAD}, "files": []},
        {"status": "ahead", "merge_base_commit": {"sha": DONT_CARE_HEAD},
         "files": [{"filename": SOME_FILE_RENAMED_TO, "status": "renamed",
                    "previous_filename": SOME_FILE_RENAMED_FROM, "changes": 0}]})

    Scenario() \
        .when(
            lambda: the_difference_between(
                DONT_CARE_BASE,
                DONT_CARE_HEAD,
                some_settings(),
                github=an_api_over(compared),
                repository=DONT_CARE_REPOSITORY
            )
        ) \
        .then(
            _what_was_taken_away_is([ChangedFile(path=SOME_FILE_RENAMED_FROM,
                                                 status=FileStatus.RENAMED,
                                                 previous_path=SOME_FILE_RENAMED_TO,
                                                 lines_changed=0)])
        )


@pytest.mark.unit
def test_a_file_copied_on_the_side_taken_away_is_removed_with_where_it_was_copied_from(
) -> None:
    # The deploy does not have the copy, so it removed it. The comparison's
    # patch is how the copy differed from its source, not what the copy held,
    # so turned round it is no removal: none is carried, and the source is,
    # for whoever has to say why there is no diff.
    compared = two_comparisons(
        {"status": "behind", "merge_base_commit": {"sha": DONT_CARE_HEAD}, "files": []},
        {"status": "ahead", "merge_base_commit": {"sha": DONT_CARE_HEAD},
         "files": [{"filename": SOME_FILE_RENAMED_TO, "status": "copied",
                    "previous_filename": SOME_FILE_RENAMED_FROM, "patch": SOME_PATCH}]})

    Scenario() \
        .when(
            lambda: the_difference_between(
                DONT_CARE_BASE,
                DONT_CARE_HEAD,
                some_settings(),
                github=an_api_over(compared),
                repository=DONT_CARE_REPOSITORY
            )
        ) \
        .then(
            _what_was_taken_away_is([ChangedFile(path=SOME_FILE_RENAMED_TO,
                                                 status=FileStatus.REMOVED,
                                                 copied_from=SOME_FILE_RENAMED_FROM)])
        )


@pytest.mark.unit
def test_a_deploy_ahead_of_what_ran_before_it_is_one_comparison_and_takes_nothing_away(
) -> None:
    # The ordinary deploy: everything the base had, the head has too.
    compared = a_comparison_of({
        "filename": THE_SOURCE_FILE,
        "status": "modified",
        "patch": SOME_PATCH
    })

    Scenario() \
        .when(
            lambda: the_difference_between(
                DONT_CARE_BASE,
                DONT_CARE_HEAD,
                some_settings(),
                github=an_api_over(compared),
                repository=DONT_CARE_REPOSITORY
            )
        ) \
        .then(all_of(
            _the_relation_was(Relation.AHEAD),
            _what_was_taken_away_is([]),
            _only_one_comparison_was_asked(compared)
        ))


@pytest.mark.unit
def test_a_side_taken_away_at_the_api_s_ceiling_says_there_were_more_than_it_listed(
) -> None:
    # Either side can be cut off, and either one cut off is a change listed
    # short.
    compared = two_comparisons(
        {"status": "behind", "merge_base_commit": {"sha": DONT_CARE_HEAD}, "files": []},
        {"status": "ahead", "merge_base_commit": {"sha": DONT_CARE_HEAD},
         "files": [{"filename": A_NUMBERED_MODULE.format(number=number),
                    "status": "modified", "patch": SOME_PATCH}
                   for number in range(MOST_FILES_A_COMPARISON_LISTS)]})

    Scenario() \
        .when(
            lambda: the_difference_between(
                DONT_CARE_BASE,
                DONT_CARE_HEAD,
                some_settings(),
                github=an_api_over(compared),
                repository=DONT_CARE_REPOSITORY
            )
        ) \
        .then(
            _there_were_more_files_than_were_listed()
        )


@pytest.mark.unit
@pytest.mark.parametrize(("answer", "place"), [
    ({"files": []}, "status"),
    ({"status": None, "files": []}, "status"),
    ({"status": "ahead", "files": [{"status": "modified"}]}, "files.0.filename"),
    ({"status": "ahead", "files": [{"filename": None, "status": "modified"}]},
     "files.0.filename"),
    ({"status": "ahead", "files": [{"filename": THE_SOURCE_FILE}]}, "files.0.status"),
    ({"status": "ahead", "files": [{"filename": THE_SOURCE_FILE, "status": None}]},
     "files.0.status")
], ids=["no-relation", "a-null-relation", "a-file-with-no-name", "a-file-with-a-null-name",
        "a-file-with-no-status", "a-file-with-a-null-status"])
def test_a_comparison_missing_what_it_is_read_by_is_refused(answer: dict[str, Any],
                                                            place: str) -> None:
    # A deploy back whose answer never says it went back reads as one that
    # changed nothing, and a null name as a file called `None`, which a model
    # could go and open.
    compared = Mock()
    compared.return_value = httpx2.Response(status_code=200, json=answer)

    Scenario() \
        .when(
            attempting(
                lambda: the_difference_between(
                    DONT_CARE_BASE,
                    DONT_CARE_HEAD,
                    some_settings(),
                    github=an_api_over(compared),
                    repository=DONT_CARE_REPOSITORY
                )
            )
        ) \
        .then(all_of(
            an_error_was_raised(RepositoryUnreadable),
            the_error_mentioned(f"GitHub's answer is not in the shape it documents at {place}")
        ))


@pytest.mark.unit
def test_a_merge_base_with_no_commit_id_is_refused() -> None:
    # A merge base GitHub left out is not known. One it sent without its id is broken,
    # and read as not known it would hide that.
    compared = Mock()
    compared.return_value = httpx2.Response(
        status_code=200, json={"status": "ahead", "merge_base_commit": {}, "files": []})

    Scenario() \
        .when(
            attempting(
                lambda: the_difference_between(
                    DONT_CARE_BASE,
                    DONT_CARE_HEAD,
                    some_settings(),
                    github=an_api_over(compared),
                    repository=DONT_CARE_REPOSITORY
                )
            )
        ) \
        .then(all_of(
            an_error_was_raised(RepositoryUnreadable),
            the_error_mentioned("GitHub's answer is not in the shape it documents at "
                                "merge_base_commit.sha")
        ))


@pytest.mark.unit
def test_a_patch_that_is_not_text_is_refused() -> None:
    # GitHub draws no patch of some files, and leaves the field out for them.
    # Read as one of those, a file whose change arrived broken is said to have
    # changed in a way nobody can see.
    compared = Mock()
    compared.return_value = httpx2.Response(status_code=200, json={
        "status": "ahead",
        "files": [{"filename": THE_SOURCE_FILE, "status": "modified", "patch": [SOME_PATCH]}]})

    Scenario() \
        .when(
            attempting(
                lambda: the_difference_between(
                    DONT_CARE_BASE,
                    DONT_CARE_HEAD,
                    some_settings(),
                    github=an_api_over(compared),
                    repository=DONT_CARE_REPOSITORY
                )
            )
        ) \
        .then(all_of(
            an_error_was_raised(RepositoryUnreadable),
            the_error_mentioned("GitHub's answer is not in the shape it documents at "
                                "files.0.patch")
        ))


@pytest.mark.unit
@pytest.mark.parametrize(("first", "second"), [
    ({"status": "ahead"}, {}),
    ({"status": "diverged"}, {"status": "diverged", "files": []}),
    ({"status": "behind", "files": []}, {"status": "ahead"})
], ids=["ahead", "diverged", "the-side-taken-away"])
def test_a_comparison_with_no_list_of_files_says_a_side_was_not_listed(
        first: dict[str, Any], second: dict[str, Any]) -> None:
    # GitHub may leave the list out, which is not a list of none: taken for one,
    # the deploy changed nothing and is ruled out as the cause. Nor is it a list
    # cut off, which says a great deal changed.
    compared = two_comparisons(first, second)

    Scenario() \
        .when(
            lambda: the_difference_between(
                DONT_CARE_BASE,
                DONT_CARE_HEAD,
                some_settings(),
                github=an_api_over(compared),
                repository=DONT_CARE_REPOSITORY
            )
        ) \
        .then(all_of(
            _the_files_that_changed_are([]),
            _what_was_taken_away_is([]),
            _a_side_was_not_listed(),
            _no_list_was_cut_off()
        ))


@pytest.mark.unit
def test_a_deploy_that_went_back_brought_nothing_with_no_list_to_say_so() -> None:
    # A head behind its base changed nothing since the two parted. Read as not
    # known, a deploy whose every file was listed is said to have more.
    compared = two_comparisons(
        {"status": "behind"},
        {"status": "ahead",
         "files": [{"filename": THE_SOURCE_FILE, "status": "modified"}]}
    )

    Scenario() \
        .when(
            lambda: the_difference_between(
                DONT_CARE_BASE,
                DONT_CARE_HEAD,
                some_settings(),
                github=an_api_over(compared),
                repository=DONT_CARE_REPOSITORY
            )
        ) \
        .then(all_of(
            _the_files_that_changed_are([]),
            _what_was_taken_away_is([
                ChangedFile(path=THE_SOURCE_FILE, status=FileStatus.MODIFIED)
            ]),
            _every_file_was_listed()
        ))


@pytest.mark.unit
def test_a_commit_compared_with_itself_lists_every_file_with_no_list_to_say_so() -> None:
    compared = Mock()
    compared.return_value = httpx2.Response(status_code=200, json={"status": "identical"})

    Scenario() \
        .when(
            lambda: the_difference_between(
                THE_REVISION_DEPLOYED,
                THE_REVISION_DEPLOYED,
                some_settings(),
                github=an_api_over(compared),
                repository=DONT_CARE_REPOSITORY
            )
        ) \
        .then(all_of(
            _the_files_that_changed_are([]),
            _every_file_was_listed()
        ))


@pytest.mark.unit
@pytest.mark.parametrize(("first", "second"), [
    ({"status": "ahead", "files": None}, {}),
    ({"status": "ahead", "files": {}}, {}),
    ({"status": "behind", "files": []}, {"status": "ahead", "files": None})
], ids=["a-null", "an-object", "a-null-on-the-side-taken-away"])
def test_a_comparison_whose_files_are_no_list_is_refused(first: dict[str, Any],
                                                         second: dict[str, Any]) -> None:
    # A list GitHub left out is documented; anything else in its place is not.
    compared = two_comparisons(first, second)

    Scenario() \
        .when(
            attempting(
                lambda: the_difference_between(
                    DONT_CARE_BASE,
                    DONT_CARE_HEAD,
                    some_settings(),
                    github=an_api_over(compared),
                    repository=DONT_CARE_REPOSITORY
                )
            )
        ) \
        .then(all_of(
            an_error_was_raised(RepositoryUnreadable),
            the_error_mentioned("GitHub's answer is not in the shape it documents at files")
        ))


def _the_files_that_changed_are(paths: list[str]) -> Assertion[SourceDifference]:
    """Which files the deployment touched, and no others."""
    def assertion(difference: SourceDifference) -> bool:
        changed = sorted(changed_file.path for changed_file in difference.files)

        if changed != sorted(paths):
            raise AssertionError(
                f"Expected the deployment to have changed {sorted(paths)}, and it "
                f"reports {changed}."
            )

        return True

    return assertion


def _the_change_to(path: str, was: str | None) -> Assertion[SourceDifference]:
    """What happened inside one file, as the difference carries it."""
    def assertion(difference: SourceDifference) -> bool:
        carried = _the_entry_for(path, difference).patch

        if carried != was:
            raise AssertionError(
                f"Expected the change to [{path}] to be [{was}], and it is "
                f"[{carried}]."
            )

        return True

    return assertion


def _the_status_of(path: str, was: FileStatus) -> Assertion[SourceDifference]:
    """Whether the file was added, changed, removed or moved."""
    def assertion(difference: SourceDifference) -> bool:
        reported = _the_entry_for(path, difference).status

        if reported is not was:
            raise AssertionError(
                f"Expected [{path}] to be reported as [{was}], and it is "
                f"reported as [{reported}]."
            )

        return True

    return assertion


def _the_lines_changed_in(path: str, were: int | None) -> Assertion[SourceDifference]:
    """How many lines of the file the host counts as changed, if it says."""
    def assertion(difference: SourceDifference) -> bool:
        counted = _the_entry_for(path, difference).lines_changed

        if counted != were:
            raise AssertionError(
                f"Expected [{were}] lines of [{path}] to be counted as changed, got "
                f"[{counted}]."
            )

        return True

    return assertion


def _the_file_was_previously_at(path: str,
                                previous_path: str) -> Assertion[SourceDifference]:
    """Where a file that moved used to be."""
    def assertion(difference: SourceDifference) -> bool:
        was_at = _the_entry_for(path, difference).previous_path

        if was_at != previous_path:
            raise AssertionError(
                f"Expected [{path}] to say it was previously at "
                f"[{previous_path}], and it says [{was_at}]."
            )

        return True

    return assertion


def _there_were_more_files_than_were_listed() -> Assertion[SourceDifference]:
    """The answer saying it is the first of the change rather than all of it."""
    def assertion(difference: SourceDifference) -> bool:
        if not difference.more_files_than_listed:
            raise AssertionError(
                "Expected the difference to report that more files changed than "
                "it listed, and it reports itself as the whole change - so a "
                "deployment that rewrote a repository reads as one that touched "
                "the handful of files that happened to fit."
            )

        return True

    return assertion


def _every_file_was_listed() -> Assertion[SourceDifference]:
    """The answer saying it is the whole change."""
    def assertion(difference: SourceDifference) -> bool:
        if difference.more_files_than_listed or difference.has_an_unlisted_side:
            raise AssertionError(
                f"Expected the difference to report itself as the whole change, "
                f"and it reports more files than it listed "
                f"[{difference.more_files_than_listed}], and a side with no list "
                f"[{difference.has_an_unlisted_side}]."
            )

        return True

    return assertion


def _a_side_was_not_listed() -> Assertion[SourceDifference]:
    """The answer saying a list of files never came."""
    def assertion(difference: SourceDifference) -> bool:
        if not difference.has_an_unlisted_side:
            raise AssertionError(
                "Expected the difference to report a side it was sent no list of "
                "files for, and it reports every side as listed."
            )

        return True

    return assertion


def _no_list_was_cut_off() -> Assertion[SourceDifference]:
    """The answer not claiming that a great deal changed."""
    def assertion(difference: SourceDifference) -> bool:
        if difference.more_files_than_listed:
            raise AssertionError(
                "Expected no list to be reported as cut off, and the difference "
                "reports that more files changed than it listed."
            )

        return True

    return assertion


def _this_many_files_were_listed(expected: int) -> Assertion[SourceDifference]:
    """How many entries survived, where the paths themselves do not matter."""
    def assertion(difference: SourceDifference) -> bool:
        if len(difference.files) != expected:
            raise AssertionError(
                f"Expected [{expected}] changed files, got "
                f"[{len(difference.files)}]."
            )

        return True

    return assertion


def _the_revisions_compared_were(base: str,
                                 head: str) -> Assertion[SourceDifference]:
    """What the difference says it is a difference of."""
    def assertion(difference: SourceDifference) -> bool:
        if (difference.base, difference.head) != (base, head):
            raise AssertionError(
                f"Expected a difference between [{base}] and [{head}], and it "
                f"reports one between [{difference.base}] and "
                f"[{difference.head}]."
            )

        return True

    return assertion


def _the_relation_was(expected: Relation) -> Assertion[SourceDifference]:
    """How the deployed revision stands to the one before it, as Argus's own
    word for GitHub's."""
    def assertion(difference: SourceDifference) -> bool:
        if difference.relation is not expected:
            raise AssertionError(
                f"Expected the revision deployed to be [{expected}] of the one before "
                f"it, and the difference says [{difference.relation}]."
            )

        return True

    return assertion


def _the_merge_base_was(expected: str) -> Assertion[SourceDifference]:
    """Where the two lines of history part."""
    def assertion(difference: SourceDifference) -> bool:
        if difference.merge_base != expected:
            raise AssertionError(
                f"Expected the two revisions to part at [{expected}], and the "
                f"difference says [{difference.merge_base}]."
            )

        return True

    return assertion


def _what_was_taken_away_is(expected: list[ChangedFile]) -> Assertion[SourceDifference]:
    """What the revision before had that the one deployed does not, read as the
    deploy did it."""
    def assertion(difference: SourceDifference) -> bool:
        if list(difference.taken_away) != expected:
            raise AssertionError(
                f"Expected the deploy to have taken away {expected}, and the "
                f"difference says {list(difference.taken_away)}."
            )

        return True

    return assertion


def _the_request_ended_with(compared: Mock,
                            path: str) -> Assertion[SourceDifference]:
    def assertion(dont_care_difference: SourceDifference) -> bool:
        addressed = the_addresses_asked_of(compared)

        if not any(url.endswith(path) for url in addressed):
            raise AssertionError(
                f"Expected a request ending [{path}], got {addressed}."
            )

        return True

    return assertion


def _the_entry_for(path: str, difference: SourceDifference) -> ChangedFile:
    """The one entry a per-file assertion is about.

    Raises rather than returning nothing for a path that is not in the
    difference: the assertion calling this has already been told which files
    changed by the assertion beside it, so a missing entry here is a test whose
    two halves disagree, and saying so beats a comparison against `None`.
    """
    for changed_file in difference.files:
        if changed_file.path == path:
            return changed_file

    raise AssertionError(
        f"Expected the difference to hold an entry for [{path}], and it holds "
        f"entries for "
        f"{[changed_file.path for changed_file in difference.files]}."
    )


def a_comparison_of(*files: dict[str, str]) -> Mock:
    """GitHub's answer for two commits, the second ahead of the first, carrying
    the entries it lists."""
    compared = Mock()
    compared.return_value = httpx2.Response(
        status_code=200,
        json={"status": "ahead", "files": list(files)}
    )

    return compared


def two_comparisons(first: dict[str, Any], second: dict[str, Any]) -> Mock:
    """GitHub's answers for the comparison asked, then for the same two commits
    the other way round."""
    compared = Mock()
    compared.side_effect = [
        httpx2.Response(status_code=200, json=answer)
        for answer in (first, second)
    ]

    return compared


def _only_one_comparison_was_asked(compared: Mock) -> Assertion[Any]:
    def assertion(dont_care_result: Any) -> bool:
        if compared.call_count != 1:
            raise AssertionError(
                f"Expected one comparison, and {compared.call_count} were asked: "
                f"{the_addresses_asked_of(compared)}."
            )

        return True

    return assertion
