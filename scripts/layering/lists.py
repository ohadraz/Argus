"""What the layering guard's rules are told: who may do what, and what each allows,
with why. The one file here somebody edits to let a thing through; a rule that
refuses something names the list to say so in.
"""
from collections.abc import Mapping

from scripts.layering.workspace import APPS

# The vendors' SDKs a walk may not reach: the vector store long-term memory is
# searched in, and the chat platform people are told in. Neither has a fence, so
# a write through either from a walk whose run was taken back is a write nothing
# refuses. Named here rather than in the contract, which would see a third party
# only with `include_external_packages` - a setting that is global.
STORES_THE_FENCE_CANNOT_REACH = ("qdrant_client", "slack_sdk")

# The one way a walk reaches one of them, and why it may: recall reads, and a
# read made for a run since taken back changes nothing anybody else holds. The
# reading side of the store's adapter is what the worker's root builds, and
# nothing beyond it - the writing side reaches the same SDK, and is the
# contract's to forbid.
THE_WAY_RECALL_READS = ("vector_store_qdrant.searching", "qdrant_client")

# Each vendor's SDK, by the one package allowed to import it: the adapter named
# for that vendor. Anything else importing the SDK is reaching past the port -
# typing a store by the vendor's client again, which is how the port came to be
# missing in the first place. Held here rather than by a contract for the reason
# the walk's SDK rule is: import-linter sees a third party only with
# `include_external_packages`, which is global (see `scripts/guard_layering.py`).
SPOKEN_ONLY_BY_ITS_ADAPTER = {
    "qdrant_client": "vector_store_qdrant",
    "anthropic": "llm_anthropic",
    "fastembed": "embedding_fastembed",
    "redis": "cache_store.redis"
}

# The database's driver and its pool, the database package's module that hands
# the driver's connection back from a unit of work (`postgres.driver`, which the
# front door does not re-export), and the only packages that may import them:
# the database's own, the incident record behind its facades, and the repositories
# of long-term memory's rows, the index's and the exchange rates kept, the last
# with the role it is reached by. Everything else holds a `postgres.UnitOfWork`
# and says a failure as the store does (`postgres.StoreError`), so a caller is
# never typed by the driver it happens to sit on, and makes no statement on it.
# Several speakers rather than one adapter, so held apart from
# `SPOKEN_ONLY_BY_ITS_ADAPTER`.
THE_DRIVER = ("psycopg", "psycopg_pool", "postgres.driver")
SPOKEN_TO_THE_DRIVER_BY = ("postgres", "incident_record", "incident_memory.filing",
                           "repository_index.records", "postmortem_sources.exchange_rates",
                           "postmortem_sources.rates_cache")

# What reads Python source, and the one package that may import it: a second reader
# would say something else of the same file, and be found out by nobody. What Argus
# ships alone is held to this; a script here reads Argus's own source and imports
# them freely.
THE_PARSERS = ("ast", "tokenize")
THE_READER_OF_CODE = "code_reading"

# What the kernel may import beyond the standard library, and so all it may
# install: the library its models and settings are written in. `pydantic_core`
# is pydantic's own, which pydantic pins and a custom type's schema is written
# in. A driver, an SDK, a server, even an instrumentation API is the package
# that speaks it - and a kernel that imported one would install it into every
# module in the workspace.
THE_KERNEL_S_THIRD_PARTIES = frozenset({"pydantic", "pydantic_core", "pydantic_settings"})

# The same two as the kernel's configuration declares them, by distribution.
# Held apart from the imports because a dependency nothing imports is still
# installed: what the kernel declares is what every module gets.
THE_KERNEL_S_DEPENDENCIES = frozenset({"pydantic", "pydantic-settings"})

# The autonomy policy, and the one name in it that makes an admission.
AUTONOMY = "mitigation.autonomy"
ADMIT = "admit"

