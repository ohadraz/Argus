"""Finding the Target Service's code by describing what it does (spec §7.4, §11).

The repository channel's third tool, and the only one that does not need the
cause to have a name. Substring search turns a named cause into a place to look;
this turns a *description* of one into a place to look, which is what Code-Fix
actually holds when the investigation concluded "the discount is divided by a
count that can be zero" and no file in the repository says `discount` anywhere.

Passages rather than files, because passages are what the index holds: a cut of
source with the lines it spans, near enough to what was described to be worth
reading. What this must never do is answer emptily for the wrong reason - a
store that could not be reached and an index nobody has built yet both have an
empty list ready to hand, and both would be read as "the cause is not in the
code".
"""

from __future__ import annotations

import logging
from typing import Any
from unittest.mock import create_autospec

import pytest
from argus_testkit.assertions import Assertion, all_of, an_error_was_raised
from argus_testkit.logs import one_record_was_logged
from argus_testkit.scenario import Scenario, attempting
from core.embedding import Embedder
from core.vector_store import (
    VectorQueryRefused,
    VectorStoreUnavailable,
    VectorStoreUnreachable,
)
from fix_contract import SourceSearched
from read_mcp_server.meaning import (
    HeadOf,
    IndexedSha,
    IndexUnreachable,
    NearestPassages,
    search_repository_by_meaning,
    the_index_notice,
)
from repository_index import Chunk, Found, Freshness

from read_mcp_server_test.framework.builders import a_repository

THE_COMMIT_DEPLOYED = "77296acf1d2b4e5a6c7d8e9f0a1b2c3d4e5f6a7b"
AN_EARLIER_COMMIT = "3f1b9d2c8a7e6f5d4c3b2a1908f7e6d5c4b3a291"

# What Code-Fix actually asks about: the branch it cuts its fix from, by name.
THE_BRANCH_DEPLOYED = "main"

DONT_CARE_DESCRIPTION = "something the service does"
SOME_VECTOR = [0.1, 0.2, 0.3]

SOME_FLOOR = 0.42
DONT_CARE_FLOOR = 0.0

# What a failing store says. The search decides by the failure's kind and only
# carries the words on, so no case here reads them.
DONT_CARE_NO_ROUTE = "no route to the store"
DONT_CARE_FAILURE = "the store failed for itself"
DONT_CARE_REFUSAL = "the question was refused"
# And a repository that could not be asked where a branch points.
DONT_CARE_NO_ROUTE_TO_THE_REPOSITORY = "no route to the repository"

_THE_DIVISION = "def average_spend(purchases):\n    return total(purchases) / len(purchases)"


@pytest.mark.unit
def test_a_description_comes_back_as_the_passages_nearest_it() -> None:
    # The whole point of the channel. What arrives is a sentence about behaviour
    # and what goes back is source - located, with the lines it occupies, so the
    # next move is `read_repository_file` on a file the model has a reason to
    # open rather than one whose name looked promising.
    index = an_index_holding(
        a_passage(
            path="src/io_shop/spend_summary.py",
            first_line=14,
            last_line=15,
            text=_THE_DIVISION
        ),
        a_passage(
            path="src/io_shop/accounts.py",
            first_line=3,
            last_line=4,
            text="def owner_of(account):\n    return account.owner"
        )
    )

    Scenario() \
        .when(
            lambda: search_repository_by_meaning(
                "divides by a count that can be zero",
                ref=THE_COMMIT_DEPLOYED,
                repository=a_repository(),
                embed=an_embedder_answering(SOME_VECTOR),
                find=index,
                near_enough=DONT_CARE_FLOOR,
                head_of=a_head_nobody_asks_for(),
                indexed_sha=an_index_describing(THE_COMMIT_DEPLOYED)
            )
        ) \
        .then(
            all_of(
                _the_passages_answered_are([
                    "src/io_shop/spend_summary.py:14-15",
                    "src/io_shop/accounts.py:3-4"
                ]),
                _a_passage_quotes("return total(purchases) / len(purchases)")
            )
        )


