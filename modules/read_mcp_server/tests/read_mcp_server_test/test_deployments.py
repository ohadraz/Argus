"""What one deployment changed, as the read tier answers it (spec §16).

The fifth retrieval channel, and the only one that answers about a change rather
than about the service. Two sources meet here: the deployment history says which
revision was running before the one being asked about, and the repository says
what differs between them. Both stay behind the port, so the caller names one
revision and learns what landed.

It exists for one distinction the rest of the tier cannot make. A bad deployment
and a broken configuration arrive the same way, move the same signals, and are
put right the same way - and what separates them is whether the commit that
landed touched source code or the values it shipped with. The deploy summary
cannot say: an application syncs from one directory for the life of the
application, so every deployment of the shop reports `deploy`, the ones that
rewrote source included.

Two bounds, and both are said in the answer rather than applied quietly. A
deployment can be a formatting sweep across a repository, and an answer returned
whole would spend a model's entire remaining context; an answer shortened in
silence would be read as the whole change, which is how a cause gets attributed
to the last file that happened to fit.

No scope. A repository's `source_paths` narrow what this tier searches and indexes to
the directories holding the service itself, which is right for reading code and
inverting here - the configuration a deployment ships lives outside the source
tree by definition, so a narrowed comparison would hide the one file that answers
the question, and hide it as an empty answer.
"""

from __future__ import annotations

from collections.abc import Callable
from typing import Any
from unittest.mock import create_autospec

import pytest
from argus_testkit.assertions import Assertion, all_of, an_error_was_raised, the_answer_was
from argus_testkit.scenario import Scenario, attempting
from code_host import (
    ChangedFile,
    CodeHostReads,
    Relation,
    RepositoryUnreadable,
    SourceDifference,
)
from core import parse_iso
from deployment_platform import Applied, DeploymentPlatformReads, DeploymentRecord
from evidence_contract import DeploymentChanges, DeploymentComparison, FileStatus
from read_mcp_server.deployments import (
    MOST_FILES_NAMED,
    MOST_PATCH_LINES_ALL_TOLD,
    what_a_deployment_changed,
)

from read_mcp_server_test.framework.builders import a_repository

SOME_SERVICE = "io-shop"
# The repository that holds its source, and is what it is deployed from too unless a
# case says otherwise.
SOME_REPOSITORY = "some-owner/io-shop"
# One that holds its manifests alone, which is where Argo CD's own guide keeps them.
THE_MANIFESTS_REPOSITORY = "some-owner/shop-deploy"

# Where the code host these cases ask serves a repository, and a chart repository,
# which is no repository of any code host.
THE_CODE_HOST = "https://code-host.invalid/"
A_CHART_REPOSITORY = "https://charts.invalid/stable"
A_CHART_VERSION = "1.4.0"
THE_CHART_VERSION_BEFORE = "1.3.2"

THE_REVISION_DEPLOYED = "0d8e826225f0de73958a8a8dd3d867b2ae249e72"
THE_REVISION_DEPLOYED_BEFORE = "544cef36a8eaf45c5b030c3d5c21473d8176cef3"
A_REVISION_DEPLOYED_LONG_AGO = "70dbcfde2b549d110a3817d92d60b6dd9786e78b"

A_LATER_DEPLOY_MINUTE = "2026-08-20T12:05:00Z"
A_DEPLOY_MINUTE = "2026-08-20T11:05:00Z"
AN_EARLIER_DEPLOY_MINUTE = "2026-08-20T10:05:00Z"
THE_EARLIEST_DEPLOY_MINUTE = "2026-08-19T10:05:00Z"

# What the application is synced from, as the platform's adapter spells it, and
# the same once somebody set another image on the application.
THE_SOURCE = "deploy, io-shop:1.4.0"
THE_SOURCE_EDITED = "deploy, io-shop:1.4.1"

# The two shapes the whole channel exists to tell apart. The first is outside
# `source_paths`, which is the trap: scoped, it disappears.
THE_CONFIGURATION_FILE = "deploy/values-production.yaml"
THE_SOURCE_FILE = "src/io_shop/spend_summary.py"

THE_PORT_THAT_MOVED = (
    "@@ -24,4 +24,4 @@ cache:\n"
    "   host: cache.io-shop.svc.cluster.local\n"
    "-  port: 6379\n"
    "+  port: 6380\n"
)

SOME_IMAGE = "src/target_app/assets/logo.png"

# What is said first of a deployment that replaced one of its own revision. Its second
# sentence is what the rollout channel says of the same two deployments.
THE_SETTINGS_ALONE = (
    f"Deployment of revision {THE_REVISION_DEPLOYED} to {SOME_SERVICE}, which replaced "
    f"another deployment there. Both deployments are of the same revision: what changed "
    f"between them is the application's own settings on the deployment platform, which no "
    f"comparison of revisions can show."
)

# What a feature flag's change is identified by. Not a revision, and no
# deployment has it - which is how the confusion arrives here.
A_FLAG_NAME = "monthly-spend-feature"

# A template rather than a path: the tests that use it want many distinct files
# and care about nothing else about them.
A_NUMBERED_MODULE = "src/io_shop/module_{number}.py"

# One patch line per file, so that a test about the line budget is about the
# budget and not about how long a diff happens to be.
A_ONE_LINE_PATCH = "@@ -1 +1 @@\n"

# Where a file was before the deployment moved it, or what it was copied from.
SOME_OLD_PATH = "src/io_shop/summaries.py"

# What is said of a file whose change the host left out.
THE_COMPARISON_CARRIES_NONE = (
    "  (no diff: the comparison carries none for this file - it is not text, or its change "
    "was too large to list)"
)

# Where the two revisions' lines of history part, for a deploy cut from before
# the revision that ran.
THE_MERGE_BASE = "a97029318f2d4c6b8e0a1c3e5f7092b4d6f8a0c2"

# What a deploy back to an earlier revision took away: a file the revision
# before had, removed.
THE_SCRAPE_CONFIGURATION = "deploy/scrape.yaml"
THE_SCRAPE_REMOVED = "@@ -1,2 +0,0 @@\n-scrape:\n-  port: metrics\n"


@pytest.mark.unit
def test_the_two_revisions_are_compared_in_the_repository_they_were_deployed_from() -> None:
    # A commit of the manifests is no commit of the source: compared in the service's
    # own repository, every deployment of one whose manifests are kept apart would be
    # a repository that could not be read.
    code = a_code_host_finding()

    Scenario() \
        .when(
            lambda: what_a_deployment_changed(
                SOME_SERVICE,
                THE_REVISION_DEPLOYED,
                platform=an_application_synced_from(
                    (THE_REVISION_DEPLOYED_BEFORE, THE_CODE_HOST + THE_MANIFESTS_REPOSITORY),
                    (THE_REVISION_DEPLOYED, THE_CODE_HOST + THE_MANIFESTS_REPOSITORY)
                ),
                code=code,
                repository=a_repository(SOME_REPOSITORY)
            )
        ) \
        .then(all_of(
            _the_comparison_was_made_in(code, THE_MANIFESTS_REPOSITORY),
            _the_comparison_made_was(code,
                                     base=THE_REVISION_DEPLOYED_BEFORE,
                                     head=THE_REVISION_DEPLOYED)
        ))