# Who may make one: the walk, whose gate and mitigation node ask the policy; the
# worker's root, which binds the policy into what the walk is handed; and the
# policy, where it is written. Each is a module and everything under it.
# Everybody else may name `Admitted` - the Mitigator's write accepts nothing
# else - and never `admit`, since `admit` takes the reach it judges by from its
# caller: a Mitigator that called it with the address its own action names
# would admit that action wherever it was aimed.
WHO_MAY_ADMIT = frozenset({"orchestrator", "apps.worker", AUTONOMY})

# What a call to a tool server is filed as in the replay log: the type of every
# row, its member for a tool call, and that member as the log stores it.
A_CALL_TYPE = "CallType"
A_TOOL_CALL = "MCP"
A_TOOL_CALL_AS_STORED = "mcp"

# The one module that files one: `Receipts`, which each tier's client calls once
# for each call it had answered. An agent that filed its own beside it would have
# one call counted twice.
WHO_FILES_A_TOOL_CALL = "core.replay"

# What files one there, and who may name it: the log, the transport and the two
# clients that are handed it, and the root of the one process that keeps a log.
WHAT_FILES_A_TOOL_CALL = "Receipts"
WHO_HANDS_IT_ON = frozenset({
    WHO_FILES_A_TOOL_CALL, "mcp_transport", "read_mcp_client", "write_mcp_client", "apps.worker"
})

# Each adapter's write side - the class that writes, and the settings holding the
# credential that does - by the module it is spelled from. Written beside the
# read side in the same module, which is why import-linter, seeing modules, cannot
# hold the line, and why a name is what is refused. The read tier is held to its
# reads by its root building the read side alone: a root that built a write side
# would hand the read server a rollback, whatever its port is typed as.
THE_WRITE_SIDES = {
    "deployment_platform.argocd": frozenset({"ArgoCd", "ArgoCdClient", "ArgoCdSettings"}),
    "flag_provider.unleash": frozenset({"Unleash", "UnleashSettings"}),
    "code_host.github": frozenset({"GitHub", "GitHubSettings"})
}
# The write ports no tier holds, each by its package and its name, and why an
# adapter's answer to one is on no list. Reported stale the day no adapter answers it.
WRITTEN_BY_NO_TIER: Mapping[str, str] = {
    "chat_platform.ChatPlatformWrites": "tells a person something, and changes nothing in "
                                        "the environment being fixed: the relay posts"
}
# Who may name one besides its own adapter: the write tier's root, which builds
# every one. An allow-list rather than the read tier's modules forbidden, so a
# root added later, or a library, is held with no list to keep.
WHO_MAY_WRITE = frozenset({"apps.write_mcp"})

# The processes that reach the database and wait for none, each with why. Reported
# stale the day it waits, or no longer reaches one.
WAIT_FOR_NO_DATABASE: Mapping[str, str] = {
    "schema": "a job that runs once and is started again by nothing: it fails with its "
              "failure, and whoever ran it is told"
}

# The functions that catch everything and do not raise it again, each by its
# module and its name there, and why. Reported stale the day it no longer does.
HANDED_ON: Mapping[str, str] = {
    "background_loop.running.side_by_side.until_it_stops": "hands it to the thread that waits, "
                                                           "which raises it",
    "background_loop.stopping.run_until_told_to_stop.until_it_ends":
        "hands it to the thread that waits, which raises it unless the process was told to "
        "stop first",
    "llm_anthropic.bounding.within_the_time.run": "hands it to the thread that waits, which "
                                                  "raises it"
}

# The parameters a port may give a default, each by its module and its name there,
# and what takes its place when a caller leaves it out. Reported stale the day it
# has none.
LEFT_TO_THE_PORT: Mapping[str, str] = {
    "agent_runtime.client.Conversation.__call__.within": "the provider's own bound",
    "agent_runtime.client.LLMClient.converse.within": "the provider's own bound"
}

