"""Deploy history, said as `ChangeEvent`s, from the deployment platform's port.

What the platform recorded and how it is asked are the adapter's, and pinned in
its own suite. What is left here is the part that is Argus's: which deployments a
window holds, in what order the history is answered, what a deploy is said as -
and that a platform that did not answer is never "nothing was deployed".
"""

from __future__ import annotations

from dataclasses import replace
from datetime import timedelta
from typing import Any
from unittest.mock import create_autospec

import pytest
from argus_testkit import (
    Assertion,
    Scenario,
    all_of,
    an_error_was_raised,
    attempting,
    the_answer_was,
)
from code_host import CodeHostReads
from core import parse_iso, to_iso
from deployment_platform import (
    Applied,
    DeploymentPlatformError,
    DeploymentPlatformReads,
    DeploymentPlatformRefused,
    DeploymentPlatformUnavailable,
    DeploymentRecord,
)
from evidence_contract import ChangeEvent, ChangeKind, RevisionPages, RevisionSource, Window
from read_mcp_server.change_source import ChangeSourceUnavailable
from read_mcp_server.deploy_history import fetch_deploys, the_revisions_deployed

SOME_SERVICE = "kukibuki-service"
A_DEPLOY_MINUTE = "2026-08-20T11:05:00Z"
# Three deployments by who the platform says started them, told apart by
# revision.
ARGUS_S_ROLLBACK = "a1a1a1a1"
SOMEBODY_ELSE_S = "b2b2b2b2"
NOBODY_CAN_SAY_WHOSE = "c3c3c3c3"
A_WHILE = timedelta(hours=1)
A_WINDOW_AROUND_THE_DEPLOY = Window(start=parse_iso(A_DEPLOY_MINUTE) - A_WHILE,
                                    end=parse_iso(A_DEPLOY_MINUTE) + A_WHILE)
# What the application is synced from, as the platform's adapter spells it, and
# the same once somebody set another image on the application.
THE_SOURCE = "production, kukibuki:1.4.0"
THE_SOURCE_EDITED = "production, kukibuki:1.4.1"

# Where the code host says a revision can be read - its own pages, whatever
# they are.
SOME_PAGES = RevisionPages(repository_address="https://code.invalid/kuki/k8s-configs",
                           revision_address="https://code.invalid/kuki/k8s-configs/9f4c1e7b",
                           files_address="https://code.invalid/kuki/k8s-configs/9f4c1e7b/files")


@pytest.mark.unit
def test_a_recorded_deployment_becomes_a_deploy_event() -> None:
    some_revision = "9f4c1e7b2a3d5c8e"

    Scenario() \
        .given(platform := _a_platform_that_recorded(
            a_deployment_of(some_revision, at=A_DEPLOY_MINUTE)
        )) \
        .when(lambda: fetch_deploys(
            SOME_SERVICE,
            window=A_WINDOW_AROUND_THE_DEPLOY,
            platform=platform,
            code=a_code_host(),
            excluding_argus_s_own=False
        )) \
        .then(all_of(
            _the_deploys_are(some_revision),
            _every_deploy_is_of_kind(ChangeKind.DEPLOY),
            _the_first_deploy_took_effect_at(A_DEPLOY_MINUTE)
        ))


@pytest.mark.unit
def test_a_deploy_event_carries_who_deployed_it() -> None:
    some_username = "kuki"

    Scenario() \
        .given(platform := _a_platform_that_recorded(
            a_deployment_of(
                "dont-care-revision",
                at=A_DEPLOY_MINUTE,
                initiated_by=some_username
            )
        )) \
        .when(lambda: fetch_deploys(
            SOME_SERVICE,
            window=A_WINDOW_AROUND_THE_DEPLOY,
            platform=platform,
            code=a_code_host(),
            excluding_argus_s_own=False
        )) \
        .then(_the_first_deploy_was_made_by(some_username))


