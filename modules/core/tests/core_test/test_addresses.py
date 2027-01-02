from __future__ import annotations

from pathlib import Path
from typing import Annotated

import pytest
from argus_testkit import (
    Assertion,
    Scenario,
    all_of,
    an_error_was_raised,
    attempting,
    the_answer_was,
    the_error_mentioned,
    the_logged_error_left_out,
)
from core import (
    AddressStr,
    DeclaredSettings,
    PasswordlessAddressStr,
    a_route_over,
    an_address_over,
    refuse_two_credentials,
    without_a_password,
)
from pydantic import AfterValidator, BaseModel, ValidationError
from pydantic_settings import SettingsConfigDict

SOME_SETTING = "SOME_PLATFORM_URL"
_THE_SETTING_ALONE = f"what {SOME_SETTING} says"

# The parts of a password, each looked for by itself: what refuses it may say one alone.
A_PART_OF_A_PASSWORD = "kukibuki"
ANOTHER_PART_OF_IT = "shukiduki"


_AS_A_KUKI_ADDRESS_IS_WRITTEN = "kuki://host:port or buki:///path"

_KukiAddressStr = Annotated[str, AfterValidator(an_address_over(
    "kuki", "buki", written_as=_AS_A_KUKI_ADDRESS_IS_WRITTEN, may_name_no_host=True
))]


class _APlace(BaseModel):
    url: AddressStr


_KukiRouteStr = Annotated[str, AfterValidator(a_route_over("kuki"))]


class _SomeSettings(DeclaredSettings):
    some_platform_url: AddressStr = ""
    some_keyed_platform_url: PasswordlessAddressStr = ""
    some_kuki_url: _KukiAddressStr = ""
    some_places: tuple[_APlace, ...] = ()
    some_kuki_path: _KukiRouteStr = "/some/path"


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


@pytest.mark.unit
@pytest.mark.parametrize("address", [
    pytest.param("http://some-host:9090/prometheus", id="a-port-and-a-path"),
    pytest.param("https://some-host", id="a-host-alone"),
    pytest.param("http://bobi:ku%2Fki%40@some-host:9090", id="a-password-percent-encoded"),
    pytest.param("http://[::1]:9090", id="an-ipv6-host"),
    pytest.param("http://some-host?team=kuki", id="a-query"),
    pytest.param("http://:kuki@some-host:9090", id="a-password-and-no-user"),
    pytest.param("HTTP://some-host:9090", id="a-scheme-in-capitals"),
    pytest.param("", id="nothing-at-all")
])
def test_an_address_that_can_be_read_is_kept_as_it_was_written(address: str) -> None:
    Scenario() \
        .given(address) \
        .when(lambda: _SomeSettings(some_platform_url=address).some_platform_url) \
        .then(the_answer_was(address))


@pytest.mark.unit
@pytest.mark.parametrize("setting", ["some_platform_url", "some_keyed_platform_url"])
@pytest.mark.parametrize(("address", "read"), [
    pytest.param("http://some-host:9090/", "http://some-host:9090", id="after-the-host"),
    pytest.param("http://some-host/prometheus/", "http://some-host/prometheus",
                 id="after-a-path"),
    pytest.param("http://some-host//", "http://some-host", id="two-of-them")
])
def test_a_slash_at_the_end_of_an_address_is_cut(address: str, read: str, setting: str) -> None:
    # As one is copied from a browser. Every path asked under it begins with its own.
    Scenario() \
        .given(address) \
        .when(lambda: getattr(_SomeSettings.model_validate({setting: address}), setting)) \
        .then(the_answer_was(read))


@pytest.mark.unit
@pytest.mark.parametrize("route", [
    pytest.param("/some/{kuki}/path", id="its-placeholder"),
    pytest.param("/{kuki}/{kuki}", id="its-placeholder-twice"),
    pytest.param("/some/path", id="nothing-named"),
    pytest.param("/some/{{kuki}}", id="a-brace-that-is-only-a-brace")
])
def test_a_route_over_its_placeholder_is_kept_as_it_was_written(route: str) -> None:
    Scenario() \
        .given(route) \
        .when(lambda: _SomeSettings(some_kuki_path=route).some_kuki_path) \
        .then(the_answer_was(route))