# Every module besides a package's `__init__` that another package may name, and
# why. A door is that module alone, and `.*` any one module directly under it;
# a module of `modules/` that is not here is its package's own, with no line
# written to make it so. The list says what may be named and never by whom: who
# may go through one is another rule's - a contract's, `WHO_MAY_ADMIT`'s,
# `SPOKEN_TO_THE_DRIVER_BY`'s. A door still runs its package's `__init__`, so
# it keeps something from being loaded only where that front does not import it, as
# `postmortem_rendering`'s does not import its PDF.
#
# The adapters are doors because a package that offered its own at its front
# door would name the vendor there, outside the adapter.
THE_DOORS: Mapping[str, str] = {
    # The kernel's.
    "core.embedding": "the embedder's port, which names no third party",
    "core.models": "the four types every context names",
    "core.replay": "what a run's requests to the model and to the tiers are recorded through",
    "core.still_wanted": "whether anybody still wants an incident worked on, asked by the "
                         "agents' loops and by the Mitigator, which installs no agent runtime",
    "core.stored": "how a stored row is brought up to the shape it is read in",
    "core.telemetry": "the names telemetry is spelled in",
    "core.vector_store": "the vector store's ports, which name no third party",
    "agent_runtime.json_schema": "JSON Schema's own words, which every agent that writes a "
                                 "tool's arguments by hand writes them in",
    # The vendors' adapters, their settings and the words of their wires.
    "alert_source.grafana": "Grafana's adapter",
    "alerting_platform.grafana": "Grafana's adapter",
    "cache_store.redis": "Redis's adapter",
    "chat_platform.slack": "Slack's adapter",
    "chat_platform.slack_deliveries": "the words of Slack's deliveries, which the suites "
                                      "that write one name rather than restate",
    "chat_platform.slack_posting": "the words of Slack's posts, which the suites that read "
                                   "one name rather than restate",
    "code_host.github": "GitHub's adapter",
    "deployment_platform.argocd": "Argo CD's adapter",
    "exchange_rate_source.frankfurter": "Frankfurter's adapter",
    "flag_provider.unleash": "Unleash's adapter",
    "log_source.target_service": "the Target Service's adapter",
    "metrics_source.prometheus_adapter": "Prometheus's adapter",
    "metrics_source.prometheus_settings": "the settings of Prometheus's adapter",
    "oncall_source.pagerduty_adapter": "PagerDuty's adapter",
    "oncall_source.pagerduty_settings": "the settings of PagerDuty's adapter",
    "oncall_source.pagerduty_webhooks": "the words of PagerDuty's deliveries, which the "
                                        "suites that write one name rather than restate",
    "pay_band_source.bamboohr_adapter": "BambooHR's adapter",
    "pay_band_source.bamboohr_settings": "the settings of BambooHR's adapter",
    "push_source.github": "GitHub's adapter",
    "revenue_source.stripe_adapter": "Stripe's adapter",
    "revenue_source.stripe_settings": "the settings of Stripe's adapter",
    "service_register.target_service": "the Target Service's adapter",
    "telemetry.langfuse": "Langfuse's part of the telemetry a root starts",
    # A choice a root makes, which a suite builds the same application with.
    "apps.adapters.alerts": "whom each process believes an alert from",
    # The modules a rule tells apart from their package, which it could not once
    # the package offered what they hold.
    "incident_memory.delivering": "the deliverer's, which the walk's contract forbids the walk",
    "incident_memory.keeping": "writes the store, which the walk's contract forbids the walk",
    "mitigation.autonomy": "the autonomy policy, which a contract leaves to the walk, the "
                           "worker's root and the Mitigator",
    "postmortem_rendering.pdf": "the PDF, an extra of the package that whoever reads the "
                                "words alone does not install",
    "postgres.driver": "hands back the database's driver, which `SPOKEN_TO_THE_DRIVER_BY` "
                       "leaves to the packages that make statements",
    "repository_index.records": "the index's rows, the one part of the package a contract "
                                "leaves to the web application, and which speaks to the "
                                "driver",
    "vector_store_qdrant.indexing": "the store's writing side, which a contract leaves to "
                                    "the deliverer's and the index's roots",
    # What a process is started by, and what a suite arranges.
    "apps.*": "each process's root, started by its module path",
    "incident_record.repository.*": "the rows a suite arranges that no role writes; a "
                                    "contract keeps everything that ships outside the "
                                    "package from them"
}
# How a door names any one module directly under a package.
ANY_ONE = ".*"