@pytest.mark.unit
def test_argus_s_own_deployments_are_left_out_where_asked() -> None:
    # A caller deciding what to undo must not read Argus's own rollback as
    # somebody else's change. Only what the platform's adapter says is Argus's
    # goes: a deployment nobody can say about is kept, since leaving it out
    # would be dropping a cause on a guess.
    Scenario() \
        .given(platform := _a_platform_that_recorded(
            a_deployment_of(ARGUS_S_ROLLBACK, at=A_DEPLOY_MINUTE, made_by_argus=True),
            a_deployment_of(SOMEBODY_ELSE_S, at=A_DEPLOY_MINUTE, made_by_argus=False),
            a_deployment_of(NOBODY_CAN_SAY_WHOSE, at=A_DEPLOY_MINUTE, made_by_argus=None)
        )) \
        .when(lambda: fetch_deploys(
            SOME_SERVICE,
            window=A_WINDOW_AROUND_THE_DEPLOY,
            platform=platform,
            code=a_code_host(),
            excluding_argus_s_own=True
        )) \
        .then(_the_deploys_are(SOMEBODY_ELSE_S, NOBODY_CAN_SAY_WHOSE))


@pytest.mark.unit
def test_argus_s_own_deployments_are_kept_where_not_asked() -> None:
    # The change channel the Investigator reads shows every deployment: Argus's
    # own rollback is part of what changed, and saying whose it was is the
    # actor's job, not a filter's.
    Scenario() \
        .given(platform := _a_platform_that_recorded(
            a_deployment_of(ARGUS_S_ROLLBACK, at=A_DEPLOY_MINUTE, made_by_argus=True)
        )) \
        .when(lambda: fetch_deploys(
            SOME_SERVICE,
            window=A_WINDOW_AROUND_THE_DEPLOY,
            platform=platform,
            code=a_code_host(),
            excluding_argus_s_own=False
        )) \
        .then(_the_deploys_are(ARGUS_S_ROLLBACK))


@pytest.mark.unit
def test_a_deploy_says_what_it_shipped_and_not_only_that_it_happened() -> None:
    # What this cost, measured on a real walk. Argus names two causes for a
    # deployment that broke a service - the code in it was bad, or a
    # configuration value in it was - and tells the model to prefer the second
    # "whenever the change that landed was to configuration rather than to
    # code". Nothing told it which had landed: the path was already read here
    # and went out as a suffix on the repository URL, while the summary - the
    # field a reader reads - said "deployed revision <sha>", which is true of
    # every deployment there has ever been.
    #
    # The walk ranked both readings, named the moved port in the second, and
    # chose the first. On that evidence either ranking is defensible, which is
    # the definition of evidence that does not decide anything.
    some_path = "deploy/values-production.yaml"

    Scenario() \
        .given(platform := _a_platform_that_recorded(
            a_deployment_of("dont-care-revision", at=A_DEPLOY_MINUTE, path=some_path)
        )) \
        .when(lambda: fetch_deploys(
            SOME_SERVICE,
            window=A_WINDOW_AROUND_THE_DEPLOY,
            platform=platform,
            code=a_code_host(),
            excluding_argus_s_own=False
        )) \
        .then(_the_first_deploy_says_it_shipped(some_path))


# What the code host calls the repository it is asked the name of.
SOME_REPOSITORY_NAME = "kuki/k8s-configs"


@pytest.mark.unit
@pytest.mark.parametrize(("repo_url", "path", "said"), [
    ("https://github.com/kuki/k8s-configs", "deploy",
     "deployed revision 9f4c1e7b from the kuki/k8s-configs repository's deploy/ directory"),
    ("https://github.com/kuki/k8s-configs", "apps/shop/",
     "deployed revision 9f4c1e7b from the kuki/k8s-configs repository's apps/shop/ directory"),
    (None, "deploy", "deployed revision 9f4c1e7b from the deploy/ directory"),
    ("https://github.com/kuki/k8s-configs", None,
     "deployed revision 9f4c1e7b from the kuki/k8s-configs repository"),
    (None, None, "deployed revision 9f4c1e7b")
], ids=["repository and directory", "a directory ending in a slash", "no repository",
        "no directory", "neither"])
def test_a_deploy_says_its_revision_and_which_repository_and_directory_it_came_from(
    repo_url: str | None, path: str | None, said: str
) -> None:
    # The directory alone is half an address: every repository has a deploy/.
    # Named as its host names it, which is what tells two repositories apart -
    # never the whole address, which says nothing more to a reader.
    Scenario() \
        .given(platform := _a_platform_that_recorded(
            a_deployment_of("9f4c1e7b", at=A_DEPLOY_MINUTE, repo_url=repo_url, path=path)
        )) \
        .when(lambda: fetch_deploys(
            SOME_SERVICE,
            window=A_WINDOW_AROUND_THE_DEPLOY,
            platform=platform,
            code=a_code_host(),
            excluding_argus_s_own=False
        )[0].summary) \
        .then(the_answer_was(said))


