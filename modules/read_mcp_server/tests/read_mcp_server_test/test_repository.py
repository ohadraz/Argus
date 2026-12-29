"""Reading the Target Service's own source (spec §7.4, §12.1, §13).

The read tier's fourth channel, and the one Code-Fix localizes a fault in. What
files there are, and every line matching what the investigation named - each
scoped to the directories that hold the service, which is this module's own.
What the repository holds is the code host's answer and is asserted against
GitHub's wire shape in `code_host`; here it is a port answering with files.
"""

from __future__ import annotations

from typing import Any
from unittest.mock import create_autospec

import pytest
from argus_testkit.assertions import Assertion, all_of, an_error_was_raised, the_answer_was
from argus_testkit.scenario import Scenario, attempting
from code_host import CodeHostReads, RepositoryUnreadable
from fix_contract import CodeOutsideThePatch, CodeUse, SourceSearched
from read_mcp_server.outside_the_patch import code_outside_the_patch
from read_mcp_server.repository import (
    MOST_HITS_WORTH_ANSWERING,
    list_repository_files,
    read_code_outside_the_patch,
    search_repository,
)
from target_repository import SuiteNaming

from read_mcp_server_test.framework.builders import a_repository

# The repository that holds the service asked about.
SOME_REPOSITORY = "some-owner/some-service"
SOME_REF = "9abaec7"
DONT_CARE_REF = "main"


@pytest.mark.unit
def test_the_files_of_a_repository_are_listed_from_the_ref_asked_about() -> None:
    some_ref = "main"
    code = a_code_host_listing("src/io_shop/spend_summary.py", "src/io_shop/accounts.py")

    Scenario() \
        .when(
            lambda: list_repository_files(some_ref, a_repository(SOME_REPOSITORY), code=code)
        ) \
        .then(
            all_of(
                _the_files_listed_are(
                    ["src/io_shop/spend_summary.py", "src/io_shop/accounts.py"]
                ),
                _the_files_were_listed_at(code, SOME_REPOSITORY, some_ref)
            )
        )


@pytest.mark.unit
def test_only_the_service_s_own_source_is_listed() -> None:
    # A repository holds more than the service. This one carries the harness
    # that stages incidents against the shop, and a fix agent reading that is
    # reading the rig rather than the product - it learns how its own incidents
    # are generated, which is neither its business nor any help.
    #
    # Scoped by configuration rather than by a rule, because which directories
    # hold the service is a fact about a deployment: point Argus at a repository
    # that is nothing but the service and the whole of it is in scope.
    code = a_code_host_listing(
        "src/io_shop/spend_summary.py",
        "src/target_app/scenarios.py",
        "README.md"
    )

    Scenario() \
        .when(
            lambda: list_repository_files(
                DONT_CARE_REF, a_repository(source_paths=("src/io_shop",)), code=code
            )
        ) \
        .then(_the_files_listed_are(["src/io_shop/spend_summary.py"]))


@pytest.mark.unit
def test_a_deployment_that_scopes_nothing_sees_the_whole_repository() -> None:
    # The honest default. A repository that is only the service needs no scope,
    # and one configured with none must not quietly answer as though it had been
    # given an empty list of directories.
    code = a_code_host_listing("src/io_shop/spend_summary.py", "README.md")

    Scenario() \
        .when(
            lambda: list_repository_files(
                DONT_CARE_REF, a_repository(source_paths=()), code=code
            )
        ) \
        .then(_the_files_listed_are(
            ["src/io_shop/spend_summary.py", "README.md"]
        ))


@pytest.mark.unit
def test_a_listing_the_code_host_refused_is_refused_rather_than_empty() -> None:
    # A listing missing files reads as a repository without them.
    code = create_autospec(CodeHostReads, instance=True)
    code.files_at.side_effect = RepositoryUnreadable("listing truncated")

    Scenario() \
        .when(
            attempting(
                lambda: list_repository_files(DONT_CARE_REF, a_repository(), code=code)
            )
        ) \
        .then(an_error_was_raised(RepositoryUnreadable))