@pytest.mark.unit
def test_a_passage_of_a_definition_is_located_by_its_name_as_well_as_its_lines() -> None:
    # A method is a passage without its class line, and a window of a long
    # function one without its `def`: located by lines alone, the reader holds
    # lines of something it cannot name. A passage of no one definition - the
    # imports, a file nothing here parses - is located by its lines alone.
    index = an_index_holding(
        a_passage(path="src/io_shop/spend_summary.py", first_line=40, last_line=60,
                  text="        return self.spent / self.count", name="SpendSummary.total"),
        a_passage(path="src/io_shop/spend_summary.py", first_line=1, last_line=3,
                  text="from io_shop import flags")
    )

    Scenario() \
        .when(
            lambda: search_repository_by_meaning(
                DONT_CARE_DESCRIPTION,
                ref=THE_COMMIT_DEPLOYED,
                repository=a_repository(),
                embed=an_embedder_answering(SOME_VECTOR),
                find=index,
                near_enough=DONT_CARE_FLOOR,
                head_of=a_head_nobody_asks_for(),
                indexed_sha=an_index_describing(THE_COMMIT_DEPLOYED)
            )
        ) \
        .then(
            _the_passages_answered_are([
                "src/io_shop/spend_summary.py:40-60 in SpendSummary.total",
                "src/io_shop/spend_summary.py:1-3"
            ])
        )


@pytest.mark.unit
def test_the_nearest_passage_is_answered_first() -> None:
    # Ranked, because a caller that trusts the order and is handed an arbitrary
    # one spends its turn reading the least relevant passage. The store ranks;
    # what matters here is that nothing on the way out reorders them.
    index = an_index_holding(
        a_passage(path="src/io_shop/spend_summary.py", first_line=14, last_line=15,
                  text=_THE_DIVISION),
        a_passage(path="src/io_shop/accounts.py", first_line=3, last_line=4,
                  text="def owner_of(account):\n    return account.owner")
    )

    Scenario() \
        .when(
            lambda: search_repository_by_meaning(
                DONT_CARE_DESCRIPTION,
                ref=THE_COMMIT_DEPLOYED,
                repository=a_repository(),
                embed=an_embedder_answering(SOME_VECTOR),
                find=index,
                near_enough=DONT_CARE_FLOOR,
                head_of=a_head_nobody_asks_for(),
                indexed_sha=an_index_describing(THE_COMMIT_DEPLOYED)
            )
        ) \
        .then(_the_passages_answered_are(["src/io_shop/spend_summary.py:14-15",
                                           "src/io_shop/accounts.py:3-4"]))


@pytest.mark.unit
def test_what_is_searched_for_is_the_description_that_was_asked_about() -> None:
    # A query and a passage have to be measured in the same space, which is what
    # embedding the description here rather than matching its words means. The
    # seam is the only place this can go wrong: an embedder handed the wrong
    # text answers a perfectly well-formed vector for a question nobody asked.
    embed = an_embedder_answering(SOME_VECTOR)
    index = an_index_holding()

    Scenario() \
        .when(
            lambda: search_repository_by_meaning(
                "divides by a count that can be zero",
                ref=THE_COMMIT_DEPLOYED,
                repository=a_repository(),
                embed=embed,
                find=index,
                near_enough=DONT_CARE_FLOOR,
                head_of=a_head_nobody_asks_for(),
                indexed_sha=an_index_describing(THE_COMMIT_DEPLOYED)
            )
        ) \
        .then(
            all_of(
                _what_was_embedded_was(embed, "divides by a count that can be zero"),
                _what_was_searched_for_was(index, SOME_VECTOR)
            )
        )


@pytest.mark.unit
def test_nothing_further_off_than_near_enough_is_asked_for() -> None:
    # A store always answers its k nearest, however far away they are: ask an
    # index of a shop about kernel scheduling and it returns the shop's checkout
    # with a low score. Offered unfiltered, that is a model reading three
    # irrelevant files and concluding the retriever found the cause. Asked of
    # the store rather than applied to its answer, so a passage too far off
    # never takes a place a nearer one was owed.
    index = an_index_holding()

    Scenario() \
        .when(
            lambda: search_repository_by_meaning(
                DONT_CARE_DESCRIPTION,
                ref=THE_COMMIT_DEPLOYED,
                repository=a_repository(),
                embed=an_embedder_answering(SOME_VECTOR),
                find=index,
                near_enough=SOME_FLOOR,
                head_of=a_head_nobody_asks_for(),
                indexed_sha=an_index_describing(THE_COMMIT_DEPLOYED)
            )
        ) \
        .then(_the_store_was_asked_above(index, SOME_FLOOR))