@pytest.mark.unit
def test_a_deploy_carries_where_the_code_host_says_its_revision_can_be_opened() -> None:
    # The summary says where a deploy came from in words, and a reader of the
    # document wants to open it. Worked out here, where the repository is
    # read, so nothing that draws a page has to know whose pages they are -
    # and asked of the code host, which is the one that knows them.
    some_repo_url = "https://github.com/kuki/k8s-configs"
    some_revision = "9f4c1e7b"
    some_path = "deploy"
    code = a_code_host(serving=SOME_REPOSITORY_NAME, where_to_read=SOME_PAGES)

    Scenario() \
        .given(platform := _a_platform_that_recorded(
            a_deployment_of(some_revision, at=A_DEPLOY_MINUTE, repo_url=some_repo_url,
                            path=some_path)
        )) \
        .when(lambda: fetch_deploys(
            SOME_SERVICE,
            window=A_WINDOW_AROUND_THE_DEPLOY,
            platform=platform,
            code=code,
            excluding_argus_s_own=False
        )[0].revision_source) \
        .then(all_of(
            the_answer_was(RevisionSource(repository=SOME_REPOSITORY_NAME,
                                          directory=some_path, pages=SOME_PAGES)),
            _the_pages_were_asked_for(code, some_repo_url, some_revision, some_path)
        ))


@pytest.mark.unit
@pytest.mark.parametrize(("path", "directory"), [
    pytest.param("/apps/shop/", "apps/shop", id="a directory"),
    pytest.param("/", None, id="the root"),
    pytest.param(None, None, id="nowhere said")
])
def test_a_deploy_from_a_repository_with_no_pages_still_names_it_and_its_directory(
    path: str | None, directory: str | None
) -> None:
    # What the code host can read and what a person can open are two facts. A company's
    # own host serves the one, and Argus may know no page of it.
    code = a_code_host(serving=SOME_REPOSITORY_NAME, where_to_read=None)

    Scenario() \
        .given(platform := _a_platform_that_recorded(
            a_deployment_of("9f4c1e7b", at=A_DEPLOY_MINUTE, path=path)
        )) \
        .when(lambda: fetch_deploys(
            SOME_SERVICE,
            window=A_WINDOW_AROUND_THE_DEPLOY,
            platform=platform,
            code=code,
            excluding_argus_s_own=False
        )[0].revision_source) \
        .then(the_answer_was(RevisionSource(repository=SOME_REPOSITORY_NAME,
                                            directory=directory, pages=None)))


@pytest.mark.unit
def test_a_deploy_from_a_repository_the_code_host_does_not_serve_has_no_source() -> None:
    # Whatever pages it has: named, the repository would be asked of a host that is
    # not its own.
    code = a_code_host(serving=None, where_to_read=SOME_PAGES)

    Scenario() \
        .given(platform := _a_platform_that_recorded(
            a_deployment_of("9f4c1e7b", at=A_DEPLOY_MINUTE)
        )) \
        .when(lambda: fetch_deploys(
            SOME_SERVICE,
            window=A_WINDOW_AROUND_THE_DEPLOY,
            platform=platform,
            code=code,
            excluding_argus_s_own=False
        )[0].revision_source) \
        .then(the_answer_was(None))


@pytest.mark.unit
def test_a_deploy_from_no_repository_said_has_no_revision_to_open() -> None:
    code = a_code_host(serving=SOME_REPOSITORY_NAME, where_to_read=SOME_PAGES)

    Scenario() \
        .given(platform := _a_platform_that_recorded(
            a_deployment_of("9f4c1e7b", at=A_DEPLOY_MINUTE, repo_url=None)
        )) \
        .when(lambda: fetch_deploys(
            SOME_SERVICE,
            window=A_WINDOW_AROUND_THE_DEPLOY,
            platform=platform,
            code=code,
            excluding_argus_s_own=False
        )[0].revision_source) \
        .then(the_answer_was(None))