@pytest.mark.unit
@pytest.mark.parametrize(("before", "deployed"), [
    ((THE_CHART_VERSION_BEFORE, A_CHART_REPOSITORY), (A_CHART_VERSION, A_CHART_REPOSITORY)),
    ((THE_REVISION_DEPLOYED_BEFORE, None), (THE_REVISION_DEPLOYED, None)),
    ((A_CHART_VERSION, A_CHART_REPOSITORY),
     (THE_REVISION_DEPLOYED, THE_CODE_HOST + SOME_REPOSITORY)),
    ((THE_REVISION_DEPLOYED_BEFORE, THE_CODE_HOST + SOME_REPOSITORY),
     (THE_REVISION_DEPLOYED, THE_CODE_HOST + THE_MANIFESTS_REPOSITORY))
], ids=["a-chart", "from-nowhere-said", "a-commit-after-a-chart", "another-repository"])
def test_two_revisions_that_are_no_commits_of_one_repository_are_not_compared_and_it_says_so(
        before: tuple[str, str | None], deployed: tuple[str, str | None]) -> None:
    # Word for word, because each part is there to be read: which two they are, why
    # nothing was compared, and that this clears the deployment of nothing. Asked
    # anyway, the code host would answer that the repository holds no such commit,
    # which reads as a repository somebody has to put right.
    code = a_code_host_finding()
    revision, _ = deployed
    revision_before, _ = before

    Scenario() \
        .when(
            lambda: what_a_deployment_changed(
                SOME_SERVICE,
                revision,
                platform=an_application_synced_from(before, deployed),
                code=code,
                repository=a_repository(SOME_REPOSITORY)
            )
        ) \
        .then(all_of(
            _the_answer_mentions(
                f"Revision [{revision}] is a deployment of {SOME_SERVICE}, but it and the "
                f"revision deployed before it, [{revision_before}], are not known as two "
                f"commits of one repository Argus can read, so what it changed cannot be "
                f"compared. That says nothing for or against this deployment as the cause."
            ),
            _not_every_file_is_listed(),
            _no_comparison_was_made(code)
        ))


@pytest.mark.unit
def test_what_a_deployment_changed_names_the_file_and_shows_the_change_in_it() -> None:
    # The patch is the point. A path alone leaves a reader inferring
    # configuration from a directory name, which is the inference that failed;
    # `port: 6379` becoming `port: 6380` is evidence instead of a cue.
    code = a_code_host_finding(
        a_changed_file(THE_CONFIGURATION_FILE, patch=THE_PORT_THAT_MOVED)
    )

    Scenario() \
        .when(
            lambda: what_a_deployment_changed(
                SOME_SERVICE,
                THE_REVISION_DEPLOYED,
                platform=an_application_deployed_twice(),
                code=code,
                repository=a_repository()
            )
        ) \
        .then(all_of(
            _the_answer_mentions(THE_CONFIGURATION_FILE),
            _the_answer_mentions("port: 6380")
        ))


@pytest.mark.unit
def test_the_deployment_is_compared_against_the_revision_deployed_before_it() -> None:
    # THE ONE THE WHOLE CHANNEL RESTS ON. Compared against anything else - the
    # commit's own parent, the oldest entry in some window - the answer describes
    # a change that was never deployed, and describes it in exactly the shape a
    # correct answer has. Nothing downstream could tell.
    code = a_code_host_finding()

    Scenario() \
        .when(
            lambda: what_a_deployment_changed(
                SOME_SERVICE,
                THE_REVISION_DEPLOYED,
                platform=an_application_deployed_twice(),
                code=code,
                repository=a_repository()
            )
        ) \
        .then(_the_comparison_made_was(
            code,
            base=THE_REVISION_DEPLOYED_BEFORE,
            head=THE_REVISION_DEPLOYED
        ))


@pytest.mark.unit
def test_the_revision_before_is_the_one_immediately_before_and_not_the_earliest()\
        -> None:
    # A history of three, asked about the last: the base is the middle entry. An
    # implementation reaching for the first entry passes the test above and fails
    # here, and what it would report is every change of every deployment since.
    code = a_code_host_finding()

    Scenario() \
        .when(
            lambda: what_a_deployment_changed(
                SOME_SERVICE,
                THE_REVISION_DEPLOYED,
                platform=an_application_deployed_three_times(),
                code=code,
                repository=a_repository()
            )
        ) \
        .then(_the_comparison_made_was(
            code,
            base=THE_REVISION_DEPLOYED_BEFORE,
            head=THE_REVISION_DEPLOYED
        ))


@pytest.mark.unit
@pytest.mark.parametrize("before_the_first_time", [
    pytest.param([], id="the-earliest-the-first-time"),
    pytest.param([(A_REVISION_DEPLOYED_LONG_AGO, THE_EARLIEST_DEPLOY_MINUTE)],
                 id="something-before-it-the-first-time")
])
def test_a_revision_returned_to_is_compared_with_what_it_replaced_the_latest_time(
        before_the_first_time: list[tuple[str, str]]) -> None:
    # A rollback puts a revision into the history again, and the deployment
    # asked about is the one that is running. Taken for the first time it went
    # out, it is the earliest there is, or is compared with what ran before then.
    code = a_code_host_finding()

    Scenario() \
        .given(
            rolled_back := _a_history_of(
                *before_the_first_time,
                (THE_REVISION_DEPLOYED, AN_EARLIER_DEPLOY_MINUTE),
                (THE_REVISION_DEPLOYED_BEFORE, A_DEPLOY_MINUTE),
                (THE_REVISION_DEPLOYED, A_LATER_DEPLOY_MINUTE)
            )
        ) \
        .when(
            lambda: what_a_deployment_changed(
                SOME_SERVICE,
                THE_REVISION_DEPLOYED,
                platform=rolled_back,
                code=code,
                repository=a_repository()
            )
        ) \
        .then(_the_comparison_made_was(
            code,
            base=THE_REVISION_DEPLOYED_BEFORE,
            head=THE_REVISION_DEPLOYED
        ))


@pytest.mark.unit
def test_a_revision_synced_again_is_compared_with_the_revision_before_it() -> None:
    # The entry before the newest is the same revision, and a revision compared
    # with itself changed nothing - which rules a deployment out.
    code = a_code_host_finding()

    Scenario() \
        .given(
            synced_twice := _a_history_of(
                (THE_REVISION_DEPLOYED_BEFORE, AN_EARLIER_DEPLOY_MINUTE),
                (THE_REVISION_DEPLOYED, A_DEPLOY_MINUTE),
                (THE_REVISION_DEPLOYED, A_LATER_DEPLOY_MINUTE)
            )
        ) \
        .when(
            lambda: what_a_deployment_changed(
                SOME_SERVICE,
                THE_REVISION_DEPLOYED,
                platform=synced_twice,
                code=code,
                repository=a_repository()
            )
        ) \
        .then(_the_comparison_made_was(
            code,
            base=THE_REVISION_DEPLOYED_BEFORE,
            head=THE_REVISION_DEPLOYED
        ))


@pytest.mark.unit
def test_a_deployment_of_the_settings_alone_is_said_first_and_then_the_change_of_revision()\
        -> None:
    # An image set on the application is a deployment of its own at the same
    # revision. Given the diff alone, a reader takes the files in it for what the
    # latest deployment changed, and it changed none of them.
    code = a_code_host_finding(
        a_changed_file(THE_CONFIGURATION_FILE, patch=THE_PORT_THAT_MOVED)
    )

    Scenario() \
        .when(
            lambda: what_a_deployment_changed(
                SOME_SERVICE,
                THE_REVISION_DEPLOYED,
                platform=an_application_whose_settings_were_edited(),
                code=code,
                repository=a_repository()
            )
        ) \
        .then(all_of(
            _the_answer_opens_with(
                THE_SETTINGS_ALONE,
                f"What follows is of the deployment that put {THE_REVISION_DEPLOYED} in the "
                f"place of another revision, and not of the latest one.",
                f"Deployment of revision {THE_REVISION_DEPLOYED} to {SOME_SERVICE}, compared "
                f"against {THE_REVISION_DEPLOYED_BEFORE} - the revision deployed before it."
            ),
            _the_answer_mentions("port: 6380"),
            _the_comparison_made_was(
                code, base=THE_REVISION_DEPLOYED_BEFORE, head=THE_REVISION_DEPLOYED
            )
        ))


