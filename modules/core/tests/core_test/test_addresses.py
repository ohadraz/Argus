from __future__ import annotations

import pytest
from argus_testkit import Scenario, the_answer_was
from core import without_a_password

SOME_SETTING = "SOME_PLATFORM_URL"
_THE_SETTING_ALONE = f"what {SOME_SETTING} says"


@pytest.mark.unit
@pytest.mark.parametrize("address", [
    "http://some-host:9090/prometheus/", "https://some-host", "redis://some-host:6379/1",
    "unix:///run/redis.sock", "some-host:6379", ""
])
def test_an_address_with_no_password_is_said_as_it_was_written(address: str) -> None:
    Scenario() \
        .given(address) \
        .when(lambda: without_a_password(address, configured_in=SOME_SETTING)) \
        .then(the_answer_was(address))


@pytest.mark.unit
@pytest.mark.parametrize(("address", "said"), [
    pytest.param("http://bobi:kuki@some-host:9090/api", "http://some-host:9090/api",
                 id="a-user-and-a-password"),
    pytest.param("redis://:kuki@some-host:6379/1", "redis://some-host:6379/1",
                 id="a-password-alone"),
    pytest.param("redis://:ku@ki@some-host:6379", "redis://some-host:6379",
                 id="an-at-sign-in-the-password"),
    pytest.param("redis://some-host:6379/1?password=kuki", "redis://some-host:6379/1",
                 id="a-password-in-the-query"),
    pytest.param("unix://:kuki@/run/redis.sock", "unix:///run/redis.sock", id="a-socket"),
    pytest.param("http://bobi:kuki@[::1", "http://[::1", id="a-host-that-cannot-be-read")
])
def test_an_address_is_said_without_its_password(address: str, said: str) -> None:
    Scenario() \
        .given(address) \
        .when(lambda: without_a_password(address, configured_in=SOME_SETTING)) \
        .then(the_answer_was(said))


@pytest.mark.unit
@pytest.mark.parametrize("address", [
    pytest.param("redis://:ku/ki@some-host:6379", id="a-slash-ends-the-host-early"),
    pytest.param("redis://:ku#ki@some-host:6379", id="a-hash-ends-the-host-early"),
    pytest.param("bobi:kuki@some-host:6379", id="no-scheme"),
    pytest.param("bobi:ku://ki@some-host:6379", id="no-scheme-and-one-in-the-password"),
    pytest.param("redis://:ku/ki?ku@some-host:6379", id="a-slash-and-a-question-mark"),
    pytest.param("redis://:ku?ki@some-host:6379", id="a-question-mark-ends-the-host-early")
])
def test_where_a_password_cannot_be_told_from_the_rest_the_setting_is_said(address: str) -> None:
    Scenario() \
        .given(address) \
        .when(lambda: without_a_password(address, configured_in=SOME_SETTING)) \
        .then(the_answer_was(_THE_SETTING_ALONE))