@pytest.mark.unit
def test_deploys_outside_the_window_are_discarded() -> None:
    # The platform answers with an application's entire history, so the window
    # is this channel's own job.
    before_the_window = a_while_before(to_iso(A_WINDOW_AROUND_THE_DEPLOY.start))
    after_the_window = a_while_after(to_iso(A_WINDOW_AROUND_THE_DEPLOY.end))
    the_revision_deployed_inside_the_window = "inside"

    Scenario() \
        .given(platform := _a_platform_that_recorded(
            a_deployment_of("deployed-before-the-window", at=before_the_window),
            a_deployment_of(the_revision_deployed_inside_the_window, at=A_DEPLOY_MINUTE),
            a_deployment_of("deployed-after-the-window", at=after_the_window)
        )) \
        .when(lambda: fetch_deploys(
            SOME_SERVICE,
            window=A_WINDOW_AROUND_THE_DEPLOY,
            platform=platform,
            code=a_code_host(),
            excluding_argus_s_own=False
        )) \
        .then(_the_deploys_are(the_revision_deployed_inside_the_window))


@pytest.mark.unit
def test_an_application_that_never_deployed_yields_no_events() -> None:
    Scenario() \
        .given(platform := _a_platform_that_recorded()) \
        .when(lambda: fetch_deploys(
            SOME_SERVICE,
            window=A_WINDOW_AROUND_THE_DEPLOY,
            platform=platform,
            code=a_code_host(),
            excluding_argus_s_own=False
        )) \
        .then(_no_deploys_were_returned())


@pytest.mark.unit
@pytest.mark.parametrize(
    "failure",
    [DeploymentPlatformUnavailable("platform is down"),
     DeploymentPlatformRefused("not this answer")],
    ids=["unreachable", "refused"]
)
def test_a_platform_that_did_not_answer_raises_rather_than_reporting_no_changes(
    failure: DeploymentPlatformError
) -> None:
    # "The deploy API was down" and "nothing changed" are opposite facts.
    # Collapsing them would let an outage become evidence of absence.
    Scenario() \
        .given(platform := _a_platform_failing_with(failure)) \
        .when(attempting(lambda: fetch_deploys(
            SOME_SERVICE,
            window=A_WINDOW_AROUND_THE_DEPLOY,
            platform=platform,
            code=a_code_host(),
            excluding_argus_s_own=False
        ))) \
        .then(an_error_was_raised(ChangeSourceUnavailable))


@pytest.mark.unit
def test_every_revision_deployed_comes_back_with_no_window_applied() -> None:
    # What a deployment is compared against is the revision deployed before it,
    # and that revision is under no obligation to fall inside any window an
    # investigation happens to be reading. Windowed, the comparison would silently
    # be against whatever the window's oldest entry happened to be - a diff of the
    # wrong thing, indistinguishable from a diff of the right one.
    Scenario() \
        .given(platform := _a_platform_that_recorded(
            a_deployment_of("long-ago", at=a_while_before(A_DEPLOY_MINUTE)),
            a_deployment_of("just-now", at=A_DEPLOY_MINUTE)
        )) \
        .when(lambda: the_revisions_deployed(SOME_SERVICE, platform=platform,
                                             code=a_code_host())) \
        .then(_the_deploys_are("long-ago", "just-now"))


@pytest.mark.unit
def test_the_revisions_deployed_are_answered_oldest_first() -> None:
    # The order is the whole of how "the revision deployed before this one" is
    # found. The platform's own ordering is its business and not a promise a
    # diagnosis may rest on, so the history is put in time order here.
    Scenario() \
        .given(platform := _a_platform_that_recorded(
            a_deployment_of("second", at=A_DEPLOY_MINUTE),
            a_deployment_of("first", at=a_while_before(A_DEPLOY_MINUTE))
        )) \
        .when(lambda: the_revisions_deployed(SOME_SERVICE, platform=platform,
                                             code=a_code_host())) \
        .then(_the_deploys_are("first", "second"))