@pytest.mark.unit
def test_a_change_of_revision_that_changed_no_file_is_said_of_it_and_not_of_the_settings()\
        -> None:
    # "It changed no file at all" rules a deployment out, so which deployment it is
    # said of has to come before it.
    Scenario() \
        .when(
            lambda: what_a_deployment_changed(
                SOME_SERVICE,
                THE_REVISION_DEPLOYED,
                platform=an_application_whose_settings_were_edited(),
                code=a_code_host_finding(),
                repository=a_repository()
            )
        ) \
        .then(_the_answer_says_in_order(
            THE_SETTINGS_ALONE, "and not of the latest one", "changed no file"
        ))


@pytest.mark.unit
def test_the_settings_of_the_only_revision_there_is_are_not_said_to_be_the_earliest() -> None:
    # The latest deployment of it is the second, so "the earliest" would be false.
    code = a_code_host_finding()

    Scenario() \
        .given(
            one_revision_twice := _a_history_from(
                (THE_REVISION_DEPLOYED, A_DEPLOY_MINUTE, THE_SOURCE),
                (THE_REVISION_DEPLOYED, A_LATER_DEPLOY_MINUTE, THE_SOURCE_EDITED)
            )
        ) \
        .when(
            lambda: what_a_deployment_changed(
                SOME_SERVICE,
                THE_REVISION_DEPLOYED,
                platform=one_revision_twice,
                code=code,
                repository=a_repository()
            )
        ) \
        .then(all_of(
            _the_answer_is(
                THE_SETTINGS_ALONE,
                "The history holds no deployment of another revision before them, so there "
                "is no change of revision to compare."
            ),
            _no_comparison_was_made(code)
        ))


@pytest.mark.unit
def test_the_settings_of_a_service_with_no_repository_say_nobody_can_compare_the_revisions()\
        -> None:
    # The change of revision before it is still named, by both its ends, since a
    # rollback is addressed to one of them.
    code = a_code_host_finding()

    Scenario() \
        .when(
            lambda: what_a_deployment_changed(
                SOME_SERVICE,
                THE_REVISION_DEPLOYED,
                platform=an_application_whose_settings_were_edited(),
                code=code,
                repository=None
            )
        ) \
        .then(all_of(
            _the_answer_is(
                THE_SETTINGS_ALONE,
                f"The change of revision before it, from {THE_REVISION_DEPLOYED_BEFORE} to "
                f"{THE_REVISION_DEPLOYED}, was not compared: Argus was given no repository "
                f"for {SOME_SERVICE}."
            ),
            _no_comparison_was_made(code)
        ))


@pytest.mark.unit
def test_the_settings_of_a_revision_that_is_no_commit_say_the_two_are_not_known_as_two() -> None:
    code = a_code_host_finding()

    Scenario() \
        .given(
            a_chart_set_again := _a_platform_recording(
                _a_deployment(THE_CHART_VERSION_BEFORE, AN_EARLIER_DEPLOY_MINUTE,
                              repo_url=A_CHART_REPOSITORY),
                _a_deployment(A_CHART_VERSION, A_DEPLOY_MINUTE, repo_url=A_CHART_REPOSITORY),
                _a_deployment(A_CHART_VERSION, A_LATER_DEPLOY_MINUTE,
                              source=THE_SOURCE_EDITED, repo_url=A_CHART_REPOSITORY)
            )
        ) \
        .when(
            lambda: what_a_deployment_changed(
                SOME_SERVICE,
                A_CHART_VERSION,
                platform=a_chart_set_again,
                code=code,
                repository=a_repository()
            )
        ) \
        .then(all_of(
            _the_answer_mentions(
                f"The change of revision before it, from {THE_CHART_VERSION_BEFORE} to "
                f"{A_CHART_VERSION}, was not compared: the two are not known as two commits "
                f"of one repository Argus can read."
            ),
            _no_comparison_was_made(code)
        ))


@pytest.mark.unit
def test_the_change_of_revision_is_compared_where_it_was_deployed_from_before_the_settings_moved()\
        -> None:
    # Where the application is synced from is a setting too. Pointed at another
    # repository at the same revision, the two revisions were still deployed from the
    # first one.
    code = a_code_host_finding()

    Scenario() \
        .given(
            pointed_elsewhere := _a_platform_recording(
                _a_deployment(THE_REVISION_DEPLOYED_BEFORE, AN_EARLIER_DEPLOY_MINUTE),
                _a_deployment(THE_REVISION_DEPLOYED, A_DEPLOY_MINUTE),
                _a_deployment(THE_REVISION_DEPLOYED, A_LATER_DEPLOY_MINUTE,
                              source=THE_SOURCE_EDITED,
                              repo_url=THE_CODE_HOST + THE_MANIFESTS_REPOSITORY)
            )
        ) \
        .when(
            lambda: what_a_deployment_changed(
                SOME_SERVICE,
                THE_REVISION_DEPLOYED,
                platform=pointed_elsewhere,
                code=code,
                repository=a_repository()
            )
        ) \
        .then(_the_comparison_was_made_in(code, SOME_REPOSITORY))


@pytest.mark.unit
def test_an_answer_about_the_settings_never_claims_to_list_every_file() -> None:
    # A reader told every file is listed says a setting no file names was left as it
    # was. The one changed here is on the platform, and in no file.
    Scenario() \
        .when(
            lambda: what_a_deployment_changed(
                SOME_SERVICE,
                THE_REVISION_DEPLOYED,
                platform=an_application_whose_settings_were_edited(),
                code=a_code_host_finding(
                    a_changed_file(THE_CONFIGURATION_FILE, patch=THE_PORT_THAT_MOVED)
                ),
                repository=a_repository()
            )
        ) \
        .then(_not_every_file_is_listed())


@pytest.mark.unit
def test_a_repository_that_cannot_be_read_is_a_failure_though_the_settings_alone_changed()\
        -> None:
    # Said without the comparison, the settings would hide that a read failed.
    code = a_code_host_finding()
    code.difference_between.side_effect = RepositoryUnreadable("dont care")

    Scenario() \
        .when(
            attempting(lambda: what_a_deployment_changed(
                SOME_SERVICE,
                THE_REVISION_DEPLOYED,
                platform=an_application_whose_settings_were_edited(),
                code=code,
                repository=a_repository()
            ))
        ) \
        .then(an_error_was_raised(RepositoryUnreadable))