@pytest.mark.unit
def test_the_source_is_searched_for_what_the_investigation_named() -> None:
    # The whole reason this channel exists. Code-Fix is handed a cause - a flag
    # name, a function, a message - and without a way to ask where that appears
    # it can only open files by guessing at their names. It did: twelve turns
    # of reading, and it never reached the file the fault was in.
    the_flag = "monthly-spend-feature"
    code = a_code_host_whose_source_is({
        "src/io_shop/spend_summary.py": f"# ships behind the `{the_flag}` flag\n",
        "src/io_shop/accounts.py": "def accounts() -> None: ...\n"
    })

    Scenario() \
        .when(
            lambda: search_repository(the_flag, SOME_REF, a_repository(SOME_REPOSITORY),
                                      code=code)
        ) \
        .then(
            all_of(
                _the_source_was_read_at(code, SOME_REPOSITORY, SOME_REF),
                _exactly_these_files_matched(["src/io_shop/spend_summary.py"]),
                _a_hit_quotes(the_flag),
                _nothing_was_said_of_the_search()
            )
        )


@pytest.mark.unit
def test_a_hit_says_where_in_the_file_it_is() -> None:
    # A path alone sends the model back to reading the whole file, which is the
    # cost this tool exists to remove. The line number and the line itself are
    # what let it decide whether the file is worth opening at all.
    code = a_code_host_whose_source_is({
        "src/io_shop/spend_summary.py": "first\nsecond\nthe flag is here\nfourth\n"
    })

    Scenario() \
        .when(
            lambda: search_repository("the flag is here", DONT_CARE_REF, a_repository(),
                                      code=code)
        ) \
        .then(_a_hit_reads("src/io_shop/spend_summary.py:3: the flag is here"))


@pytest.mark.unit
@pytest.mark.parametrize("no_line_s_end", ["\f", "\v", "\u2028"],
                         ids=["a-form-feed", "a-vertical-tab", "a-line-separator"])
def test_a_hit_is_numbered_as_the_passages_of_the_index_are(no_line_s_end: str) -> None:
    # Both send the model to a line, so both count as the file's own parser does.
    code = a_code_host_whose_source_is({
        "src/io_shop/spend_summary.py": f"first{no_line_s_end}\nsecond\nthe flag is here\n"
    })

    Scenario() \
        .when(
            lambda: search_repository("the flag is here", DONT_CARE_REF, a_repository(),
                                      code=code)
        ) \
        .then(_a_hit_reads("src/io_shop/spend_summary.py:3: the flag is here"))


@pytest.mark.unit
def test_a_search_that_matches_nothing_is_an_answer_and_not_a_failure() -> None:
    # Unlike a listing that came back short, "that string is not in this
    # repository" is a fact about the repository and a useful one: it is how
    # the model learns the cause is not where it thought.
    code = a_code_host_whose_source_is({"src/io_shop/accounts.py": "nothing\n"})

    Scenario() \
        .when(
            lambda: search_repository("a string that is not there", DONT_CARE_REF,
                                      a_repository(), code=code)
        ) \
        .then(all_of(_exactly_these_files_matched([]),
                     _nothing_was_said_of_the_search()))


@pytest.mark.unit
def test_a_query_no_line_contains_as_written_is_looked_for_again_ignoring_case() -> None:
    # A name written from memory is often in another case than the code's, and
    # answered with nothing it is taken for one the code does not hold. Said to be
    # so, or the model goes on to look for a spelling that is not there.
    code = a_code_host_whose_source_is({
        "deploy/values.yaml": "targetCpuPercent: 70\n",
        "src/io_shop/accounts.py": "nothing\n"
    })

    Scenario() \
        .when(
            lambda: search_repository("cpu", DONT_CARE_REF, a_repository(), code=code)
        ) \
        .then(
            all_of(
                _the_hits_are(["deploy/values.yaml:1: targetCpuPercent: 70"]),
                _it_was_said_of_the_search(
                    "No line contains [cpu] as written. These do when case is ignored.")
            )
        )


@pytest.mark.unit
def test_a_query_found_as_written_is_not_looked_for_ignoring_case() -> None:
    # The name in its own case is the answer. A line that has it in another is
    # another name, and mixed in unsaid it is taken for the same one.
    code = a_code_host_whose_source_is({
        "src/io_shop/flags.py": "ENABLED = 1\nenabled = ENABLED\n",
        "src/io_shop/accounts.py": "enabled = True\n"
    })

    Scenario() \
        .when(
            lambda: search_repository("ENABLED", DONT_CARE_REF, a_repository(), code=code)
        ) \
        .then(
            all_of(
                _the_hits_are(["src/io_shop/flags.py:1: ENABLED = 1",
                               "src/io_shop/flags.py:2: enabled = ENABLED"]),
                _nothing_was_said_of_the_search()
            )
        )