# Every vendor Argus speaks to, by each spelling code gives it, as the words it
# is made of. Code and strings alike are read as words - split at an underscore,
# a hyphen, a space or a change of case, so `ArgoCd`, `argo_cd`, `"argo-cd"` and
# `"Argo CD"` are each `argo cd` - and a spelling is found only as whole words in
# a row: `unleashed` and `striped` name nobody. PromQL is Prometheus's language
# and Claude is Anthropic's models, each named for its vendor. A vendor is
# spoken by its adapter, and an adapter is a module named for it - so a name or
# a string carrying one anywhere else is the vendor leaking past its port. An
# embedder's library is one too, though it is no service: a question's vector
# held against passages another embedder read finds the wrong ones, and nothing
# fails.
VENDORS = {
    "anthropic": ("anthropic", "claude"),
    "argocd": ("argocd", "argo cd"),
    "bamboohr": ("bamboohr", "bamboo hr"),
    "fastembed": ("fastembed", "fast embed"),
    "frankfurter": ("frankfurter",),
    "github": ("github", "git hub"),
    "grafana": ("grafana",),
    "langfuse": ("langfuse",),
    "pagerduty": ("pagerduty", "pager duty"),
    "prometheus": ("prometheus", "promql", "prom ql"),
    "qdrant": ("qdrant",),
    "redis": ("redis",),
    "slack": ("slack",),
    "stripe": ("stripe",),
    "unleash": ("unleash",)
}

# An env file a compose file loads that is no file of this checkout's, and why.
NOT_CHECKED_IN = {
    ".env": "each developer's own, copied from `.env.example`, which is read in its place"
}

# A variable the configuration names that no settings class declares, and what
# reads it instead. Each is reported stale the day nothing names it any more or a
# settings class declares it.
READ_BY_ANOTHER = {
    "ARGOCD_ACCOUNTS": "the Target Service's Argo CD stand-in, which says which account "
                       "each token is; the Target Environment's compose file hands it on",
    "ARGUS_E2E_WORKER_PID": "the e2e suite, which pauses the worker by it "
                            "(`tests/e2e/framework/worker.py`)",
    "FAKETIME_DONT_FAKE_MONOTONIC": "libfaketime, which puts the stack's postgres on the "
                                    "stack's clock",
    "FAKETIME_NO_CACHE": "libfaketime, which puts the stack's postgres on the stack's clock",
    "FAKETIME_TIMESTAMP_FILE": "libfaketime, which puts the stack's postgres on the stack's "
                               "clock",
    "FASTEMBED_CACHE_PATH": "fastembed, which loads its models from there and downloads "
                            "what it does not find",
    "FORWARDED_ALLOW_IPS": "uvicorn, which believes only the callers it names about the "
                           "scheme a page was asked for under",
    "LD_PRELOAD": "the dynamic loader, which loads libfaketime into the stack's postgres",
    "POSTGRES_DB": "the postgres image's entrypoint, which creates the database",
    "POSTGRES_PASSWORD": "the postgres image's entrypoint, which creates its first login",
    "POSTGRES_USER": "the postgres image's entrypoint, which creates its first login",
    "PROMETHEUS_REPORTING_LAG_MINUTES": "the Target Service's Prometheus stand-in, which "
                                        "reports each minute that late - held equal to "
                                        "METRICS_REPORTING_LAG_MINUTES by `noxfile.py`",
    "PYTHONPATH": "the interpreter in the Target Service's container, under replay",
    "SIM_CLOCK_SPEED": "the clock the stack runs on, read by name as each process starts "
                       "(`core.clock`), and the Target Environment's clock and stand-ins",
    "TARGET_SERVICE_DOUBLE": "the e2e suite's driver (`tests/e2e/framework/argus.py`), "
                             "which stages its anchor through the shop's stand-in"
}