@pytest.mark.unit
def test_a_revision_deployed_again_with_nothing_between_is_one_deployment() -> None:
    # A sync made again with nothing changed adds an entry and deploys nothing.
    # Counted as a deployment, the revision before it would be itself. Dated by
    # the first of the two, which is when it began to serve.
    Scenario() \
        .given(platform := _a_platform_that_recorded(
            a_deployment_of("synced-twice", at=A_DEPLOY_MINUTE),
            a_deployment_of("synced-twice", at=a_while_after(A_DEPLOY_MINUTE))
        )) \
        .when(lambda: the_revisions_deployed(SOME_SERVICE, platform=platform,
                                             code=a_code_host())) \
        .then(all_of(
            _the_deploys_are("synced-twice"),
            _the_first_deploy_took_effect_at(A_DEPLOY_MINUTE)
        ))


@pytest.mark.unit
def test_a_source_edited_at_one_revision_is_a_deployment_of_its_own() -> None:
    # What a rollback goes by, and one rule for both: the revision alone would
    # leave out every deployment of an image set on the application.
    Scenario() \
        .given(platform := _a_platform_that_recorded(
            a_deployment_of("one-commit", at=A_DEPLOY_MINUTE),
            a_deployment_of("one-commit", at=a_while_after(A_DEPLOY_MINUTE),
                            source=THE_SOURCE_EDITED)
        )) \
        .when(lambda: the_revisions_deployed(SOME_SERVICE, platform=platform,
                                             code=a_code_host())) \
        .then(_the_deploys_are("one-commit", "one-commit"))


@pytest.mark.unit
def test_a_revision_returned_to_is_a_deployment_of_its_own() -> None:
    # A rollback, Argus's own included. What ran between is why it is not the
    # deployment it was the first time.
    Scenario() \
        .given(platform := _a_platform_that_recorded(
            a_deployment_of("good", at=a_while_before(A_DEPLOY_MINUTE)),
            a_deployment_of("bad", at=A_DEPLOY_MINUTE),
            a_deployment_of("good", at=a_while_after(A_DEPLOY_MINUTE))
        )) \
        .when(lambda: the_revisions_deployed(SOME_SERVICE, platform=platform,
                                             code=a_code_host())) \
        .then(_the_deploys_are("good", "bad", "good"))


@pytest.mark.unit
def test_an_application_that_never_deployed_has_no_revisions_to_answer_with() -> None:
    Scenario() \
        .given(platform := _a_platform_that_recorded()) \
        .when(lambda: the_revisions_deployed(SOME_SERVICE, platform=platform,
                                             code=a_code_host())) \
        .then(_no_deploys_were_returned())


@pytest.mark.unit
def test_the_history_is_asked_of_the_application_named() -> None:
    Scenario() \
        .given(platform := _a_platform_that_recorded()) \
        .when(lambda: the_revisions_deployed(SOME_SERVICE, platform=platform,
                                             code=a_code_host())) \
        .then(lambda _: _the_history_was_asked_of(platform, SOME_SERVICE))


@pytest.mark.unit
def test_a_deploy_is_said_in_the_one_spelling_of_its_moment() -> None:
    # What a model is sent, and what it is compared with, is UTC to the second
    # whatever zone the platform's adapter read the moment in.
    a_deployment = replace(a_deployment_of("9f4c1e7b", at=A_DEPLOY_MINUTE),
                           deployed_at=parse_iso("2026-08-20T13:05:00+02:00"))

    Scenario() \
        .given(platform := _a_platform_that_recorded(a_deployment)) \
        .when(lambda: the_revisions_deployed(SOME_SERVICE, platform=platform,
                                             code=a_code_host())) \
        .then(_the_first_deploy_took_effect_at(A_DEPLOY_MINUTE))


def a_while_before(moment: str) -> str:
    return to_iso(parse_iso(moment) - A_WHILE)


def a_while_after(moment: str) -> str:
    return to_iso(parse_iso(moment) + A_WHILE)


def a_deployment_of(revision: str,
                    at: str,
                    initiated_by: str | None = "kuki",
                    repo_url: str | None = "https://github.com/kuki/k8s-configs",
                    path: str | None = "apps/target-service/production",
                    *, made_by_argus: bool | None = None,
                    source: str = THE_SOURCE
                    ) -> DeploymentRecord:
    return DeploymentRecord(
        revision=revision,
        deployed_at=parse_iso(at),
        applied=Applied(revision=revision, source=source),
        repo_url=repo_url,
        path=path,
        initiated_by=initiated_by,
        made_by_argus=made_by_argus
    )