@pytest.mark.unit
def test_nothing_near_enough_is_an_answer_rather_than_a_failure() -> None:
    # The honest empty. The index is current, the store was reached, and nothing
    # in the service resembles what was described - which is a fact about the
    # repository and a useful one, exactly as a substring that matches nothing
    # is.
    Scenario() \
        .when(
            lambda: search_repository_by_meaning(
                DONT_CARE_DESCRIPTION,
                ref=THE_COMMIT_DEPLOYED,
                repository=a_repository(),
                embed=an_embedder_answering(SOME_VECTOR),
                find=an_index_holding(),
                near_enough=DONT_CARE_FLOOR,
                head_of=a_head_nobody_asks_for(),
                indexed_sha=an_index_describing(THE_COMMIT_DEPLOYED)
            )
        ) \
        .then(_nothing_was_answered())


@pytest.mark.unit
@pytest.mark.parametrize(
    "failure",
    [VectorStoreUnreachable(DONT_CARE_NO_ROUTE),
     VectorStoreUnavailable(DONT_CARE_FAILURE)],
    ids=["unreachable", "unavailable"]
)
def test_a_store_that_could_not_be_asked_is_not_answered_as_nothing_found(
    failure: Exception
) -> None:
    # THE ONE THAT MATTERS. Nothing-near-enough and could-not-look are the same
    # empty list and opposite facts about the world. Silent, the second teaches
    # a model that the cause is not in the code - the conclusion this whole
    # channel exists to stop being reached by accident.
    index = an_index_failing_with(failure)

    Scenario() \
        .when(
            attempting(
                lambda: search_repository_by_meaning(
                    DONT_CARE_DESCRIPTION,
                    ref=THE_COMMIT_DEPLOYED,
                    repository=a_repository(),
                    embed=an_embedder_answering(SOME_VECTOR),
                    find=index,
                    near_enough=DONT_CARE_FLOOR,
                    head_of=a_head_nobody_asks_for(),
                    indexed_sha=an_index_describing(THE_COMMIT_DEPLOYED)
                )
            )
        ) \
        .then(an_error_was_raised(IndexUnreachable))


@pytest.mark.unit
def test_a_query_the_store_refused_is_not_said_as_a_store_out_of_reach() -> None:
    # A refusal is the question's fault, not the store's: asked again, it is
    # refused again. Said as an unreachable index, it sends whoever reads it to
    # look at Qdrant, and tells a model that searching later might work. It
    # reaches the tier's caller as itself, with its type beside it.
    index = an_index_failing_with(VectorQueryRefused(DONT_CARE_REFUSAL))

    Scenario() \
        .when(
            attempting(
                lambda: search_repository_by_meaning(
                    DONT_CARE_DESCRIPTION,
                    ref=THE_COMMIT_DEPLOYED,
                    repository=a_repository(),
                    embed=an_embedder_answering(SOME_VECTOR),
                    find=index,
                    near_enough=DONT_CARE_FLOOR,
                    head_of=a_head_nobody_asks_for(),
                    indexed_sha=an_index_describing(THE_COMMIT_DEPLOYED)
                )
            )
        ) \
        .then(an_error_was_raised(VectorQueryRefused))


@pytest.mark.unit
def test_only_the_service_s_own_source_is_asked_for() -> None:
    # The same scope the substring channel applies, and for the same reason: the
    # repository carries the harness that stages incidents against the shop,
    # and a passage of it is the answer rather than the evidence.
    #
    # The scope is part of the recipe the collection is named for, so in a
    # deployment the collection holds nothing outside it. Asked of the store all
    # the same, rather than applied to its answer: a collection searched under
    # another scope would otherwise have its passages outside this one, where
    # nearer, take the places the service's own passages were owed.
    index = an_index_holding()
    the_service_lives_in = ("src/io_shop",)

    Scenario() \
        .when(
            lambda: search_repository_by_meaning(
                DONT_CARE_DESCRIPTION,
                ref=THE_COMMIT_DEPLOYED,
                repository=a_repository(source_paths=the_service_lives_in),
                embed=an_embedder_answering(SOME_VECTOR),
                find=index,
                near_enough=DONT_CARE_FLOOR,
                head_of=a_head_nobody_asks_for(),
                indexed_sha=an_index_describing(THE_COMMIT_DEPLOYED)
            )
        ) \
        .then(_the_store_was_asked_within(index, the_service_lives_in))