# Where the environment is read outside a root, and why each may. Each covers its
# whole module, so one that no longer reads anything is reported as stale.
READ_WHERE_DEFINED = {
    "core.timestamps": "the clock the stack runs on, named once, on first use - which "
                       "each process's root makes first thing in `main`",
    "postgres.__init__": "the database's export list, which names `connect_from_env`",
    "postgres.db": "defines `connect_from_env`, the suites' and the scripts' connection - "
                   "named by no shipped module but this one and the database's export list",
    "postgres.migrations.env": "Alembic's own entry script, which nothing hands a parameter: "
                               "`alembic revision` runs it with "
                               "no root at all, and under the schema job it reads the database's "
                               "settings from the environment `apps.schema` read them from"
}

# Each process's root, and everything beneath it: where adapters are built and
# handed out as their ports, which is the one job that has to name every vendor
# it builds. The same package the composition-root contract lets import every
# adapter.
WIRING = frozenset({APPS})

# What still names a vendor outside its adapter: which vendors, and what takes
# them away. An allowance is a debt with a name on it, and covers the vendors it
# lists and no other - a module allowed GitHub that starts naming Slack is
# refused - and each vendor the module stops naming is reported as stale and
# must go from the list. Empty: every debt is paid.
NOT_YET: dict[str, tuple[frozenset[str], str]] = {}

# Another vendor's name an adapter has to say because its own vendor's wire
# says it, by adapter: a route of Grafana's is named for the Prometheus-
# compatible API it serves. The adapter may say that vendor's name and no other;
# reported stale the day it no longer does.
SAID_ON_ITS_VENDOR_S_WIRE = {
    "alerting_platform.grafana": frozenset({"prometheus"})
}

# Every vendor a module may name beside its own, by module: the debts and the
# words an adapter's wire says, held to the same rule.
ALLOWED_BESIDE_ITS_OWN: dict[str, frozenset[str]] = {
    module: (NOT_YET[module][0] if module in NOT_YET else frozenset())
    | SAID_ON_ITS_VENDOR_S_WIRE.get(module, frozenset())
    for module in NOT_YET.keys() | SAID_ON_ITS_VENDOR_S_WIRE.keys()
}

# The vendors a root may name itself, by the module that names them, and what it
# builds each for: a side of a port that no other root builds, so the root is the
# one place it is chosen already. Each is reported stale the day the module names
# it no more. The code host is not the read tier's: the index's root reads it too.
BUILT_BY_ONE_ROOT: dict[str, tuple[frozenset[str], str]] = {
    "apps.read_mcp": (frozenset({"argocd", "grafana", "prometheus"}),
                      "the reading side of the deployment platform, and the alert rules and "
                      "the metrics, which the read tier alone serves"),
    "apps.webhooks": (frozenset({"github"}),
                      "the sender of pushes, whose deliveries the webhook process alone hears"),
    "apps.worker.assembling": (frozenset({"bamboohr", "frankfurter", "stripe"}),
                               "the pay bands, the rates and the revenue an incident's cost "
                               "is worked out from, which the walk alone reads"),
    "apps.write_mcp": (frozenset({"argocd", "github", "redis", "unleash"}),
                       "the writing sides of the deployment platform, the code host and the "
                       "flags, which `WHO_MAY_WRITE` leaves to the write tier, and the cache "
                       "whose entries it discards")
}
VENDORS_OF_ONE_ROOT: dict[str, frozenset[str]] = {
    module: vendors for module, (vendors, _) in BUILT_BY_ONE_ROOT.items()
}

# The ports several vendors may answer at once, and why that is no swap left half
# made. Reported stale the day no root chooses an adapter of one.
ANSWERED_BY_SEVERAL: Mapping[str, str] = {}