def a_code_host(serving: str | None = None, where_to_read: RevisionPages | None = None) -> Any:
    """The code host's reads port, serving whatever repository it is asked of under the
    name `serving` and saying a revision is read at `where_to_read` - none served and
    nowhere, unless a test says otherwise."""
    code = create_autospec(CodeHostReads, instance=True)
    code.repository_at.return_value = serving
    code.where_to_read.return_value = where_to_read
    code.name_of.return_value = SOME_REPOSITORY_NAME
    return code


def _the_pages_were_asked_for(code: Any,
                              repo_url: str,
                              revision: str,
                              path: str) -> Assertion[Any]:
    def assertion(_: Any) -> bool:
        asked = [call.args for call in code.where_to_read.call_args_list]

        if asked != [(repo_url, revision, path)]:
            raise AssertionError(
                f"Expected the code host asked once where [{revision}] of [{repo_url}] "
                f"at [{path}] is read, and it was asked {asked}."
            )

        return True

    return assertion


def _a_platform_that_recorded(*deployments: DeploymentRecord) -> Any:
    platform = create_autospec(DeploymentPlatformReads, instance=True)
    platform.deployments_of.return_value = list(deployments)
    return platform


def _a_platform_failing_with(failure: DeploymentPlatformError) -> Any:
    platform = create_autospec(DeploymentPlatformReads, instance=True)
    platform.deployments_of.side_effect = failure
    return platform


def _the_history_was_asked_of(platform: Any, service: str) -> bool:
    asked = [call.args for call in platform.deployments_of.call_args_list]

    if asked != [(service,)]:
        raise AssertionError(
            f"Expected the history of [{service}] to be asked for once, and "
            f"the platform was asked {asked}."
        )

    return True


def _the_deploys_are(*expected_revisions: str) -> Assertion[list[ChangeEvent]]:
    def assertion(deploys: list[ChangeEvent]) -> bool:
        actual = [deploy.reference for deploy in deploys]

        if actual != list(expected_revisions):
            raise AssertionError(
                f"Expected deploys of {list(expected_revisions)}, got {actual}."
            )

        return True

    return assertion


def _no_deploys_were_returned() -> Assertion[list[ChangeEvent]]:
    def assertion(deploys: list[ChangeEvent]) -> bool:
        if deploys:
            raise AssertionError(f"Expected no deploys, got {len(deploys)}.")

        return True

    return assertion


def _every_deploy_is_of_kind(expected_kind: ChangeKind) -> Assertion[list[ChangeEvent]]:
    def assertion(deploys: list[ChangeEvent]) -> bool:
        kinds = {deploy.kind for deploy in deploys}

        if kinds != {expected_kind}:
            raise AssertionError(f"Expected only [{expected_kind}], got {kinds}.")

        return True

    return assertion


def _the_first_deploy_took_effect_at(expected_moment: str) -> Assertion[list[ChangeEvent]]:
    def assertion(deploys: list[ChangeEvent]) -> bool:
        if to_iso(deploys[0].occurred_at) != expected_moment:
            raise AssertionError(
                f"Expected the deploy at [{expected_moment}], got "
                f"[{to_iso(deploys[0].occurred_at)}]."
            )

        return True

    return assertion


def _the_first_deploy_was_made_by(expected_actor: str) -> Assertion[list[ChangeEvent]]:
    def assertion(deploys: list[ChangeEvent]) -> bool:
        if deploys[0].actor != expected_actor:
            raise AssertionError(
                f"Expected the deploy to be made by [{expected_actor}], got "
                f"[{deploys[0].actor}]."
            )

        return True

    return assertion


def _the_first_deploy_says_it_shipped(expected_path: str) -> Assertion[list[ChangeEvent]]:
    """That the summary names what the deployment touched, not only that one
    happened.

    Against `summary`, and that is the point of the test: the field the model
    reads said "deployed revision <sha>" - which is true of every deployment
    there has ever been.
    """
    def assertion(deploys: list[ChangeEvent]) -> bool:
        summary = deploys[0].summary

        if expected_path not in summary:
            raise AssertionError(
                f"Expected the deploy to say it shipped [{expected_path}], got "
                f"[{summary}]."
            )

        return True

    return assertion