@pytest.mark.unit
@pytest.mark.parametrize(("deployed", "landed_at"), [
    ([(THE_REVISION_DEPLOYED_BEFORE, AN_EARLIER_DEPLOY_MINUTE, THE_SOURCE),
      (THE_REVISION_DEPLOYED, A_DEPLOY_MINUTE, THE_SOURCE)], A_DEPLOY_MINUTE),
    ([(THE_REVISION_DEPLOYED, A_DEPLOY_MINUTE, THE_SOURCE)], A_DEPLOY_MINUTE),
    ([(THE_REVISION_DEPLOYED_BEFORE, AN_EARLIER_DEPLOY_MINUTE, THE_SOURCE),
      (THE_REVISION_DEPLOYED, A_DEPLOY_MINUTE, THE_SOURCE),
      (THE_REVISION_DEPLOYED, A_LATER_DEPLOY_MINUTE, THE_SOURCE)], A_DEPLOY_MINUTE),
    ([(THE_REVISION_DEPLOYED, AN_EARLIER_DEPLOY_MINUTE, THE_SOURCE),
      (THE_REVISION_DEPLOYED, A_DEPLOY_MINUTE, THE_SOURCE_EDITED),
      (THE_REVISION_DEPLOYED, A_LATER_DEPLOY_MINUTE, THE_SOURCE_EDITED)], A_DEPLOY_MINUTE)
], ids=["compared", "nothing-before-it", "synced-again", "settings-then-synced-again"])
def test_the_answer_says_when_the_deployment_it_is_about_landed(
        deployed: list[tuple[str, str, str]], landed_at: str) -> None:
    # The platform records every sync, and one made again with nothing changed is
    # none of the deployments answered about: a reader matching the answer to the
    # changes it read needs the moment that deployment landed.
    Scenario() \
        .when(
            lambda: what_a_deployment_changed(
                SOME_SERVICE,
                THE_REVISION_DEPLOYED,
                platform=_a_history_from(*deployed),
                code=a_code_host_finding(),
                repository=a_repository()
            ).deployed_at
        ) \
        .then(the_answer_was(parse_iso(landed_at)))


@pytest.mark.unit
def test_an_answer_about_no_deployment_says_no_moment_of_one() -> None:
    Scenario() \
        .when(
            lambda: what_a_deployment_changed(
                SOME_SERVICE,
                A_FLAG_NAME,
                platform=an_application_deployed_twice(),
                code=a_code_host_finding(),
                repository=a_repository()
            ).deployed_at
        ) \
        .then(the_answer_was(None))


@pytest.mark.unit
def test_a_deployment_with_nothing_before_it_says_there_is_nothing_to_compare()\
        -> None:
    # A first deployment, and a real answer rather than a failure: there is no
    # earlier revision, so there is no diff, and that is a fact about the history
    # rather than about the attempt to read it.
    code = a_code_host_finding()

    Scenario() \
        .when(
            lambda: what_a_deployment_changed(
                SOME_SERVICE,
                THE_REVISION_DEPLOYED_BEFORE,
                platform=an_application_deployed_once(),
                code=code,
                repository=a_repository()
            )
        ) \
        .then(all_of(
            _the_answer_mentions("no earlier deployment"),
            _no_comparison_was_made(code)
        ))


@pytest.mark.unit
def test_a_revision_no_deployment_has_says_so_and_that_a_flag_has_no_diff() -> None:
    # How a flag's name arrives here: it is the `reference` of a change event,
    # exactly as a revision is, and a caller that read one channel's answer into
    # the other's argument has made a cheap mistake - cheap only if it is told. By what
    # name it can ask after the flag is not this server's to say: a model's tools are
    # named by whoever offers them.
    code = a_code_host_finding()

    Scenario() \
        .when(
            lambda: what_a_deployment_changed(
                SOME_SERVICE,
                A_FLAG_NAME,
                platform=an_application_deployed_twice(),
                code=code,
                repository=a_repository()
            )
        ) \
        .then(all_of(
            _the_answer_mentions(A_FLAG_NAME),
            _the_answer_mentions(
                f"If [{A_FLAG_NAME}] names a feature flag rather than a deployment, it has "
                f"no revision and no diff to read."
            ),
            _the_answer_does_not_mention("get_change_events"),
            _no_comparison_was_made(code)
        ))


@pytest.mark.unit
def test_a_deployment_that_changed_nothing_says_so() -> None:
    # A conclusion something acts on: this deployment did not cause this, so look
    # elsewhere. It has to be said, not left as an answer with no files in it.
    code = a_code_host_finding()

    Scenario() \
        .when(
            lambda: what_a_deployment_changed(
                SOME_SERVICE,
                THE_REVISION_DEPLOYED,
                platform=an_application_deployed_twice(),
                code=code,
                repository=a_repository()
            )
        ) \
        .then(_the_answer_mentions("changed no file"))


@pytest.mark.unit
def test_a_file_outside_the_service_s_own_source_is_reported_like_any_other() -> None:
    # THE ONE THAT INVERTS THE ANSWER IF IT IS EVER GOT WRONG. This tier narrows
    # what it searches and what it indexes to `source_paths`, and every
    # deployment's configuration is outside them. `what_a_deployment_changed`
    # takes no scope at all - its signature is what holds this now - so what is
    # pinned here is that the comparison's every file reaches the answer: were
    # one dropped, the cache scenario's entire diagnosis would disappear, as a
    # deployment that changed nothing, which is not a weaker answer than the
    # truth but its opposite.
    code = a_code_host_finding(
        a_changed_file(THE_CONFIGURATION_FILE, patch=THE_PORT_THAT_MOVED)
    )

    Scenario() \
        .when(
            lambda: what_a_deployment_changed(
                SOME_SERVICE,
                THE_REVISION_DEPLOYED,
                platform=an_application_deployed_twice(),
                code=code,
                repository=a_repository()
            )
        ) \
        .then(all_of(
            _the_answer_mentions(THE_CONFIGURATION_FILE),
            _the_answer_does_not_mention("changed no file")
        ))


@pytest.mark.unit
@pytest.mark.parametrize(("changed", "said"), [
    (ChangedFile(path=THE_SOURCE_FILE, status=FileStatus.RENAMED,
                 previous_path=SOME_OLD_PATH, lines_changed=0),
     [f"renamed {THE_SOURCE_FILE}",
      f"  (no diff: it was moved from {SOME_OLD_PATH}, and the comparison counts no line of "
      f"it changed)"]),
    (ChangedFile(path=THE_SOURCE_FILE, status=FileStatus.RENAMED,
                 previous_path=SOME_OLD_PATH, lines_changed=1, patch=A_ONE_LINE_PATCH),
     [f"renamed {THE_SOURCE_FILE}", f"  (it was moved from {SOME_OLD_PATH})",
      f"  {A_ONE_LINE_PATCH.strip()}"]),
    (ChangedFile(path=THE_SOURCE_FILE, status=FileStatus.RENAMED,
                 previous_path=SOME_OLD_PATH, lines_changed=50_000),
     [f"renamed {THE_SOURCE_FILE}", f"  (it was moved from {SOME_OLD_PATH})",
      THE_COMPARISON_CARRIES_NONE]),
    (ChangedFile(path=THE_SOURCE_FILE, status=FileStatus.RENAMED,
                 previous_path=SOME_OLD_PATH),
     [f"renamed {THE_SOURCE_FILE}", f"  (it was moved from {SOME_OLD_PATH})",
      THE_COMPARISON_CARRIES_NONE]),
    (ChangedFile(path=THE_SOURCE_FILE, status=FileStatus.COPIED,
                 previous_path=SOME_OLD_PATH, lines_changed=0),
     [f"copied {THE_SOURCE_FILE}",
      f"  (no diff: it is a copy of {SOME_OLD_PATH}, and the comparison counts no line of it "
      f"changed)"]),
    (ChangedFile(path=THE_SOURCE_FILE, status=FileStatus.MODIFIED, lines_changed=0),
     [f"modified {THE_SOURCE_FILE}", THE_COMPARISON_CARRIES_NONE])
], ids=["only-moved", "moved-and-edited", "moved-and-too-large", "moved-with-no-count",
        "copied-as-it-was", "not-text"])