@pytest.mark.unit
@pytest.mark.parametrize(("route", "said"), [
    pytest.param("/some/{buki}", "names ['buki']", id="another-name"),
    pytest.param("/{kuki}/{buki}", "names ['buki']", id="another-beside-it"),
    pytest.param("/some/{}", "names ['']", id="no-name"),
    pytest.param("/some/{kuki.buki}", "names ['kuki.buki']", id="a-part-of-it"),
    pytest.param("/some/{kuki:d}", "names ['kuki']", id="written-as-a-number"),
    pytest.param("/some/{kuki!x}", "names ['kuki']", id="turned-into-something-else"),
    pytest.param("some/{kuki}", "begins with a slash", id="no-slash-at-its-start"),
    pytest.param("/some/{kuki", "no route that can be read", id="a-brace-left-open"),
    pytest.param("/some/kuki}", "no route that can be read", id="a-brace-never-opened")
])
def test_a_route_that_could_not_be_filled_is_refused_as_it_is_read(
    route: str, said: str
) -> None:
    Scenario() \
        .given(route) \
        .when(attempting(lambda: _SomeSettings(some_kuki_path=route))) \
        .then(all_of(
            an_error_was_raised(ValidationError),
            the_error_mentioned("some_kuki_path"),
            the_error_mentioned(said)
        ))


@pytest.mark.unit
@pytest.mark.parametrize("address", [
    pytest.param("some-host:9090", id="no-scheme"),
    pytest.param("some-host", id="a-host-alone"),
    pytest.param("http:/some-host:9090", id="one-slash"),
    pytest.param("htps://some-host:9090", id="a-scheme-mistyped"),
    pytest.param("redis://some-host:6379", id="a-scheme-that-is-not-http"),
    pytest.param("http://", id="no-host"),
    pytest.param("http://:9090", id="a-port-and-no-host"),
    pytest.param("http://some-host:65536", id="a-port-too-high"),
    pytest.param("http://some-host:kuki", id="a-port-that-is-no-number"),
    pytest.param("http://[::1", id="a-bracket-left-open"),
    pytest.param("http://[v1.kuki]", id="an-ip-version-nobody-knows"),
    pytest.param("http://some-host ", id="a-space-at-the-end"),
    pytest.param(" http://some-host", id="a-space-at-the-start"),
    pytest.param("http://some host", id="a-space-in-the-host"),
    pytest.param("http://some-h\N{LATIN SMALL LETTER O WITH DIAERESIS}st",
                 id="a-letter-that-is-not-ascii"),
    pytest.param("http://some%zzhost", id="a-percent-sign-that-writes-nothing")
])
def test_an_address_nobody_can_read_is_refused_with_how_one_is_written(address: str) -> None:
    Scenario() \
        .given(address) \
        .when(attempting(lambda: _SomeSettings(some_platform_url=address))) \
        .then(all_of(
            an_error_was_raised(ValidationError),
            the_error_mentioned("some_platform_url"),
            the_error_mentioned("http://host:port or https://host:port")
        ))


@pytest.mark.unit
@pytest.mark.parametrize("some_password", [
    pytest.param(f"{A_PART_OF_A_PASSWORD}{odd}{ANOTHER_PART_OF_IT}", id=name)
    for odd, name in (("/", "a-slash"), ("#", "a-hash"), ("?", "a-question-mark"),
                      ("[", "a-bracket"), ("%", "a-percent-sign"), (" ", "a-space"),
                      ("\N{ACCOUNT OF}", "a-character-that-holds-a-slash"))
])
def test_a_password_that_makes_an_address_unreadable_is_refused_without_being_said(
    some_password: str, tmp_path: Path
) -> None:
    # As a deployment sets them: one by itself, and one inside a list.
    an_address = f"http://bobi:{some_password}@some-host:9090"
    an_env_file = tmp_path / ".env"
    an_env_file.write_text(f"SOME_PLATFORM_URL='{an_address}'\n"
                           f"SOME_PLACES='[{{\"url\": \"{an_address}\"}}]'\n",
                           encoding="utf-8")

    class _SettingsInThatFile(_SomeSettings):
        model_config = SettingsConfigDict(env_file=an_env_file)

    Scenario() \
        .given(an_env_file) \
        .when(attempting(lambda: _SettingsInThatFile())) \
        .then(all_of(
            an_error_was_raised(ValidationError),
            the_error_mentioned("some_platform_url"),
            the_error_mentioned("some_places"),
            _neither_part_of_the_password_was_said()
        ))


@pytest.mark.unit
@pytest.mark.parametrize("address", [
    pytest.param(f"https://bobi:{A_PART_OF_A_PASSWORD}@some-host", id="a-user-and-a-password"),
    pytest.param(f"https://:{A_PART_OF_A_PASSWORD}@some-host", id="a-password-alone"),
    pytest.param(f"https://{A_PART_OF_A_PASSWORD}@some-host", id="a-user-alone")
])
def test_a_password_in_the_address_of_a_platform_asked_by_a_key_is_refused_without_being_said(
    address: str
) -> None:
    Scenario() \
        .given(address) \
        .when(attempting(lambda: _SomeSettings(some_keyed_platform_url=address))) \
        .then(all_of(
            an_error_was_raised(ValidationError),
            the_error_mentioned("some_keyed_platform_url"),
            the_error_mentioned("a user or a password"),
            _neither_part_of_the_password_was_said()
        ))


