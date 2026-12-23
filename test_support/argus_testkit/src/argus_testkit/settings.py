"""Settings a case builds, reading what the case hands over and nothing else.

A settings class reads every field it is not handed from the environment the
suite runs in and from a `.env` in its working directory - a developer's own,
a CI runner's - so a case that builds one with the values it means still holds
whatever those say about the rest. It then passes on one machine and fails on
another, or passes for a reason the case never named. Handing `_env_file=None`
turns off the file and not the environment, and is refused by the type checker
besides.

Domain-free like the rest of this package: it knows pydantic-settings, and no
class of Argus's - each suite hands it the class it builds.
"""

from __future__ import annotations

from functools import cache
from typing import cast

from pydantic_settings import BaseSettings, PydanticBaseSettingsSource


def as_handed[S: BaseSettings](settings_class: type[S]) -> type[S]:
    """`settings_class`, reading what it is handed and never the environment or
    a `.env`: every field a case does not name is its declared default.

    Built and called as the class is - `as_handed(SlackSettings)(slack_bot_token=...)`,
    or `.model_validate(...)` - so the type checker reads the call against the
    class's own fields, and every validator the class declares still runs.

    One class per settings class, whoever asks: two instances built of one
    class with the same values are equal, as pydantic compares a model's class
    as well as its fields. Named as the class it is built on, so a value it
    makes reads in a failure as the class the case meant.
    """
    return cast(type[S], _reading_what_is_handed(settings_class))


@cache
def _reading_what_is_handed(settings_class: type[BaseSettings]) -> type[BaseSettings]:
    """A class built on `settings_class` whose one source is what it is handed."""
    return type(settings_class.__name__, (settings_class,), {
        "__qualname__": settings_class.__qualname__,
        "__doc__": settings_class.__doc__,
        "settings_customise_sources": classmethod(_what_is_handed)
    })


def _what_is_handed(cls: type[BaseSettings],
                    settings_cls: type[BaseSettings],
                    init_settings: PydanticBaseSettingsSource,
                    env_settings: PydanticBaseSettingsSource,
                    dotenv_settings: PydanticBaseSettingsSource,
                    file_secret_settings: PydanticBaseSettingsSource
                    ) -> tuple[PydanticBaseSettingsSource, ...]:
    """What is handed over, and never the process's environment, a `.env` or a
    secrets directory."""
    return (init_settings,)
