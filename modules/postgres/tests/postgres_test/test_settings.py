"""What a connection is opened with: the URL Argus's database settings compose."""
from __future__ import annotations

from urllib.parse import unquote, urlsplit

import pytest
from argus_testkit import Assertion, Scenario, as_handed
from postgres import DatabaseSettings


@pytest.mark.unit
def test_the_database_url_is_composed_from_the_four_settings() -> None:
    # `database_url` is composed from four settings and is the only one of the
    # five anything actually wants: a reader takes the answer rather than the
    # recipe.
    Scenario() \
        .given(
            some_user := "some-user",
            some_password := "some-password",
            some_host := "some-host",
            some_port := 6543
        ) \
        .when(
            lambda: as_handed(DatabaseSettings)(
                database_user=some_user,
                database_password=some_password,
                database_host=some_host,
                database_port=some_port
            )
        ) \
        .then(
            _the_database_url_is(
                f"postgresql://{some_user}:{some_password}@{some_host}:{some_port}/argus"
            )
        )


@pytest.mark.unit
def test_a_login_is_read_back_from_the_database_url_as_it_was_configured() -> None:
    # A password is whatever a deployment or its secret store chose. Put in the
    # URL as it stands, an `@` in it is read as the end of the login, a `/` as
    # the start of the database's name, and a space is refused outright.
    Scenario() \
        .given(
            user_holding_what_a_url_reserves := "argus@web",
            password_holding_what_a_url_reserves := "p@ss/w:rd word%",
            some_host := "some-host"
        ) \
        .when(
            lambda: as_handed(DatabaseSettings)(
                database_user=user_holding_what_a_url_reserves,
                database_password=password_holding_what_a_url_reserves,
                database_host=some_host
            )
        ) \
        .then(
            _the_login_in_the_url_is(user=user_holding_what_a_url_reserves,
                                     password=password_holding_what_a_url_reserves,
                                     host=some_host)
        )


def _the_database_url_is(expected: str) -> Assertion[DatabaseSettings]:
    """That the settings compose exactly this URL."""
    def the_database_url_is(settings: DatabaseSettings) -> bool:
        if settings.database_url != expected:
            raise AssertionError(
                f"Expected the database url [{expected}], "
                f"and it is [{settings.database_url}]."
            )

        return True

    return the_database_url_is


def _the_login_in_the_url_is(*, user: str, password: str,
                             host: str) -> Assertion[DatabaseSettings]:
    """That a reader of the URL takes from it the login, and the host, it was
    built from.

    Read back as a URL is read rather than compared with a spelling: which
    characters a URL may carry as they are is the standard's, and the claim is
    only that nothing of the login is lost or read as something else.
    """
    def the_login_in_the_url_is(settings: DatabaseSettings) -> bool:
        read = urlsplit(settings.database_url)
        read_back = (unquote(read.username or ""), unquote(read.password or ""), read.hostname)
        configured = (user, password, host)

        if read_back != configured:
            raise AssertionError(
                f"Expected the database url to be read as the user, password and host "
                f"{configured}, and [{settings.database_url}] is read as {read_back}."
            )

        return True

    return the_login_in_the_url_is