@pytest.mark.unit
def test_an_index_behind_the_commit_asked_about_says_so_beside_its_answer() -> None:
    # An index that has fallen behind still answers, and what it answers may
    # simply be old. Both commits are named because a reader that knows them can
    # judge whether the gap matters - and because a warning that only says
    # "possibly stale" is one a model has no way to act on.
    index = an_index_holding(
        a_passage(path="src/io_shop/spend_summary.py", first_line=14, last_line=15,
                  text=_THE_DIVISION)
    )

    Scenario() \
        .when(
            lambda: search_repository_by_meaning(
                DONT_CARE_DESCRIPTION,
                ref=THE_COMMIT_DEPLOYED,
                repository=a_repository(),
                embed=an_embedder_answering(SOME_VECTOR),
                find=index,
                near_enough=DONT_CARE_FLOOR,
                head_of=a_head_nobody_asks_for(),
                indexed_sha=an_index_describing(AN_EARLIER_COMMIT)
            )
        ) \
        .then(
            all_of(
                _a_notice_beside_it_names(AN_EARLIER_COMMIT, THE_COMMIT_DEPLOYED),
                _the_passages_answered_are(["src/io_shop/spend_summary.py:14-15"]),
                _a_passage_quotes("return total(purchases) / len(purchases)")
            )
        )


@pytest.mark.unit
def test_an_index_describing_the_commit_asked_about_adds_nothing_to_its_answer() -> None:
    # The other half, and the one a warning left on by mistake would break. A
    # caller told every time that results may be out of date stops reading the
    # line, which is how the stale case above ends up ignored when it is true.
    index = an_index_holding(
        a_passage(path="src/io_shop/spend_summary.py", first_line=14, last_line=15,
                  text=_THE_DIVISION)
    )

    Scenario() \
        .when(
            lambda: search_repository_by_meaning(
                DONT_CARE_DESCRIPTION,
                ref=THE_COMMIT_DEPLOYED,
                repository=a_repository(),
                embed=an_embedder_answering(SOME_VECTOR),
                find=index,
                near_enough=DONT_CARE_FLOOR,
                head_of=a_head_nobody_asks_for(),
                indexed_sha=an_index_describing(THE_COMMIT_DEPLOYED)
            )
        ) \
        .then(_only_these_passages_were_answered(["src/io_shop/spend_summary.py:14-15"]))


@pytest.mark.unit
def test_a_branch_at_the_commit_indexed_adds_nothing_to_its_answer() -> None:
    # Code-Fix asks about the branch it cuts its fix from, by name, and a name is
    # never a commit. Compared as it was spelled, "main" differed from every
    # indexed commit there is, and every both-mode walk was told its index might
    # be stale - a line a model learns to skip, which is how it ignores the one
    # time the line is true.
    index = an_index_holding(
        a_passage(path="src/io_shop/spend_summary.py", first_line=14, last_line=15,
                  text=_THE_DIVISION)
    )

    Scenario() \
        .when(
            lambda: search_repository_by_meaning(
                DONT_CARE_DESCRIPTION,
                ref=THE_BRANCH_DEPLOYED,
                repository=a_repository(),
                embed=an_embedder_answering(SOME_VECTOR),
                find=index,
                near_enough=DONT_CARE_FLOOR,
                head_of=a_branch_at(THE_COMMIT_DEPLOYED),
                indexed_sha=an_index_describing(THE_COMMIT_DEPLOYED)
            )
        ) \
        .then(_only_these_passages_were_answered(["src/io_shop/spend_summary.py:14-15"]))


@pytest.mark.unit
def test_a_branch_ahead_of_the_index_names_the_commit_it_is_at() -> None:
    # The warning the branch's name could never give: two commits a reader can
    # compare, rather than a commit and a word.
    index = an_index_holding(
        a_passage(path="src/io_shop/spend_summary.py", first_line=14, last_line=15,
                  text=_THE_DIVISION)
    )

    Scenario() \
        .when(
            lambda: search_repository_by_meaning(
                DONT_CARE_DESCRIPTION,
                ref=THE_BRANCH_DEPLOYED,
                repository=a_repository(),
                embed=an_embedder_answering(SOME_VECTOR),
                find=index,
                near_enough=DONT_CARE_FLOOR,
                head_of=a_branch_at(THE_COMMIT_DEPLOYED),
                indexed_sha=an_index_describing(AN_EARLIER_COMMIT)
            )
        ) \
        .then(_a_notice_beside_it_names(AN_EARLIER_COMMIT, THE_COMMIT_DEPLOYED))


