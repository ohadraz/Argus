from __future__ import annotations

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict

from core.addresses import AddressStr


class DeclaredSettings(BaseSettings):
    """What one module reads from the environment, declared by that module.

    Every setting Argus has is declared once, on a class built on this base,
    in the package that owns it - the package every process reading it
    installs. A deployment configures one flat surface of variables, each named
    for its field (`RUN_LEASE_SECONDS` for `run_lease_seconds`), and which
    class declares a variable is a fact about the code rather than about the
    deployment. A value one package owns reaches another as a parameter of
    whatever uses it, never as a second field: two declarations of one variable
    are two places to default it, constrain it and describe it, and the day they
    disagree nothing says which one a process read.

    Only a process's root (`apps`) builds one, once, where the process starts,
    and hands it to the library that declared it - a library that built its own
    would read what the root cannot see, and a test wanting another value would
    have to change the environment to say so.

    Read from `.env` as well as the environment, ignoring every variable another
    class declares, and frozen: configuration is read at the top of a process,
    and a value that could be edited on the way down would be a second way to
    configure Argus.

    A refusal names the field and never what was handed over: a class is handed the
    whole of `.env`, so what it says would be other classes' credentials.
    """

    model_config = SettingsConfigDict(env_file=".env", extra="ignore", frozen=True,
                                      hide_input_in_errors=True)


class AdapterSettings(DeclaredSettings):
    """What one vendor's adapter needs, declared by that adapter.

    No setting of Argus's own names a vendor; each adapter declares its own
    settings on this base - the address it reaches, the credential it holds, the
    names in its vendor's catalogue - and a process's root reads them, once,
    beside every other module's. So swapping a vendor is its adapter and the
    place in `apps` that chooses it edited, and never a setting of Argus's own.

    A field is read from the variable named for it, as every declared setting's
    is - a deployment configures `SLACK_BOT_TOKEN` whichever class declares it -
    unless the adapter's settings say a prefix of their own, as Unleash's do
    (`UNLEASH_BASE_URL` for `base_url`).

    Where a vendor answers has no default, unless it is one address for everybody,
    as GitHub's is: it is required (`Field(default=...)`, pydantic's word for it),
    and a process nobody told refuses to start, rather than the first incident
    finding out.
    """


class TelemetrySettings(DeclaredSettings):
    """Where a process's traces, metrics and logs go.

    The directory every signal is written under, the general OTLP backend that
    may receive them as well, and the level below which nothing is logged.
    Handed to `telemetry` at the top of each process, which is the only reader:
    instrumented code speaks the OTel API and never learns where what it
    emitted ended up. A vendor's backend is that vendor's settings, read by the
    process's root beside these.
    """

    # Where every process writes its traces, metrics and logs, as OTLP JSON
    # lines - always, whether or not a backend below is configured. The files
    # are for a person debugging, and a directory that only filled when someone
    # remembered to stand up a collector would be empty the day it was needed.
    # Relative paths resolve against the process's working directory, which is
    # the repository root for everything nox starts; the repository ignores it.
    telemetry_directory: str = Field(default=".telemetry")

    # A general OTLP backend, which receives all three signals over HTTP beside
    # the files. Named as OTel names them everywhere else, so whoever configures
    # a collector already knows these. Empty sends nothing anywhere: the
    # default is a deployment that keeps its telemetry to itself.
    #
    # The headers are OTel's own format - comma-separated `key=value` pairs -
    # and are where a backend's credential goes.
    otel_exporter_otlp_endpoint: AddressStr = Field(default="")
    otel_exporter_otlp_headers: str = Field(default="")

    # The lowest level a process logs at, by the stdlib's own names. INFO is a
    # production's audit trail; DEBUG is for the incident somebody is chasing,
    # and is switched on by restarting the process with this lowered.
    log_level: str = Field(default="INFO")