@pytest.mark.unit
def test_a_query_matching_as_many_lines_as_are_listed_says_nothing_of_more() -> None:
    code = a_code_host_whose_source_is({
        "src/io_shop/flags.py": "flag\n" * MOST_HITS_WORTH_ANSWERING
    })

    Scenario() \
        .when(
            lambda: search_repository("flag", DONT_CARE_REF, a_repository(), code=code)
        ) \
        .then(
            all_of(
                _this_many_were_listed(MOST_HITS_WORTH_ANSWERING),
                _nothing_was_said_of_the_search()
            )
        )


@pytest.mark.unit
@pytest.mark.parametrize(("query", "said_first"), [
    pytest.param("flag", "", id="as-written"),
    pytest.param("FLAG", "No line contains [FLAG] as written. These do when case is ignored. ",
                 id="ignoring-case")
])
def test_a_query_matching_more_lines_than_are_listed_says_so_apart_from_them(
        query: str, said_first: str) -> None:
    # Listed as a match, the sentence would be one more line of the repository to
    # whoever reads it - and unsaid, the lines are taken for all there are.
    code = a_code_host_whose_source_is({
        "src/io_shop/flags.py": "flag\n" * (MOST_HITS_WORTH_ANSWERING + 1)
    })

    Scenario() \
        .when(
            lambda: search_repository(query, DONT_CARE_REF, a_repository(), code=code)
        ) \
        .then(
            all_of(
                _this_many_were_listed(MOST_HITS_WORTH_ANSWERING),
                _exactly_these_files_matched(["src/io_shop/flags.py"]),
                _it_was_said_of_the_search(
                    f"{said_first}More than {MOST_HITS_WORTH_ANSWERING} lines match, and only "
                    f"the first {MOST_HITS_WORTH_ANSWERING} are listed. Search for something "
                    f"narrower.")
            )
        )


@pytest.mark.unit
def test_a_repository_that_could_not_be_fetched_is_refused_rather_than_empty() -> None:
    # No matches and could-not-look are the same answer to a model and opposite
    # facts about the world. Silent, the second one teaches it the cause is not
    # in the code, which is the conclusion this whole change exists to stop
    # being reached by accident.
    code = create_autospec(CodeHostReads, instance=True)
    code.source_at.side_effect = RepositoryUnreadable("no route to host")

    Scenario() \
        .when(
            attempting(
                lambda: search_repository("dont care", DONT_CARE_REF, a_repository(),
                                          code=code)
            )
        ) \
        .then(an_error_was_raised(RepositoryUnreadable))


@pytest.mark.unit
def test_a_search_answers_only_from_the_service_s_own_source() -> None:
    # The same scope, and it matters more here: the harness describes in prose
    # what it stages, so a search for the cause finds the harness explaining the
    # cause. What comes back would be the answer rather than the evidence.
    code = a_code_host_whose_source_is({
        "src/io_shop/spend_summary.py": "the flag guards this\n",
        "src/target_app/scenarios.py": "the flag breaks the page on purpose\n"
    })

    Scenario() \
        .when(
            lambda: search_repository(
                "the flag",
                DONT_CARE_REF,
                a_repository(source_paths=("src/io_shop",)),
                code=code
            )
        ) \
        .then(_exactly_these_files_matched(["src/io_shop/spend_summary.py"]))