@pytest.mark.unit
def test_a_commit_asked_about_is_not_looked_up_as_a_branch() -> None:
    # A commit is already what is compared, and a branch lookup can only be
    # asked about branches: handed a commit, it fails, and a search that needed
    # nothing from it would answer with a warning it had no reason to give.
    head_of = a_head_nobody_asks_for()

    Scenario() \
        .when(
            lambda: search_repository_by_meaning(
                DONT_CARE_DESCRIPTION,
                ref=THE_COMMIT_DEPLOYED,
                repository=a_repository(),
                embed=an_embedder_answering(SOME_VECTOR),
                find=an_index_holding(),
                near_enough=DONT_CARE_FLOOR,
                head_of=head_of,
                indexed_sha=an_index_describing(THE_COMMIT_DEPLOYED)
            )
        ) \
        .then(_no_branch_was_looked_up(head_of))


@pytest.mark.unit
def test_a_branch_that_could_not_be_looked_up_still_answers_and_says_so() -> None:
    # Not knowing where the branch is is not knowing whether the index is
    # behind - it is not a store that could not be reached. The passages are as
    # good as they ever were, so they are answered; what is said is that nobody
    # could check them against what is deployed.
    index = an_index_holding(
        a_passage(path="src/io_shop/spend_summary.py", first_line=14, last_line=15,
                  text=_THE_DIVISION)
    )

    Scenario() \
        .when(
            lambda: search_repository_by_meaning(
                DONT_CARE_DESCRIPTION,
                ref=THE_BRANCH_DEPLOYED,
                repository=a_repository(),
                embed=an_embedder_answering(SOME_VECTOR),
                find=index,
                near_enough=DONT_CARE_FLOOR,
                head_of=a_branch_nobody_can_look_up(),
                indexed_sha=an_index_describing(THE_COMMIT_DEPLOYED)
            )
        ) \
        .then(
            all_of(
                _a_notice_beside_it_says("could not be checked"),
                _a_passage_quotes("return total(purchases) / len(purchases)")
            )
        )


@pytest.mark.unit
def test_an_index_that_was_never_built_says_so_rather_than_finding_nothing() -> None:
    # The dangerous empty. Before the first pass the store holds nothing, so
    # every description finds nothing whatever the repository contains - and an
    # empty list, whatever is said beside it, is an index that was searched and a
    # service that does not do the thing described.
    Scenario() \
        .when(
            lambda: search_repository_by_meaning(
                DONT_CARE_DESCRIPTION,
                ref=THE_COMMIT_DEPLOYED,
                repository=a_repository(),
                embed=an_embedder_answering(SOME_VECTOR),
                find=an_index_holding(),
                near_enough=DONT_CARE_FLOOR,
                head_of=a_head_nobody_asks_for(),
                indexed_sha=an_index_describing(None)
            )
        ) \
        .then(
            all_of(
                _there_was_nothing_to_search(),
                _a_notice_beside_it_says("nothing has been indexed")
            )
        )


@pytest.mark.unit
def test_what_a_first_build_has_stored_so_far_is_answered() -> None:
    some_text = "return total(purchases) / len(purchases)"
    index = an_index_holding(a_passage(path="src/io_shop/spend_summary.py", first_line=14,
                                       last_line=15, text=some_text))

    Scenario() \
        .when(
            lambda: search_repository_by_meaning(
                DONT_CARE_DESCRIPTION,
                ref=THE_COMMIT_DEPLOYED,
                repository=a_repository(),
                embed=an_embedder_answering(SOME_VECTOR),
                find=index,
                near_enough=DONT_CARE_FLOOR,
                head_of=a_head_nobody_asks_for(),
                indexed_sha=an_index_describing(None)
            )
        ) \
        .then(
            all_of(
                _a_passage_quotes(some_text),
                _a_notice_beside_it_says("nothing has been indexed")
            )
        )


@pytest.mark.unit
def test_an_index_behind_that_holds_nothing_near_was_searched_and_says_it_is_behind() -> None:
    # Both are facts, and one does not stand for the other: nothing it holds reads
    # like that, and what changed since is not in it.
    Scenario() \
        .when(
            lambda: search_repository_by_meaning(
                DONT_CARE_DESCRIPTION,
                ref=THE_COMMIT_DEPLOYED,
                repository=a_repository(),
                embed=an_embedder_answering(SOME_VECTOR),
                find=an_index_holding(),
                near_enough=DONT_CARE_FLOOR,
                head_of=a_head_nobody_asks_for(),
                indexed_sha=an_index_describing(AN_EARLIER_COMMIT)
            )
        ) \
        .then(
            all_of(
                _nothing_was_answered(),
                _a_notice_beside_it_names(AN_EARLIER_COMMIT, THE_COMMIT_DEPLOYED)
            )
        )