def test_a_file_that_came_from_another_path_says_so_and_what_is_known_of_its_change(
        changed: ChangedFile, said: list[str]) -> None:
    # The host leaves the diff out of a file only moved, of one too large and of one that
    # is not text alike. The count of lines tells the first from the second, and a count
    # it did not give tells nothing.
    Scenario() \
        .when(
            lambda: what_a_deployment_changed(
                SOME_SERVICE,
                THE_REVISION_DEPLOYED,
                platform=an_application_deployed_twice(),
                code=a_code_host_finding(changed),
                repository=a_repository()
            )
        ) \
        .then(_the_file_is_said_as(said))


@pytest.mark.unit
def test_a_file_with_no_diff_is_named_with_the_reason_it_has_none() -> None:
    # A file that is not text, or a diff the comparison judged too large, arrives
    # named and empty. Shown as a file with no change, it says the deployment
    # touched it and nothing happened - and a reader weighing whether any source
    # changed would count it as a no.
    code = a_code_host_finding(a_changed_file(SOME_IMAGE, patch=None))

    Scenario() \
        .when(
            lambda: what_a_deployment_changed(
                SOME_SERVICE,
                THE_REVISION_DEPLOYED,
                platform=an_application_deployed_twice(),
                code=code,
                repository=a_repository()
            )
        ) \
        .then(all_of(
            _the_answer_mentions(SOME_IMAGE),
            _the_answer_mentions("no diff")
        ))


@pytest.mark.unit
def test_a_comparison_that_listed_only_part_of_the_change_says_so() -> None:
    # The comparison itself reports a ceiling, and the answer has to carry that
    # forward. Left out, a deployment that rewrote a repository reads as one that
    # touched the handful of files the comparison happened to list.
    code = a_code_host_finding(
        a_changed_file(THE_SOURCE_FILE, patch=A_ONE_LINE_PATCH),
        more_files_than_listed=True
    )

    Scenario() \
        .when(
            lambda: what_a_deployment_changed(
                SOME_SERVICE,
                THE_REVISION_DEPLOYED,
                platform=an_application_deployed_twice(),
                code=code,
                repository=a_repository()
            )
        ) \
        .then(_the_answer_mentions("not all of it"))


@pytest.mark.unit
def test_more_files_than_can_be_named_are_counted_rather_than_listed() -> None:
    # The first bound. Every changed file gets a line, which is cheap and is what
    # tells code from configuration - but a repository-wide sweep would make that
    # line the answer, so there is a ceiling on it and the ceiling is said.
    code = a_code_host_finding(*(
        a_changed_file(A_NUMBERED_MODULE.format(number=number), patch=None)
        for number in range(MOST_FILES_NAMED + 1)
    ))

    Scenario() \
        .when(
            lambda: what_a_deployment_changed(
                SOME_SERVICE,
                THE_REVISION_DEPLOYED,
                platform=an_application_deployed_twice(),
                code=code,
                repository=a_repository()
            )
        ) \
        .then(all_of(
            _the_answer_mentions("more files, not named"),
            _at_most_this_many_files_were_named(MOST_FILES_NAMED)
        ))


@pytest.mark.unit
def test_changes_past_the_line_budget_are_named_without_being_shown() -> None:
    # The second bound, and the one that actually protects a turn. Names are
    # cheap and diffs are not, so the diffs stop and the names go on - a reader
    # still learns which files changed, which is the whole of the distinction
    # this channel exists for.
    code = a_code_host_finding(*(
        a_changed_file(
            A_NUMBERED_MODULE.format(number=number), patch=A_ONE_LINE_PATCH
        )
        for number in range(MOST_PATCH_LINES_ALL_TOLD + 1)
    ))

    Scenario() \
        .when(
            lambda: what_a_deployment_changed(
                SOME_SERVICE,
                THE_REVISION_DEPLOYED,
                platform=an_application_deployed_twice(),
                code=code,
                repository=a_repository()
            )
        ) \
        .then(_the_answer_mentions("not shown"))


@pytest.mark.unit
def test_a_repository_that_could_not_be_compared_raises() -> None:
    # Not an answer saying nothing changed. That answer rules the deployment out
    # as a cause, and a repository nobody could reach supports no such
    # conclusion - it must not arrive looking like one that does.
    refused = a_code_host_finding()
    refused.difference_between.side_effect = RepositoryUnreadable("no route to host")

    Scenario() \
        .when(
            attempting(
                lambda: what_a_deployment_changed(
                    SOME_SERVICE,
                    THE_REVISION_DEPLOYED,
                    platform=an_application_deployed_twice(),
                    code=refused,
                    repository=a_repository()
                )
            )
        ) \
        .then(an_error_was_raised(RepositoryUnreadable))


@pytest.mark.unit
def test_a_comparison_that_came_with_no_list_of_files_rules_nothing_out() -> None:
    # Said to have changed no file, the deploy is ruled out as the cause by an
    # answer that never said so - and said to have changed a great deal, it is made
    # likelier by one.
    code = a_code_host_finding(has_an_unlisted_side=True)

    Scenario() \
        .when(
            lambda: what_a_deployment_changed(
                SOME_SERVICE,
                THE_REVISION_DEPLOYED,
                platform=an_application_deployed_twice(),
                code=code,
                repository=a_repository()
            )
        ) \
        .then(all_of(
            _the_answer_does_not_mention("changed no file"),
            _the_answer_does_not_mention("changed a great deal"),
            _the_answer_mentions("what this deployment changed is not known")
        ))


@pytest.mark.unit
def test_a_side_with_no_list_of_files_is_said_beside_the_side_that_has_one() -> None:
    # What is listed is one side of two. Said alone, it reads as all of it.
    code = a_code_host_finding(
        ChangedFile(path=THE_SOURCE_FILE, status=FileStatus.MODIFIED),
        relation=Relation.DIVERGED,
        has_an_unlisted_side=True
    )

    Scenario() \
        .when(
            lambda: what_a_deployment_changed(
                SOME_SERVICE,
                THE_REVISION_DEPLOYED,
                platform=an_application_deployed_twice(),
                code=code,
                repository=a_repository()
            )
        ) \
        .then(all_of(
            _the_answer_mentions(THE_SOURCE_FILE),
            _the_answer_does_not_mention("changed a great deal"),
            _the_answer_mentions("what else this deployment changed is not known"),
            _not_every_file_is_listed()
        ))


@pytest.mark.unit
def test_a_deploy_ahead_of_the_one_before_it_is_said_as_it_always_was() -> None:
    # The ordinary deploy, and every recording's: nothing in what the model is
    # shown of it moves.
    code = a_code_host_finding(
        a_changed_file(THE_CONFIGURATION_FILE, patch=THE_PORT_THAT_MOVED)
    )

    Scenario() \
        .when(
            lambda: what_a_deployment_changed(
                SOME_SERVICE,
                THE_REVISION_DEPLOYED,
                platform=an_application_deployed_twice(),
                code=code,
                repository=a_repository()
            ).said
        ) \
        .then(the_answer_was([
            f"Deployment of revision {THE_REVISION_DEPLOYED} to {SOME_SERVICE}, compared "
            f"against {THE_REVISION_DEPLOYED_BEFORE} - the revision deployed before it.",
            f"modified {THE_CONFIGURATION_FILE}",
            "  @@ -24,4 +24,4 @@ cache:",
            "     host: cache.io-shop.svc.cluster.local",
            "  -  port: 6379",
            "  +  port: 6380"
        ]))