# The adapters named for no vendor, and why there is none to name. Each covers a
# module and everything beneath it, and is reported stale the day no adapter there
# is named for none.
OF_NO_VENDOR: Mapping[str, str] = {
    "log_source.target_service": "reads the logs of the service Argus watches, which is no "
                                 "vendor",
    "service_register.target_service": "reads the register of the service Argus watches, "
                                       "which is no vendor"
}

# The packages that hold an adapter, are not named for its vendor and keep no port,
# and what the adapter answers instead. Reported stale the day one keeps a port, or
# holds no adapter.
WITHOUT_A_PORT: Mapping[str, str] = {
    "telemetry": "answers OpenTelemetry's own API, which instrumented code speaks: a backend "
                 "is where the exporters send, and brings no client of its own"
}

# The distributions imported under another name than their own, each with that name.
# Everywhere else a distribution's name is taken for what it is imported as.
# Reported stale the day no package depends on it.
IMPORTED_AS: Mapping[str, str] = {"fpdf2": "fpdf"}

# The modules that import what an extra of their package installs and are not in
# that extra, each with what it imports, and why it may. Reported stale the day it
# imports it no more, or no extra keeps it back.
IMPORTED_WHEN_CALLED: Mapping[tuple[str, str], str] = {
    ("postgres.schema", "alembic"): "inside the one function that runs the migrations, which "
                                    "the schema job alone calls; every service reaches the "
                                    "rest of the module as it starts, and installs none"
}

# Port types shaped like their vendor's wire that may be, by the module that
# declares each and the type: the names of it the reason covers, and why. A name
# that matches and is not covered is reported, and a covered name that no longer
# matches is reported stale.
SHAPED_LIKE_ITS_VENDOR: dict[str, dict[str, tuple[frozenset[str], str]]] = {
    "agent_runtime.tool_definition": {
        "ToolDefinition": (frozenset({"name", "description"}),
                           "a tool as every model API and MCP describe one: a name and a "
                           "description")
    },
    "agent_runtime.turn": {
        "ToolCall": (frozenset({"id", "name"}),
                     "a call as every tool-calling API names one; its third field is "
                     "Argus's `arguments`, not the vendor's `input`")
    },
    "chat_platform.port": {
        "Written": (frozenset({"message", "text"}),
                    "every chat platform's two words for what a person wrote: the message, "
                    "and its text")
    },
    "code_host.port": {
        "Relation": (frozenset({"ahead", "behind", "diverged", "identical"}),
                     "how git says two commits stand: one ahead of, behind, diverged from or "
                     "identical to the other"),
        "ChangedFile": (frozenset({"path", "status", "patch"}),
                        "a unified diff's own words for a file in it: its path, its status "
                        "and its patch"),
        "SourceDifference": (frozenset({"base", "head", "files"}),
                             "git's words for a comparison: a base, a head and the files "
                             "between")
    },
    "agent_runtime.model_policy": {
        "Reasoning": (frozenset({"low", "medium", "high"}),
                      "a five-step scale of Argus's own, mapped member by member onto the "
                      "model's effort; its lowest three are the plain words the vendor's "
                      "effort uses too")
    },
    "evidence_contract.deployment_changes": {
        "FileStatus": (frozenset({"ADDED", "REMOVED", "MODIFIED", "RENAMED", "COPIED",
                                  "CHANGED", "UNCHANGED"}),
                       "what can become of a file between two revisions: git's own five kinds "
                       "of change, and CHANGED and UNCHANGED, which only GitHub says and "
                       "another host's adapter never answers; each adapter's own table turns "
                       "its host's words into these")
    },
    "evidence_contract.placement": {
        "PodPlacement": (frozenset({"pod", "node", "started_at"}),
                         "Kubernetes's nouns for where a workload runs - the pod, its node "
                         "and when it was created - which Argo CD only relays")
    },
    "mitigation_contract.undo_descriptor": {
        "DeploymentRef": (frozenset({"id", "revision"}),
                          "the platform's own id for a deployment, opaque past its adapter, "
                          "and the revision it applied - what any deployment platform names "
                          "one by")
    },
    "evidence_contract.unit": {
        "Unit": (frozenset({"bytes", "percent", "seconds"}),
                 "units of measure, which every metrics platform spells as everybody does")
    },
    "deployment_platform.port": {
        "Applied": (frozenset({"revision", "source"}),
                    "what tells one deployment from another - the revision and the source it "
                    "was synced from, each an opaque spelling of the adapter's, compared and "
                    "never read past it"),
        "DeploymentRecord": (frozenset({"repo_url", "path", "revision", "deployed_at",
                                        "initiated_by"}),
                             "git's own address for a set of manifests - the repository, the "
                             "path in it and the revision - and what any deployment is "
                             "asked: when it landed and who started it")
    },
    "push_source.port": {
        "Pushed": (frozenset({"repository", "ref", "after"}),
                   "what git's own update hook is handed for a push: the repository, the "
                   "ref and the commit it now points to")
    },
    "revenue_source.port": {
        "Charge": (frozenset({"amount", "currency", "succeeded"}),
                   "money as any payment processor reports it: an amount in a currency, and "
                   "whether the payment went through - a boolean of Argus's where the "
                   "vendor's is a status")
    }
}