@pytest.mark.unit
def test_an_index_behind_what_is_deployed_has_something_to_say_on_its_own() -> None:
    # The same fact a search says beside its answer, asked for without searching.
    # Code-Fix states it before its first call, because a model that learns the
    # index is stale only from a result it has already acted on has learned it
    # a turn too late.
    Scenario() \
        .when(
            lambda: the_index_notice(
                ref=THE_COMMIT_DEPLOYED,
                head_of=a_head_nobody_asks_for(),
                indexed_sha=an_index_describing(AN_EARLIER_COMMIT)
            )
        ) \
        .then(_what_was_said_names(AN_EARLIER_COMMIT, THE_COMMIT_DEPLOYED))


@pytest.mark.unit
def test_an_index_describing_what_is_deployed_has_nothing_to_say() -> None:
    # Empty rather than a reassurance. A caller that puts "the index is current"
    # in front of a model has spent tokens saying nothing, and made the line
    # that matters one a reader has learned to skip.
    Scenario() \
        .when(
            lambda: the_index_notice(
                ref=THE_COMMIT_DEPLOYED,
                head_of=a_head_nobody_asks_for(),
                indexed_sha=an_index_describing(THE_COMMIT_DEPLOYED)
            )
        ) \
        .then(_nothing_was_said())


@pytest.mark.unit
def test_a_branch_at_the_commit_indexed_has_nothing_to_say() -> None:
    # The notice Code-Fix opens every both-mode walk with, asked about the
    # branch by name - which is how it is asked, and why it said the index was
    # behind on every walk there was.
    Scenario() \
        .when(
            lambda: the_index_notice(
                ref=THE_BRANCH_DEPLOYED,
                head_of=a_branch_at(THE_COMMIT_DEPLOYED),
                indexed_sha=an_index_describing(THE_COMMIT_DEPLOYED)
            )
        ) \
        .then(_nothing_was_said())


@pytest.mark.unit
def test_a_branch_ahead_of_the_index_has_both_commits_to_say() -> None:
    Scenario() \
        .when(
            lambda: the_index_notice(
                ref=THE_BRANCH_DEPLOYED,
                head_of=a_branch_at(THE_COMMIT_DEPLOYED),
                indexed_sha=an_index_describing(AN_EARLIER_COMMIT)
            )
        ) \
        .then(_what_was_said_names(AN_EARLIER_COMMIT, THE_COMMIT_DEPLOYED))


@pytest.mark.unit
def test_a_commit_asked_about_has_nothing_looked_up_before_the_notice() -> None:
    head_of = a_head_nobody_asks_for()

    Scenario() \
        .when(
            lambda: the_index_notice(
                ref=THE_COMMIT_DEPLOYED,
                head_of=head_of,
                indexed_sha=an_index_describing(THE_COMMIT_DEPLOYED)
            )
        ) \
        .then(_no_branch_was_looked_up(head_of))


@pytest.mark.unit
def test_a_branch_that_could_not_be_looked_up_says_so_rather_than_raising() -> None:
    # Code-Fix builds its opening message with this, before the conversation
    # exists, and nothing there catches: raised, one flaky call to the
    # repository would cost the whole attempt at a fix. Said instead, because
    # silence would read as an index known to be current.
    Scenario() \
        .when(
            lambda: the_index_notice(
                ref=THE_BRANCH_DEPLOYED,
                head_of=a_branch_nobody_can_look_up(),
                indexed_sha=an_index_describing(THE_COMMIT_DEPLOYED)
            )
        ) \
        .then(_what_was_said_includes("could not be checked"))


@pytest.mark.unit
def test_an_index_that_was_never_built_says_that_rather_than_that_it_is_behind() -> None:
    # Two different things are wrong and only one of them is a lag. An index
    # nobody has built finds nothing whatever the repository holds, and a model
    # told merely that its results may be out of date reads an empty answer as
    # a fact about the code.
    Scenario() \
        .when(
            lambda: the_index_notice(
                ref=THE_COMMIT_DEPLOYED,
                head_of=a_head_nobody_asks_for(),
                indexed_sha=an_index_describing(None)
            )
        ) \
        .then(_what_was_said_includes("nothing has been indexed"))