@pytest.mark.unit
def test_a_deploy_back_to_an_earlier_revision_says_it_went_back_and_what_it_took_away(
) -> None:
    # Listed by what it brought, a deploy back to an ancestor brought nothing,
    # and read as a deploy that changed no file at all - which rules it out.
    code = a_code_host_finding(
        relation=Relation.BEHIND,
        taken_away=(a_changed_file(THE_SCRAPE_CONFIGURATION, patch=THE_SCRAPE_REMOVED,
                                   status=FileStatus.REMOVED),)
    )

    Scenario() \
        .when(
            lambda: what_a_deployment_changed(
                SOME_SERVICE,
                THE_REVISION_DEPLOYED,
                platform=an_application_deployed_twice(),
                code=code,
                repository=a_repository()
            )
        ) \
        .then(all_of(
            _the_answer_mentions(f"It went back: {THE_REVISION_DEPLOYED} is in the history of "
                                 f"{THE_REVISION_DEPLOYED_BEFORE}"),
            _the_answer_mentions(f"removed {THE_SCRAPE_CONFIGURATION}"),
            _the_answer_mentions("-  port: metrics"),
            _the_answer_does_not_mention("changed no file")
        ))


@pytest.mark.unit
def test_a_deploy_from_another_line_that_brought_nothing_says_only_what_it_took_away(
) -> None:
    code = a_code_host_finding(
        relation=Relation.DIVERGED,
        merge_base=THE_MERGE_BASE,
        taken_away=(a_changed_file(THE_CONFIGURATION_FILE, patch=THE_PORT_THAT_MOVED),)
    )

    Scenario() \
        .when(
            lambda: what_a_deployment_changed(
                SOME_SERVICE,
                THE_REVISION_DEPLOYED,
                platform=an_application_deployed_twice(),
                code=code,
                repository=a_repository()
            )
        ) \
        .then(all_of(
            _the_answer_mentions(f"part at {THE_MERGE_BASE}. It took away what "
                                 f"{THE_REVISION_DEPLOYED_BEFORE} had changed since then:"),
            _the_answer_mentions(f"modified {THE_CONFIGURATION_FILE}"),
            _the_answer_does_not_mention("brought what")
        ))


@pytest.mark.unit
def test_a_deploy_from_another_line_says_what_it_brought_and_what_it_took_away() -> None:
    # Cut from before the revision that ran, it brings its own side and takes
    # the other's away - and said by its own side alone, it was half of what
    # changed. What it took away first: a file both sides changed is listed
    # twice, and its two patches compose only in the deploy's own order - back
    # to where the lines part, then on to what it deployed.
    code = a_code_host_finding(
        a_changed_file(THE_SOURCE_FILE, patch=A_ONE_LINE_PATCH),
        relation=Relation.DIVERGED,
        merge_base=THE_MERGE_BASE,
        taken_away=(a_changed_file(THE_CONFIGURATION_FILE, patch=THE_PORT_THAT_MOVED),)
    )

    Scenario() \
        .when(
            lambda: what_a_deployment_changed(
                SOME_SERVICE,
                THE_REVISION_DEPLOYED,
                platform=an_application_deployed_twice(),
                code=code,
                repository=a_repository()
            )
        ) \
        .then(all_of(
            _the_answer_says_in_order(
                f"part at {THE_MERGE_BASE}. It took away what {THE_REVISION_DEPLOYED_BEFORE} "
                f"had changed since then:",
                f"modified {THE_CONFIGURATION_FILE}",
                f"and brought what {THE_REVISION_DEPLOYED} changed since then:",
                f"modified {THE_SOURCE_FILE}")
        ))


@pytest.mark.unit
def test_a_deploy_from_another_line_with_no_merge_base_named_says_the_lines_parted() -> None:
    # Where the comparison names none, the model is told the lines parted - and
    # never that they part at "None", a commit it would go looking for.
    code = a_code_host_finding(
        a_changed_file(THE_SOURCE_FILE, patch=A_ONE_LINE_PATCH),
        relation=Relation.DIVERGED,
        merge_base=None
    )

    Scenario() \
        .when(
            lambda: what_a_deployment_changed(
                SOME_SERVICE,
                THE_REVISION_DEPLOYED,
                platform=an_application_deployed_twice(),
                code=code,
                repository=a_repository()
            )
        ) \
        .then(all_of(
            _the_answer_mentions("The two revisions are on lines of history that have parted."),
            _the_answer_does_not_mention("None")
        ))


@pytest.mark.unit
def test_a_copy_taken_away_says_why_it_has_no_diff() -> None:
    # Not the generic reason: the copy is text, and the comparison does carry a
    # diff for it - one against its source, which is not what removing it took
    # out. A wrong reason handed to a model is worse than none.
    code = a_code_host_finding(
        relation=Relation.BEHIND,
        taken_away=(ChangedFile(path=SOME_IMAGE, status=FileStatus.REMOVED,
                                copied_from=THE_SOURCE_FILE),)
    )

    Scenario() \
        .when(
            lambda: what_a_deployment_changed(
                SOME_SERVICE,
                THE_REVISION_DEPLOYED,
                platform=an_application_deployed_twice(),
                code=code,
                repository=a_repository()
            )
        ) \
        .then(all_of(
            _the_answer_mentions(f"it was a copy of {THE_SOURCE_FILE}"),
            _the_answer_does_not_mention("it is not text")
        ))


@pytest.mark.unit
def test_a_deploy_back_to_a_revision_holding_the_same_files_changed_no_file() -> None:
    # Neither side lists a file: the two revisions hold the same files, however
    # they stand in history.
    code = a_code_host_finding(relation=Relation.BEHIND)

    Scenario() \
        .when(
            lambda: what_a_deployment_changed(
                SOME_SERVICE,
                THE_REVISION_DEPLOYED,
                platform=an_application_deployed_twice(),
                code=code,
                repository=a_repository()
            )
        ) \
        .then(_the_answer_mentions("changed no file"))


@pytest.mark.unit
@pytest.mark.parametrize(("brought", "taken_away", "cut_off", "lists_every_file"), [
    (1, 0, False, True),
    (0, 0, False, True),
    (1, 0, True, False),
    (MOST_FILES_NAMED + 1, 0, False, False),
    (MOST_FILES_NAMED, 1, False, False)
], ids=["listed", "nothing", "cut-off", "more-than-named", "both-sides-past-named"])
def test_the_answer_says_whether_it_lists_every_file_the_two_revisions_differ_in(
        brought: int, taken_away: int, *, cut_off: bool, lists_every_file: bool) -> None:
    # Where it does, a file it does not name is as it was at the revision it
    # compares against - which the write-up says, and may only say there.
    code = a_code_host_finding(
        *_numbered_files(brought),
        more_files_than_listed=cut_off,
        relation=Relation.DIVERGED if taken_away else Relation.AHEAD,
        merge_base=THE_MERGE_BASE if taken_away else None,
        taken_away=_numbered_files(taken_away, from_number=brought)
    )

    Scenario() \
        .when(
            lambda: what_a_deployment_changed(
                SOME_SERVICE,
                THE_REVISION_DEPLOYED,
                platform=an_application_deployed_twice(),
                code=code,
                repository=a_repository()
            ).lists_every_file
        ) \
        .then(the_answer_was(lists_every_file))


@pytest.mark.unit
def test_a_deployment_with_nothing_before_it_lists_no_file() -> None:
    # No diff was read, so none is listed whole.
    Scenario() \
        .when(
            lambda: what_a_deployment_changed(
                SOME_SERVICE,
                THE_REVISION_DEPLOYED_BEFORE,
                platform=an_application_deployed_once(),
                code=a_code_host_finding(),
                repository=a_repository()
            ).lists_every_file
        ) \
        .then(the_answer_was(expected=False))