# Strings an adapter hands to code that are Argus's own words, not its vendor's
# wire, by adapter - a module, or a package of the adapter's to cover each of its
# modules: the words, and why. Each is reported stale the day no module there
# says it any more.
ARGUS_S_OWN_ON_THE_WIRE: dict[str, tuple[frozenset[str], str]] = {
    "alert_source.grafana": (
        frozenset({"service", "severity"}),
        "the labels a rule in the estate writes for the adapter to read; "
        "Grafana's own words there are the fingerprint, when it started, the generator's URL "
        "and whether it resolved"
    ),
    "alerting_platform.grafana": (
        frozenset({"above", "below"}),
        "`WorseWhen`'s values, which the adapter's own table translates Grafana's "
        "comparisons into"
    ),
    "deployment_platform.argocd": (
        frozenset({"written_at", "was_replicas", "replicas_asked_for"}),
        "the undo descriptors' own fields, named to the copy of a descriptor the adapter "
        "dates or completes - never sent to Argo CD"
    ),
    "deployment_platform.argocd.accelerators": (
        frozenset({"accelerator", "accelerator pin"}),
        "what the pin to a card is called in the log, and the field its card is logged "
        "under, handed to `marked_change` to log; the card's label is the server's to name"
    ),
    "deployment_platform.argocd.logged": (
        frozenset({"service", "application"}),
        "the fields a log line names a change's service by: Argus's name for it, and beside "
        "it Argo CD's where that is another - logged, and never sent to Argo CD"
    ),
    "deployment_platform.argocd.marked_change": (
        frozenset({"reconciliation_put_back", "reconciliation_still_suspended"}),
        "the fields it logs under, on the logger the kind of change hands it; it asks "
        "Argo CD nothing itself, only the adapter's own server"
    ),
    "deployment_platform.argocd.pinning": (
        frozenset({"autoscaler floor"}),
        "what the raised floor is called in the log, handed to `marked_change` to log"
    ),
    "deployment_platform.argocd.scaling": (
        frozenset({"replica count"}),
        "what the scale-out's count is called in the log, handed to `marked_change` to log"
    ),
    "deployment_platform.argocd.server": (
        frozenset({"application"}),
        "`MarkedObject`'s value for the thing a mark sits on, which the adapter's own "
        "server is asked by; Argo CD's wire says it only as its routes' `applications`"
    ),
    "metrics_source.prometheus_adapter": (
        frozenset({"cache_hit_ratio", "cpu_limit_cores", "cpu_used_cores", "error_rate",
                   "memory_limit_bytes", "memory_used_bytes", "p50_ms", "p95_ms",
                   "p99_ms", "process_start_time_seconds", "request_volume"}),
        "the adapter keys its table of queries by `MetricBucket`'s fields, each mapped to the "
        "query that fills it, and none of those keys is sent to Prometheus: the queries are"
    )
}