@pytest.mark.unit
def test_an_index_behind_the_commit_asked_about_is_logged_as_a_warning(
    caplog: pytest.LogCaptureFixture
) -> None:
    # The model is told, and acts on it or not. Whoever keeps the index is told
    # here, which is where the catch-up loop that should have moved it is fixed.
    index = an_index_holding(
        a_passage(path="src/io_shop/spend_summary.py", first_line=14, last_line=15,
                  text=_THE_DIVISION)
    )

    Scenario() \
        .when(
            lambda: search_repository_by_meaning(
                DONT_CARE_DESCRIPTION,
                ref=THE_COMMIT_DEPLOYED,
                repository=a_repository(),
                embed=an_embedder_answering(SOME_VECTOR),
                find=index,
                near_enough=DONT_CARE_FLOOR,
                head_of=a_head_nobody_asks_for(),
                indexed_sha=an_index_describing(AN_EARLIER_COMMIT)
            )
        ) \
        .then(
            one_record_was_logged(caplog, "read_mcp_server.meaning", logging.WARNING,
                                  "index is not current",
                                  values={"ref": THE_COMMIT_DEPLOYED,
                                          "why": Freshness(
                                              indexed_sha=AN_EARLIER_COMMIT,
                                              deployed_sha=THE_COMMIT_DEPLOYED
                                          ).notice})
        )


@pytest.mark.unit
def test_a_branch_that_could_not_be_looked_up_is_logged_as_a_warning(
    caplog: pytest.LogCaptureFixture
) -> None:
    # The model is told it could not be checked; whoever runs the read tier is
    # told why, which the model never needs to be.
    Scenario() \
        .when(
            lambda: the_index_notice(
                ref=THE_BRANCH_DEPLOYED,
                head_of=a_branch_nobody_can_look_up(),
                indexed_sha=an_index_describing(THE_COMMIT_DEPLOYED)
            )
        ) \
        .then(
            one_record_was_logged(caplog, "read_mcp_server.meaning", logging.WARNING,
                                  "deployed commit not looked up",
                                  values={"ref": THE_BRANCH_DEPLOYED})
        )


def _what_was_said_names(indexed: str, deployed: str) -> Assertion[str]:
    """Both commits, so a reader can judge the gap rather than fear it."""
    def assertion(said: str) -> bool:
        if indexed not in said or deployed not in said:
            raise AssertionError(
                f"Expected a notice naming [{indexed}] and [{deployed}], got [{said}]."
            )

        return True

    return assertion


def _what_was_said_includes(text: str) -> Assertion[str]:
    def assertion(said: str) -> bool:
        if text not in said:
            raise AssertionError(f"Expected a notice saying [{text}], got [{said}].")

        return True

    return assertion


def _nothing_was_said() -> Assertion[str]:
    def assertion(said: str) -> bool:
        if said:
            raise AssertionError(f"Expected nothing to be said, got [{said}].")

        return True

    return assertion


def _no_branch_was_looked_up(head_of: Any) -> Assertion[Any]:
    def assertion(_: Any) -> bool:
        if head_of.called:
            raise AssertionError(
                f"Expected no branch to be looked up for a commit, got "
                f"{head_of.call_args_list}."
            )

        return True

    return assertion


def _the_passages_answered_are(located: list[str]) -> Assertion[SourceSearched]:
    """Which passages came back and where they are."""
    def assertion(answered: SourceSearched) -> bool:
        found = [passage.splitlines()[0] for passage in answered.found or []]

        if found != located:
            raise AssertionError(f"Expected the passages {located}, got {found}.")

        return True

    return assertion


def _a_passage_quotes(text: str) -> Assertion[SourceSearched]:
    """The source travels with its location, or the location is a second call."""
    def assertion(answered: SourceSearched) -> bool:
        if not any(text in passage for passage in answered.found or []):
            raise AssertionError(f"Expected a passage quoting [{text}], got {answered.found}.")

        return True

    return assertion


def _only_these_passages_were_answered(located: list[str]) -> Assertion[SourceSearched]:
    """The passages and where they are, with nothing said beside them."""
    def assertion(answered: SourceSearched) -> bool:
        found = [passage.splitlines()[0] for passage in answered.found or []]

        if (found, answered.said) != (located, None):
            raise AssertionError(f"Expected the passages {located} and nothing beside them, "
                                 f"got {found} and [{answered.said}].")

        return True

    return assertion


def _a_notice_beside_it_names(indexed: str, deployed: str) -> Assertion[SourceSearched]:
    """Both commits, apart from anything the repository says."""
    def assertion(answered: SourceSearched) -> bool:
        said = answered.said or ""

        if indexed not in said or deployed not in said:
            raise AssertionError(f"Expected a notice naming [{indexed}] and [{deployed}], "
                                 f"got [{answered.said}].")

        return True

    return assertion