@pytest.mark.unit
@pytest.mark.parametrize(("revision", "platform", "comparison"), [
    (THE_REVISION_DEPLOYED, lambda: an_application_deployed_twice(),
     DeploymentComparison.COMPARED),
    (THE_REVISION_DEPLOYED_BEFORE, lambda: an_application_deployed_once(),
     DeploymentComparison.NOTHING_BEFORE_IT),
    (A_FLAG_NAME, lambda: an_application_deployed_twice(),
     DeploymentComparison.NOT_DEPLOYED),
    (THE_REVISION_DEPLOYED, lambda: an_application_whose_settings_were_edited(),
     DeploymentComparison.SAME_REVISION),
    (A_CHART_VERSION, lambda: an_application_synced_from(
        (THE_CHART_VERSION_BEFORE, A_CHART_REPOSITORY), (A_CHART_VERSION, A_CHART_REPOSITORY)
    ), DeploymentComparison.NO_COMMIT)
], ids=["compared", "nothing-before-it", "not-deployed", "same-revision", "no-commit"])
def test_the_answer_says_whether_a_comparison_was_made_and_why_not_where_none_was(
        revision: str, platform: Callable[[], Any], comparison: DeploymentComparison) -> None:
    # Only a comparison is a diff. The others are facts about the
    # history, said to a model in its words - and every other reader says them
    # in its own, which it can do only knowing which answer this is.
    Scenario() \
        .when(
            lambda: what_a_deployment_changed(
                SOME_SERVICE,
                revision,
                platform=platform(),
                code=a_code_host_finding(),
                repository=a_repository()
            ).comparison
        ) \
        .then(the_answer_was(comparison))


@pytest.mark.unit
def test_a_deployment_of_a_service_with_no_repository_says_nobody_can_compare_it() -> None:
    # Word for word, because each part is there to be read: that the revision was
    # deployed, that Argus was given no repository, and that this clears the
    # deployment of nothing. A model told only that nothing was found would rule it
    # out.
    code = a_code_host_finding()

    Scenario() \
        .when(
            lambda: what_a_deployment_changed(
                SOME_SERVICE,
                THE_REVISION_DEPLOYED,
                platform=an_application_deployed_twice(),
                code=code,
                repository=None
            )
        ) \
        .then(all_of(
            _the_answer_mentions(
                f"Revision [{THE_REVISION_DEPLOYED}] is a deployment of {SOME_SERVICE}, but "
                f"Argus was given no repository for that service, so what it changed cannot "
                f"be read. That says nothing for or against this deployment as the cause."
            ),
            _no_comparison_was_made(code)
        ))


@pytest.mark.unit
@pytest.mark.parametrize(("revision", "platform", "comparison"), [
    (THE_REVISION_DEPLOYED, lambda: an_application_deployed_twice(),
     DeploymentComparison.NO_REPOSITORY),
    (THE_REVISION_DEPLOYED_BEFORE, lambda: an_application_deployed_once(),
     DeploymentComparison.NOTHING_BEFORE_IT),
    (A_FLAG_NAME, lambda: an_application_deployed_twice(),
     DeploymentComparison.NOT_DEPLOYED),
    (THE_REVISION_DEPLOYED, lambda: an_application_whose_settings_were_edited(),
     DeploymentComparison.SAME_REVISION)
], ids=["deployed", "nothing-before-it", "not-deployed", "same-revision"])
def test_that_there_is_no_repository_is_said_only_where_one_would_have_been_compared(
        revision: str, platform: Callable[[], Any], comparison: DeploymentComparison) -> None:
    # The others are true whoever asks. Said in their place, a flag's name taken
    # for a revision would send somebody to declare a repository.
    Scenario() \
        .when(
            lambda: what_a_deployment_changed(
                SOME_SERVICE,
                revision,
                platform=platform(),
                code=a_code_host_finding(),
                repository=None
            ).comparison
        ) \
        .then(the_answer_was(comparison))


@pytest.mark.unit
def test_the_answer_says_which_two_revisions_it_is_about() -> None:
    # What reads this is a model rather than the caller that asked. A diff that
    # does not say what it is a diff of is one the reader has to trust it was
    # handed correctly, and a rollback is addressed to one of the two.
    code = a_code_host_finding(
        a_changed_file(THE_CONFIGURATION_FILE, patch=THE_PORT_THAT_MOVED)
    )

    Scenario() \
        .when(
            lambda: what_a_deployment_changed(
                SOME_SERVICE,
                THE_REVISION_DEPLOYED,
                platform=an_application_deployed_twice(),
                code=code,
                repository=a_repository()
            )
        ) \
        .then(all_of(
            _the_answer_mentions(THE_REVISION_DEPLOYED),
            _the_answer_mentions(THE_REVISION_DEPLOYED_BEFORE)
        ))


def a_changed_file(path: str,
                   patch: str | None,
                   status: FileStatus = FileStatus.MODIFIED) -> ChangedFile:
    """One entry of a comparison, where only the path and the diff matter."""
    return ChangedFile(path=path, status=status, patch=patch)


def a_code_host_finding(*files: ChangedFile,
                        more_files_than_listed: bool = False,
                        has_an_unlisted_side: bool = False,
                        relation: Relation = Relation.AHEAD,
                        merge_base: str | None = None,
                        taken_away: tuple[ChangedFile, ...] = ()) -> Any:
    """The code host, comparing two revisions and answering with the files
    named - and, for a deploy that is not ahead of the one before it, with what
    it took away.

    A double rather than the real adapter: what belongs here is what this module
    does with a difference once it has one, and reading a repository is the
    code host's subject and tested there. It serves its repositories and no pages of
    them, as a company's own does: whether a person can open a revision says nothing of
    whether it can be read, so no comparison here may turn on it.
    """
    code = create_autospec(CodeHostReads, instance=True)
    code.repository_at.side_effect = _the_repository_on_the_code_host
    code.where_to_read.return_value = None
    code.name_of.side_effect = _the_path_of_its_address
    code.difference_between.return_value = SourceDifference(
        base=THE_REVISION_DEPLOYED_BEFORE,
        head=THE_REVISION_DEPLOYED,
        files=tuple(files),
        more_files_than_listed=more_files_than_listed,
        has_an_unlisted_side=has_an_unlisted_side,
        relation=relation,
        merge_base=merge_base,
        taken_away=taken_away
    )

    return code


def an_application_deployed_once() -> Any:
    """A history with one entry: nothing was running before it."""
    return _a_history_of(
        (THE_REVISION_DEPLOYED_BEFORE, AN_EARLIER_DEPLOY_MINUTE)
    )


def an_application_deployed_twice() -> Any:
    """The ordinary case: one revision, and the one it replaced."""
    return _a_history_of(
        (THE_REVISION_DEPLOYED_BEFORE, AN_EARLIER_DEPLOY_MINUTE),
        (THE_REVISION_DEPLOYED, A_DEPLOY_MINUTE)
    )


def an_application_deployed_three_times() -> Any:
    """Three entries, so that "before" and "earliest" are different answers."""
    return _a_history_of(
        (A_REVISION_DEPLOYED_LONG_AGO, THE_EARLIEST_DEPLOY_MINUTE),
        (THE_REVISION_DEPLOYED_BEFORE, AN_EARLIER_DEPLOY_MINUTE),
        (THE_REVISION_DEPLOYED, A_DEPLOY_MINUTE)
    )


def an_application_whose_settings_were_edited() -> Any:
    """One revision, the one that replaced it, and then that one again with another image
    set on the application."""
    return _a_history_from(
        (THE_REVISION_DEPLOYED_BEFORE, AN_EARLIER_DEPLOY_MINUTE, THE_SOURCE),
        (THE_REVISION_DEPLOYED, A_DEPLOY_MINUTE, THE_SOURCE),
        (THE_REVISION_DEPLOYED, A_LATER_DEPLOY_MINUTE, THE_SOURCE_EDITED)
    )