@pytest.mark.unit
@pytest.mark.parametrize("address", [
    pytest.param("https://some-host:8097/api", id="a-port-and-a-path"),
    pytest.param("", id="nothing-at-all")
])
def test_the_address_of_a_platform_asked_by_a_key_is_kept_as_it_was_written(
    address: str
) -> None:
    Scenario() \
        .given(address) \
        .when(lambda: _SomeSettings(some_keyed_platform_url=address).some_keyed_platform_url) \
        .then(the_answer_was(address))


@pytest.mark.unit
def test_an_address_nobody_can_read_is_refused_where_a_password_would_be_too() -> None:
    Scenario() \
        .given(an_address := "https://some-host:kuki") \
        .when(attempting(lambda: _SomeSettings(some_keyed_platform_url=an_address))) \
        .then(all_of(
            an_error_was_raised(ValidationError),
            the_error_mentioned("no address that can be read")
        ))


@pytest.mark.unit
@pytest.mark.parametrize("setting", ["some_platform_url", "some_keyed_platform_url",
                                     "some_kuki_url"])
def test_a_mistyped_scheme_is_refused_without_saying_the_password_after_it(setting: str) -> None:
    # A client that does not know the scheme says the whole address as it refuses it.
    Scenario() \
        .given(an_address := f"htps://bobi:{A_PART_OF_A_PASSWORD}@some-host:9090") \
        .when(attempting(lambda: _SomeSettings.model_validate({setting: an_address}))) \
        .then(all_of(
            an_error_was_raised(ValidationError),
            the_error_mentioned(setting),
            _neither_part_of_the_password_was_said()
        ))


@pytest.mark.unit
@pytest.mark.parametrize("address", [
    pytest.param("kuki://some-host:6379/1", id="a-host-and-a-port"),
    pytest.param("kuki://", id="no-host"),
    pytest.param("buki:///run/buki.sock", id="the-other-scheme"),
    pytest.param("", id="nothing-at-all")
])
def test_an_address_over_the_schemes_a_package_names_is_kept_as_it_was_written(
    address: str
) -> None:
    Scenario() \
        .given(address) \
        .when(lambda: _SomeSettings(some_kuki_url=address).some_kuki_url) \
        .then(the_answer_was(address))


@pytest.mark.unit
def test_an_address_over_none_of_the_schemes_a_package_names_is_refused_with_how_one_is_written(
) -> None:
    Scenario() \
        .given(an_address := "http://some-host:9090") \
        .when(attempting(lambda: _SomeSettings(some_kuki_url=an_address))) \
        .then(all_of(
            an_error_was_raised(ValidationError),
            the_error_mentioned(_AS_A_KUKI_ADDRESS_IS_WRITTEN)
        ))


@pytest.mark.unit
@pytest.mark.parametrize("address", [
    pytest.param(f"https://bobi:{A_PART_OF_A_PASSWORD}@some-host", id="a-user-and-a-password"),
    pytest.param(f"https://:{A_PART_OF_A_PASSWORD}@some-host", id="a-password-alone"),
    pytest.param(f"https://{A_PART_OF_A_PASSWORD}@some-host", id="a-user-alone")
])
def test_a_password_in_an_address_beside_a_token_is_refused_by_both_settings_and_neither_value(
    address: str
) -> None:
    # A client sends the address's and never the token, and the vendor's refusal then
    # reads as a token that is wrong.
    Scenario() \
        .given(address) \
        .when(attempting(lambda: refuse_two_credentials(
            address, ANOTHER_PART_OF_IT, address_in=SOME_SETTING, token_in="SOME_PLATFORM_TOKEN"
        ))) \
        .then(all_of(
            an_error_was_raised(ValueError),
            the_error_mentioned(SOME_SETTING),
            the_error_mentioned("SOME_PLATFORM_TOKEN"),
            _neither_part_of_the_password_was_said()
        ))


@pytest.mark.unit
@pytest.mark.parametrize(("address", "token"), [
    pytest.param("https://bobi:kuki@some-host", "", id="in-the-address-alone"),
    pytest.param("https://some-host", "some-token", id="the-token-alone"),
    pytest.param("https://some-host/@kuki", "some-token", id="an-at-sign-in-the-path"),
    pytest.param("https://some-host", "", id="neither")
])
def test_one_credential_or_none_is_taken(address: str, token: str) -> None:
    Scenario() \
        .given(address, token) \
        .when(attempting(lambda: refuse_two_credentials(
            address, token, address_in=SOME_SETTING, token_in="SOME_PLATFORM_TOKEN"
        ))) \
        .then(the_answer_was(None))


def _neither_part_of_the_password_was_said() -> Assertion[BaseException]:
    return all_of(the_logged_error_left_out(A_PART_OF_A_PASSWORD),
                  the_logged_error_left_out(ANOTHER_PART_OF_IT))