def _a_notice_beside_it_says(text: str) -> Assertion[SourceSearched]:
    def assertion(answered: SourceSearched) -> bool:
        said = answered.said or ""

        if not said.startswith("note:") or text not in said:
            raise AssertionError(f"Expected a notice saying [{text}], got [{answered.said}].")

        return True

    return assertion


def _there_was_nothing_to_search() -> Assertion[SourceSearched]:
    """No list, rather than an empty one."""
    def assertion(answered: SourceSearched) -> bool:
        if answered.found is not None:
            raise AssertionError(f"Expected nothing to have been searched, and it answered "
                                 f"{answered.found}.")

        return True

    return assertion


def _nothing_was_answered() -> Assertion[SourceSearched]:
    """Searched, and nothing near enough."""
    def assertion(answered: SourceSearched) -> bool:
        if answered.found != []:
            raise AssertionError(f"Expected nothing to be answered, got {answered.found}.")

        return True

    return assertion


def _what_was_embedded_was(embed: Any, description: str) -> Assertion[Any]:
    def assertion(_: Any) -> bool:
        asked = [each.args for each in embed.question.call_args_list]

        if asked != [(description,)]:
            raise AssertionError(
                f"Expected [{description}] embedded as the question, got {asked}.")

        return True

    return assertion


def _the_store_was_asked_above(index: Any, floor: float) -> Assertion[Any]:
    def assertion(_: Any) -> bool:
        asked = index.call_args.kwargs.get("floor")

        if asked != floor:
            raise AssertionError(f"Expected the search asked above [{floor}], got [{asked}].")

        return True

    return assertion


def _the_store_was_asked_within(index: Any, source_paths: tuple[str, ...]) -> Assertion[Any]:
    def assertion(_: Any) -> bool:
        asked = index.call_args.kwargs.get("source_paths")

        if asked != source_paths:
            raise AssertionError(
                f"Expected the search asked within [{source_paths}], got [{asked}]."
            )

        return True

    return assertion


def _what_was_searched_for_was(index: Any, vector: list[float]) -> Assertion[Any]:
    def assertion(_: Any) -> bool:
        searched = index.call_args.args[0]

        if searched != vector:
            raise AssertionError(f"Expected the search at {vector}, got {searched}.")

        return True

    return assertion


def a_passage(path: str,
              first_line: int,
              last_line: int,
              text: str,
              score: float = 0.9,
              name: str = "") -> Found:
    """A passage the store would offer, and how near it was.

    The score defaults to near enough to answer, so a test that is not about
    the threshold does not have to state one; the name to none, a passage of
    no one definition, so a test that is not about locating one does not
    either.
    """
    return Found(
        chunk=Chunk(path=path, first_line=first_line, last_line=last_line, text=text,
                    name=name),
        score=score
    )


def an_index_holding(*passages: Found) -> Any:
    """A stand-in for the store's ranked answer.

    The seam is the query rather than the client underneath it: what Qdrant does
    with a vector belongs to `repository_index` and is asserted there against a real
    one. What belongs here is what this module does with the passages once it
    has them - rank, scope, threshold, locate, and say what is stale.
    """
    return create_autospec(NearestPassages, instance=True, return_value=list(passages))


def an_index_failing_with(failure: Exception) -> Any:
    """A store asked, and failing the way its port says a store fails."""
    index = create_autospec(NearestPassages, instance=True)
    index.side_effect = failure

    return index


def an_index_describing(sha: str | None) -> Any:
    """What the stored passages were built from, or nothing at all."""
    return create_autospec(IndexedSha, instance=True, return_value=sha)


def a_branch_at(sha: str) -> Any:
    """Where the repository says a branch points."""
    return create_autospec(HeadOf, instance=True, return_value=sha)


def a_head_nobody_asks_for() -> Any:
    """A branch lookup for a test that asks about a commit, which needs none."""
    return create_autospec(HeadOf, instance=True)


def a_branch_nobody_can_look_up() -> Any:
    """A repository that could not be asked where its branch points."""
    head_of = create_autospec(HeadOf, instance=True)
    head_of.side_effect = ConnectionError(DONT_CARE_NO_ROUTE_TO_THE_REPOSITORY)

    return head_of


def an_embedder_answering(vector: list[float]) -> Any:
    """A stand-in for the model. The real one loads 130MB to answer a sentence."""
    embed = create_autospec(Embedder, instance=True)
    embed.question.return_value = vector

    return embed