@pytest.mark.unit
def test_the_code_outside_a_patch_is_read_off_the_services_own_source_at_the_ref() -> None:
    # The rig that stages incidents is not where the patch's readers live, for
    # the reason a search does not answer from it.
    some_ref = "main"
    some_patch = {"src/io_shop/purchase_ledger.py": "def record(account): ...\n"}
    some_naming = SuiteNaming(("check_*.py",))
    some_service_source = {"src/io_shop/spend_summary.py": "def average(account): ...\n"}
    some_answer = CodeOutsideThePatch(
        uses=[CodeUse(name="month", path="src/io_shop/spend_summary.py", line=1,
                      function="average", does="returns it")],
        defined={"average": ["src/io_shop/spend_summary.py"]},
        gone={},
        unread=[]
    )
    code = a_code_host_whose_source_is({
        **some_service_source, "src/target_app/scenarios.py": "def stage(): ...\n"
    })
    analyse = create_autospec(code_outside_the_patch, return_value=some_answer)

    Scenario() \
        .when(
            lambda: read_code_outside_the_patch(
                some_patch,
                some_ref,
                a_repository(SOME_REPOSITORY, source_paths=("src/io_shop",),
                             suite_naming=some_naming),
                code=code,
                analyse=analyse
            )
        ) \
        .then(
            all_of(
                the_answer_was(some_answer),
                _the_source_was_read_at(code, SOME_REPOSITORY, some_ref),
                _the_analysis_was_given(analyse, some_service_source, some_patch, some_naming)
            )
        )


@pytest.mark.unit
def test_a_file_a_patch_replaces_is_read_wherever_it_is_in_the_repository() -> None:
    # No path is withheld from a patch, so a file outside the service's own
    # directories can be sent with its code left out like any other - and only
    # the file it replaces says so. The ones it does not replace stay unread.
    a_script = "scripts/rebuild_totals.py"
    some_source = "def rebuild(account): ...\n"
    some_patch = {a_script: "# unchanged\n"}
    some_naming = SuiteNaming(("check_*.py",))
    code = a_code_host_whose_source_is({
        a_script: some_source, "src/target_app/scenarios.py": "def stage(): ...\n"
    })
    analyse = create_autospec(
        code_outside_the_patch,
        return_value=CodeOutsideThePatch(uses=[], defined={}, gone={a_script: ["rebuild"]},
                                         unread=[])
    )

    Scenario() \
        .when(
            lambda: read_code_outside_the_patch(
                some_patch,
                DONT_CARE_REF,
                a_repository(SOME_REPOSITORY, source_paths=("src/io_shop",),
                             suite_naming=some_naming),
                code=code,
                analyse=analyse
            )
        ) \
        .then(_the_analysis_was_given(analyse, {a_script: some_source}, some_patch, some_naming))


@pytest.mark.unit
def test_what_the_service_does_with_a_file_replaced_outside_its_directories_is_said() -> None:
    # The service's code can call what a file outside its own directories defines,
    # and a sentence about those callers is as easy to get wrong.
    a_tool = "tools/pricing.py"
    a_page = "src/io_shop/page.py"
    code = a_code_host_whose_source_is({
        a_tool: "def scale(price):\n    return price\n",
        a_page: "from tools.pricing import scale\n\n\n"
                "def shown(price):\n    return scale(price)\n"
    })

    Scenario() \
        .when(
            lambda: read_code_outside_the_patch(
                {a_tool: "def scale(price):\n    return price * 2\n"},
                DONT_CARE_REF,
                a_repository(source_paths=("src/io_shop",)),
                code=code
            ).uses
        ) \
        .then(
            the_answer_was([CodeUse(name="scale", path=a_page, line=5, function="shown",
                                    does="calls it: return scale(price)")])
        )


@pytest.mark.unit
def test_the_code_outside_a_patch_that_could_not_be_read_is_refused_rather_than_empty() -> None:
    # No uses because none exist and no uses because nothing was read are
    # opposite facts, and the silent one tells Code-Fix nothing outside its
    # patch depends on what it changed.
    code = create_autospec(CodeHostReads, instance=True)
    code.source_at.side_effect = RepositoryUnreadable("no route to host")

    Scenario() \
        .when(
            attempting(
                lambda: read_code_outside_the_patch({}, DONT_CARE_REF, a_repository(),
                                                    code=code)
            )
        ) \
        .then(an_error_was_raised(RepositoryUnreadable))


def _the_files_were_listed_at(code: Any, repository: str, ref: str) -> Assertion[Any]:
    def assertion(_: Any) -> bool:
        made = code.files_at.call_args
        asked = (made.kwargs["repository"], made.args[0])

        if asked != (repository, ref):
            raise AssertionError(f"Expected the files listed of [{repository}] at [{ref}], "
                                 f"got [{asked[0]}] at [{asked[1]}].")

        return True

    return assertion