def _a_history_of(*deployed: tuple[str, str]) -> Any:
    """The platform's history for one application, carrying the entries named,
    each synced from the one source."""
    return _a_history_from(*((revision, moment, THE_SOURCE) for revision, moment in deployed))


def _a_history_from(*deployed: tuple[str, str, str]) -> Any:
    """The same, each entry with the source it was synced from."""
    return _a_platform_recording(*(
        _a_deployment(revision, moment, source=source) for revision, moment, source in deployed
    ))


def an_application_synced_from(before: tuple[str, str | None],
                               deployed: tuple[str, str | None]) -> Any:
    """Two deployments, each by its revision and the address of what it was synced
    from, `None` where the platform did not say."""
    return _a_platform_recording(
        _a_deployment(before[0], AN_EARLIER_DEPLOY_MINUTE, repo_url=before[1]),
        _a_deployment(deployed[0], A_DEPLOY_MINUTE, repo_url=deployed[1])
    )


def _a_deployment(revision: str,
                  moment: str,
                  *,
                  source: str = THE_SOURCE,
                  repo_url: str | None = THE_CODE_HOST + SOME_REPOSITORY) -> DeploymentRecord:
    return DeploymentRecord(
        revision=revision,
        deployed_at=parse_iso(moment),
        applied=Applied(revision=revision, source=source),
        repo_url=repo_url,
        path=None,
        initiated_by=None
    )


def _a_platform_recording(*deployed: DeploymentRecord) -> Any:
    """The platform, whose history of the application is these."""
    platform = create_autospec(DeploymentPlatformReads, instance=True)
    platform.deployments_of.return_value = [*deployed]

    return platform


def _the_repository_on_the_code_host(repo_url: str) -> str | None:
    """The name of a repository the code host serves, and none for an address that is
    none of its."""
    if not repo_url.startswith(THE_CODE_HOST):
        return None

    return repo_url.removeprefix(THE_CODE_HOST)


def _the_answer_mentions(wanted: str) -> Assertion[DeploymentChanges]:
    """Something a model has to be able to read in the answer."""
    def assertion(answered: DeploymentChanges) -> bool:
        if not any(wanted in line for line in answered.said):
            raise AssertionError(
                f"Expected the answer to mention [{wanted}], and it says "
                f"{answered.said}."
            )

        return True

    return assertion


def _not_every_file_is_listed() -> Assertion[DeploymentChanges]:
    """The answer not claiming to name everything the two revisions differ in."""
    def assertion(changes: DeploymentChanges) -> bool:
        if changes.lists_every_file:
            raise AssertionError(
                "Expected the answer to say it does not list every file, and it "
                "says it does."
            )

        return True

    return assertion


def _the_answer_does_not_mention(unwanted: str) -> Assertion[DeploymentChanges]:
    """Something whose presence would mean the answer had lost its subject."""
    def assertion(answered: DeploymentChanges) -> bool:
        if any(unwanted in line for line in answered.said):
            raise AssertionError(
                f"Expected the answer not to mention [{unwanted}], and it says "
                f"{answered.said}."
            )

        return True

    return assertion


def _at_most_this_many_files_were_named(ceiling: int) -> Assertion[DeploymentChanges]:
    """How many of the changed paths reached the answer."""
    def assertion(answered: DeploymentChanges) -> bool:
        named = [
            line for line in answered.said
            if A_NUMBERED_MODULE.format(number="").rstrip(".py") in line
        ]

        if len(named) > ceiling:
            raise AssertionError(
                f"Expected at most [{ceiling}] files to be named, and "
                f"[{len(named)}] were."
            )

        return True

    return assertion


def _the_file_is_said_as(said: list[str]) -> Assertion[DeploymentChanges]:
    """What is said of the one file, under the line naming the two revisions."""
    def assertion(answered: DeploymentChanges) -> bool:
        _, *of_the_file = answered.said
        if of_the_file != said:
            raise AssertionError(f"Expected the file to be said as {said}, got {of_the_file}.")

        return True

    return assertion


def _the_answer_is(*wanted: str) -> Assertion[DeploymentChanges]:
    """These lines, and no other."""
    def assertion(answered: DeploymentChanges) -> bool:
        if answered.said != [*wanted]:
            raise AssertionError(
                f"Expected the answer to be {[*wanted]}, and it says {answered.said}."
            )

        return True

    return assertion


def _the_answer_opens_with(*wanted: str) -> Assertion[DeploymentChanges]:
    """These lines first, whatever follows them."""
    def assertion(answered: DeploymentChanges) -> bool:
        if answered.said[:len(wanted)] != [*wanted]:
            raise AssertionError(
                f"Expected the answer to open with {[*wanted]}, and it says {answered.said}."
            )

        return True

    return assertion


def _the_answer_says_in_order(*wanted: str) -> Assertion[DeploymentChanges]:
    """Each of these in some line of the answer, each after the one before it."""
    def assertion(answered: DeploymentChanges) -> bool:
        at = 0
        for one in wanted:
            found = next((place for place, line in enumerate(answered.said)
                          if place >= at and one in line), None)
            if found is None:
                raise AssertionError(
                    f"Expected the answer to say {list(wanted)} in that order, and "
                    f"[{one}] is not after what came before it in {answered.said}."
                )
            at = found + 1

        return True

    return assertion


def _numbered_files(count: int, from_number: int = 0) -> tuple[ChangedFile, ...]:
    """That many distinct files, where nothing about them but how many matters."""
    return tuple(a_changed_file(A_NUMBERED_MODULE.format(number=number), patch=None)
                 for number in range(from_number, from_number + count))


def _the_comparison_made_was(code: Any,
                             base: str,
                             head: str) -> Assertion[DeploymentChanges]:
    """Which two revisions the repository was actually asked about."""
    compare = code.difference_between

    def assertion(dont_care_answer: DeploymentChanges) -> bool:
        if not compare.call_args_list:
            raise AssertionError(
                f"Expected a comparison of [{base}] with [{head}], and no "
                f"comparison was asked for at all."
            )

        asked = compare.call_args_list[0]
        compared = (asked.args + tuple(asked.kwargs.values()))[:2]

        if compared != (base, head):
            raise AssertionError(
                f"Expected a comparison of [{base}] with [{head}], and "
                f"[{compared}] was asked for."
            )

        return True

    return assertion


def _the_comparison_was_made_in(code: Any, repository: str) -> Assertion[DeploymentChanges]:
    """Which repository was asked how the two revisions differ."""
    compare = code.difference_between

    def assertion(dont_care_answer: DeploymentChanges) -> bool:
        asked = [made.kwargs["repository"] for made in compare.call_args_list]

        if asked != [repository]:
            raise AssertionError(
                f"Expected one comparison, made in [{repository}], and they were made in {asked}."
            )

        return True

    return assertion


def _no_comparison_was_made(code: Any) -> Assertion[DeploymentChanges]:
    """That the repository was left alone.

    Asserted rather than assumed: there is nothing to compare in either of the
    cases this covers, and a call made anyway would be a request against a
    revision the history does not hold - answered by the API with a failure that
    reads as a repository problem.
    """
    compare = code.difference_between

    def assertion(dont_care_answer: DeploymentChanges) -> bool:
        if compare.call_args_list:
            raise AssertionError(
                f"Expected no comparison to be asked for, and "
                f"{compare.call_args_list} was."
            )

        return True

    return assertion


def _the_path_of_its_address(repo_url: str) -> str:
    """The code host's own name for the repository cloned from `repo_url`."""
    return "/".join(repo_url.removesuffix(".git").split("/")[-2:])