def _the_source_was_read_at(code: Any, repository: str, ref: str) -> Assertion[Any]:
    def assertion(_: Any) -> bool:
        made = code.source_at.call_args
        asked = (made.kwargs["repository"], made.args[0])

        if asked != (repository, ref):
            raise AssertionError(f"Expected the source read of [{repository}] at [{ref}], "
                                 f"got [{asked[0]}] at [{asked[1]}].")

        return True

    return assertion


def _the_analysis_was_given(analyse: Any,
                            source: dict[str, str],
                            patch: dict[str, str],
                            suite_naming: SuiteNaming) -> Assertion[Any]:
    def assertion(_: Any) -> bool:
        given = analyse.call_args.args

        if given != (source, patch, suite_naming):
            raise AssertionError(
                f"Expected the analysis given the service's own source {source}, "
                f"the patch {patch} and the naming {suite_naming}, got {given}."
            )

        return True

    return assertion


def _exactly_these_files_matched(paths: list[str]) -> Assertion[SourceSearched]:
    """Which files the cause appears in, which is what the model acts on."""
    def assertion(searched: SourceSearched) -> bool:
        matched = sorted({hit.split(":", 1)[0] for hit in searched.found or []})

        if matched != sorted(paths):
            raise AssertionError(f"Expected hits in {sorted(paths)}, got {matched}.")

        return True

    return assertion


def _a_hit_quotes(text: str) -> Assertion[SourceSearched]:
    """The matching line travels, so a file can be judged without opening it."""
    def assertion(searched: SourceSearched) -> bool:
        if not any(text in hit for hit in searched.found or []):
            raise AssertionError(f"Expected a hit quoting [{text}], got {searched.found}.")

        return True

    return assertion


def _a_hit_reads(expected: str) -> Assertion[SourceSearched]:
    """Path, line number and line - the shape a developer already reads."""
    def assertion(searched: SourceSearched) -> bool:
        if expected not in (searched.found or []):
            raise AssertionError(f"Expected a hit reading [{expected}], got {searched.found}.")

        return True

    return assertion


def _the_hits_are(expected: list[str]) -> Assertion[SourceSearched]:
    def assertion(searched: SourceSearched) -> bool:
        if searched.found != expected:
            raise AssertionError(f"Expected the hits {expected}, got {searched.found}.")

        return True

    return assertion


def _this_many_were_listed(expected: int) -> Assertion[SourceSearched]:
    def assertion(searched: SourceSearched) -> bool:
        listed = len(searched.found or [])

        if listed != expected:
            raise AssertionError(f"Expected [{expected}] hits listed, got [{listed}].")

        return True

    return assertion


def _it_was_said_of_the_search(expected: str) -> Assertion[SourceSearched]:
    """What the read tier says, which stands apart from what it found."""
    def assertion(searched: SourceSearched) -> bool:
        if searched.said != expected:
            raise AssertionError(f"Expected it said of the search [{expected}], "
                                 f"got [{searched.said}].")

        return True

    return assertion


def _nothing_was_said_of_the_search() -> Assertion[SourceSearched]:
    def assertion(searched: SourceSearched) -> bool:
        if searched.said is not None:
            raise AssertionError(f"Expected nothing said of the search, got [{searched.said}].")

        return True

    return assertion


def _the_files_listed_are(paths: list[str]) -> Assertion[Any]:
    def assertion(listed: Any) -> bool:
        if list(listed) != paths:
            raise AssertionError(f"Expected the files {paths}, got {list(listed)}.")

        return True

    return assertion


def a_code_host_listing(*paths: str) -> Any:
    """The code host's reads port, answering a listing with `paths`."""
    code = create_autospec(CodeHostReads, instance=True)
    code.files_at.return_value = list(paths)
    return code


def a_code_host_whose_source_is(files: dict[str, str]) -> Any:
    """The code host's reads port, answering the whole source with `files`.

    The seam this module actually has. Fetching an archive and unwrapping it
    belongs to the code host's adapter and is tested there; handing a real
    tarball to a search test would be exercising somebody else's unpacking to
    reach a subject that is only ever lines of text.
    """
    code = create_autospec(CodeHostReads, instance=True)
    code.source_at.return_value = files
    return code
