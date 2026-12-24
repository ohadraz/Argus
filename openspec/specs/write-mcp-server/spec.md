# write-mcp-server Specification

## Purpose
The write tier: the single process that may change the state of the Target
Environment, and the typed client through which agents reach it. Its existence
apart from `argus-read-mcp` is what makes "read-only" a property of a running
process rather than a convention its callers are trusted to observe.
## Requirements
### Requirement: A write-tier MCP server runs as its own process
The system SHALL run `argus-write-mcp` as a process separate from
`argus-read-mcp`, exposing the tools that change state. The read server SHALL
contain no code path that mutates anything and SHALL hold no credential that
could authorize one, so that the autonomy tier is a property of which process is
running rather than a convention its callers observe.

#### Scenario: The write server is reachable alongside the read server
- **GIVEN** the stack is up
- **WHEN** each MCP server is asked to list its tools
- **THEN** both answer, and the tool that changes flag state is offered by the
  write server and not by the read server

#### Scenario: The read server holds no credential that can change state
- **GIVEN** the configuration each server is started with
- **WHEN** the read server's configuration is inspected
- **THEN** it carries no credential able to change flag state, only one able to
  evaluate

### Requirement: The write server can set a feature flag's state
The write server SHALL set a named feature flag on or off in the flag provider's
configured environment in two calls. The first, a plan, SHALL be a read that
changes nothing: it SHALL answer with the state the provider holds the flag in,
dated by the provider's own clock, and SHALL be refused as an exhausted action
where the flag is already in the state asked for. The second SHALL take that
plan and the state asked for, and SHALL return once the provider reports the
flag as evaluating to the requested state. Where Argus's own change since the
plan already left the flag in the state asked for - the same change asked again
after its answer was lost - it SHALL answer that change as made, writing nothing
and waiting for nothing. It SHALL be refused as changed since, writing nothing,
where somebody other than Argus changed the flag after the plan, and refused,
writing nothing, where a change since the plan is one nobody can attribute. It
SHALL report a flag it could not change as a failure rather than as success.
One pair serves both directions, because undoing a flag change and undoing that
undo are the same operation with the state reversed.

#### Scenario: An enabled flag is turned off
- **GIVEN** a flag that is enabled in the provider
- **WHEN** the flag is planned and set off
- **THEN** the flag is off afterwards, as the provider reports it

#### Scenario: A disabled flag is turned on
- **GIVEN** a flag that is disabled in the provider
- **WHEN** the flag is planned and set on
- **THEN** the flag is on afterwards, as the provider reports it

#### Scenario: A flag already as asked is not planned
- **GIVEN** a flag that is already off in the provider
- **WHEN** the plan is asked to set it off
- **THEN** it is refused as an exhausted action, and nothing is written

#### Scenario: A flag changed by somebody since the plan is not written over
- **GIVEN** a planned flag that somebody other than Argus changed after the plan
- **WHEN** the flag is set
- **THEN** it is refused as changed since, and nothing is written

#### Scenario: Argus's own change already standing is not written twice
- **GIVEN** a planned flag that Argus's own change since the plan already left
  in the state asked for
- **WHEN** the flag is set
- **THEN** the change is answered as made, and nothing is written

#### Scenario: The tool returns only once the change is visible
- **GIVEN** a flag whose state is about to be changed
- **WHEN** the set returns successfully
- **THEN** an evaluation of that flag made immediately afterwards reports the
  requested state

#### Scenario: An unreachable provider is a failure
- **GIVEN** the flag provider cannot be reached
- **WHEN** the flag is planned or set
- **THEN** it reports a failure, and does not report the flag as changed

### Requirement: The write server reports recent flag changes
The write server SHALL expose a tool reporting the flag changes the provider
recorded in the configured environment since a given moment - for each, the flag,
the state it was changed to, when, and who by - so that an agent can identify
which flag an incident is about and in which direction it moved.

This read SHALL live on the write server rather than the read server: the
provider issues no credential that can read its change history without also being
able to change a flag, and issuing the read server such a credential would defeat
the tier split.

#### Scenario: A flag that was switched on is reported as such
- **GIVEN** a flag was enabled in the environment after the given moment
- **WHEN** the flag-change tool is called
- **THEN** it reports that flag, changed to enabled

#### Scenario: A flag that was switched off is reported as such
- **GIVEN** a flag was disabled in the environment after the given moment
- **WHEN** the flag-change tool is called
- **THEN** it reports that flag, changed to disabled

#### Scenario: Changes before the window are not reported
- **GIVEN** a flag was changed before the given moment and none since
- **WHEN** the flag-change tool is called
- **THEN** that change is absent from the result

#### Scenario: An unreachable provider is a failure, not an empty history
- **GIVEN** the flag provider cannot be reached
- **WHEN** the flag-change tool is called
- **THEN** it reports a failure rather than reporting that nothing changed

### Requirement: The write server can restart a service
The write-tier server SHALL expose a tool that restarts a named service, shaped
like the deployment platform's own restart action - a resource action that
stamps a restart annotation on the workload's pod template, which is how Argo CD
and `kubectl rollout restart` both express it - rather than as an endpoint
invented here. The read-tier server SHALL hold no such tool and no credential
that could authorize one.

#### Scenario: A restart is available on the write tier alone
- **WHEN** the two servers' tool lists are read
- **THEN** the restart tool appears on the write server and not on the read
  server

#### Scenario: A restart names the service it acted on
- **WHEN** the restart tool is called for a service
- **THEN** it reports the service restarted and the instant the new process
  began, so the caller can confirm the restart landed rather than assume it

### Requirement: Each write tool is asked through a typed call of a client package
The system SHALL expose every write tool through a typed method of `WriteTier`,
the class `write_mcp` in the `write_mcp_client` package builds over one
session to the write server, rather than requiring callers to name tools as
strings and pass untyped payloads. The package SHALL be installed into the
process whose root binds its methods to the agents' ports, and into no agent. A
question asked of every kind of change that leaves something to put back SHALL
be one method, handed the kind's row of `THE_CHANGE_KINDS`, which SHALL be the
one place the client and the incident's receipts read the kind's tools from, so
that a mistyped argument, and a plan or a record of another kind, is a static
type error. The server SHALL register the tools of a change to the deployment
platform from the same row, and SHALL refuse to start where a change the table
names is not served, or is marked otherwise than its row says.

#### Scenario: A write tool is called through the typed client
- **GIVEN** the write server is running
- **WHEN** an agent calls `plan` and then `make`, each with the flag's row, on
  the `WriteTier` built by `write_mcp`
- **THEN** the call succeeds and the flag is set to the state asked for

#### Scenario: A write is answered with another kind's record
- **GIVEN** a change asked for through one kind's row
- **WHEN** the tier answers with a record that puts another kind of change back
- **THEN** the client refuses the answer, naming the tool and the record it
  answered with, rather than handing on a record of a change nobody made

#### Scenario: A change the table names is not served
- **GIVEN** a row of `THE_CHANGE_KINDS` whose write no tool of the server's makes
- **WHEN** the write server is built
- **THEN** it raises, naming the tool, rather than starting without it

### Requirement: Every state-changing mitigation carries an undo descriptor
The write tier SHALL return, with every mitigation that changed persistent
state, a descriptor sufficient to put that state back - what was changed, and
what it held before - save the cache discard, whose entries were copies that
putting back would recreate the incident with. A mitigation that changed no
persistent state, and the cache discard, SHALL return no descriptor, and their
results SHALL have no field for one.

The descriptor is how a mitigation is unwound when its hypothesis is refuted or
its incident withdrawn. It is not what decides whether an action may be taken:
that is membership of the declared set of generic mitigations, and an action
with nothing to put back is admitted on the same terms as one with an undo.

#### Scenario: A flag change comes back with what it was
- **WHEN** a flag's state is set through the write tier
- **THEN** the result carries a descriptor naming the flag and the state it
  held before the call

#### Scenario: A restart comes back with nothing to put back
- **WHEN** a service is restarted through the write tier
- **THEN** the result carries no undo descriptor and has no field for one: it
  names the service and the start time of the process now serving it

#### Scenario: A cache discard comes back with nothing to put back
- **WHEN** cache entries are discarded through the write tier
- **THEN** the result carries the count removed, and no undo descriptor

### Requirement: A patch is written to a branch and never to the base
The system SHALL write every file of a patch, each as its whole new content, as
one tree over the tree of a base commit the caller supplies, and one commit of
that tree whose parent is the base commit; and only then SHALL create a new
branch pointing at that commit. Where the branch already exists at a commit
holding the tree this call wrote - the same fix asked again after its answer was
lost - that branch SHALL be returned as written; where it holds any other tree,
the write SHALL be refused and the branch left as it is. The only ref it writes
SHALL be that new branch, so it SHALL NOT write to the base branch. The
credential it writes under SHALL reach the Target Service's repository and no
other (§15.1).

#### Scenario: A fix gets a branch cut from the commit it was written over
- **GIVEN** a base commit the caller read from the base branch's head
- **WHEN** a patch is written
- **THEN** its one commit has that base commit as its parent, so the fix
  applies to the code it was written against

#### Scenario: The branch is the last thing written
- **WHEN** any step before the branch is created is refused
- **THEN** no branch exists, rather than a branch holding part of the fix

#### Scenario: A branch already holding other work is not written over
- **GIVEN** a branch of the name asked for, at a commit whose tree is not the
  one this call wrote
- **WHEN** a patch is written
- **THEN** it is refused, and the branch is left as it is

#### Scenario: An existing file is replaced and a new file is created
- **GIVEN** a patch changing one file and adding another
- **WHEN** it is written
- **THEN** both are entries of the one tree written over the base's, and every
  file the patch does not name stays as it was

### Requirement: A draft pull request is the furthest this tier goes
The system SHALL open pull requests as drafts and SHALL NOT expose any function
that merges one. Merging is a deploy and sits on the irreversible side of §13,
so the enforcement SHALL be that the function does not exist.

#### Scenario: The proposal carries the agent's own words
- **WHEN** a pull request is opened
- **THEN** its title and body are the ones the agent supplied, unaltered, and
  the body says which incident it answers

#### Scenario: A repository that refused is not reported as opened
- **WHEN** the repository refuses, is unreachable, or answers with no pull
  request in it
- **THEN** the call fails, so nothing downstream records a proposal that does
  not exist

### Requirement: Every file a patch names is written
The system SHALL write every path a patch names, tests included, and SHALL NOT
withhold any path from it. What bounds a change is the branch it lands on and
the human merge that would put it into service (§13) - not this tier's opinion
of which files an agent may touch.

#### Scenario: A patch that brings a test is written whole
- **GIVEN** a patch naming a source file and the test that exposes the bug
- **WHEN** it is written
- **THEN** both land on the branch, because the test is the half that shows the
  fix works

#### Scenario: Nothing in the repository is unwritable
- **WHEN** the tier's configuration and code are examined
- **THEN** there is no path it refuses and no setting that names one

### Requirement: A platform that could not be reached is reported apart from an action that failed
The write tier SHALL report a failure to reach the deployment platform as an
unreachable platform, naming it, rather than as a failure of the action asked
for. The five tools that act through that platform - the deployment rollback,
the service restart, the scale-out, the autoscaler pin and the accelerator pin -
SHALL each report it this way. A platform that cannot be connected to, or that
answers that it cannot handle the request (503), SHALL be reported this way; so
SHALL one that does not answer within the request timeout or answers with any
other fault of its own (a 5xx), where the request was a read. A change request
that went out and whose answer was lost - a timeout once it was sent, a dropped
connection, or any 5xx but a 503 - SHALL be reported as unaccounted for and not
as an unreachable platform, since the change may have landed; and so SHALL one
the platform answers, whatever the status, by saying another operation is
already in progress, since that says nothing of whether the one already running
will land. A restart the platform took SHALL NOT be reported as an unreachable
platform when confirming it fails.

The tier is the only place that holds both facts at once - which action was
asked for, and whether anything was there to receive it. Above it there is an
exception and a message, and a caller made to tell "the rollback was rejected"
from "nothing was there to reject it" by reading the words of a refusal would be
parsing prose for something the tier knew and threw away.

#### Scenario: A platform that does not answer
- **GIVEN** a deployment platform that cannot be connected to
- **WHEN** any of the rollback, the restart, the scale-out, the autoscaler pin
  or the accelerator pin is called
- **THEN** each reports an unreachable platform, naming the platform

#### Scenario: A platform that reports its own API unavailable
- **GIVEN** a deployment platform answering 503, that it cannot handle the
  request
- **WHEN** one of the five tools is called
- **THEN** it reports an unreachable platform and not a failed action

#### Scenario: A change whose answer was lost is unaccounted for
- **GIVEN** a deployment platform that answers a change request with a 500,
  502 or 504, or does not answer it within the request timeout once it was sent
- **WHEN** one of the five tools asks for that change
- **THEN** it reports the change as unaccounted for, and does not report the
  platform as unreachable

#### Scenario: An action the platform answered and rejected is not unreachability
- **GIVEN** a deployment platform that answers, and rejects the action asked for
- **WHEN** the tool is called
- **THEN** it reports a failed action, and does not report the platform as
  unreachable

### Requirement: It travels as the kind of a refusal, as every refusal does
The tier SHALL carry the distinction to its callers as every refusal travels: a
refusal of the unreachable-platform kind, carried whole in the structured
content of the failed call's result beside the words a person reads, recognised
where a tool's reported error becomes an exception, and raised there as a typed
exception of its own. That exception SHALL be a kind of the tier's general tool
failure, so that a caller which does not know about it catches it as it always
did. The recognition SHALL happen in that one place and SHALL NOT be repeated in
the tier's typed client or in a calling agent.

A refusal's kind, and what the refused call left behind, travel as a value
rather than in the words, so that nothing a caller acts on is read out of a
sentence somebody will rewrite, and nothing it acts on is in the sentence a
person reads. Drawn where the error becomes an exception because any
distinction drawn later is a second reading of the same field, and two readings
drift.

#### Scenario: A caller gets a typed exception rather than a message to parse
- **GIVEN** a tool call that failed because its platform could not be reached
- **WHEN** the call is made through the typed client
- **THEN** the caller can tell an unreachable platform from a failed action
  without reading the text of the failure

#### Scenario: A caller that does not know about it is unaffected
- **GIVEN** a caller that handles the tier's general tool failure and nothing
  more
- **WHEN** a tool reports an unreachable platform
- **THEN** that caller catches it as it catches any other tool failure

#### Scenario: The distinction is drawn in one place
- **WHEN** the code that turns a reported tool error into an exception is read
- **THEN** the unreachable platform is recognised there, and nowhere downstream
  of it

### Requirement: An unreachable platform is not an unreachable write server
The system SHALL keep the platform an action acts through distinct from the
write server itself. A write server that cannot be reached at all SHALL NOT be
reported as an unreachable platform, and a reachable write server whose platform
is down SHALL NOT be reported as the server being unreachable.

The two look alike and mean opposite things. If the write server is gone, every
action is unavailable whatever platform it acts through and there is nothing
left to narrow to; if a platform is down, the actions on the other platform are
still there to be tried. A walk that narrows itself by platform has to know
which of the two it is looking at.

#### Scenario: The write server itself is unreachable
- **GIVEN** a write server that no session can be had with
- **WHEN** an action is attempted
- **THEN** what is reported is the server being unreachable, and no platform is
  named as unreachable

#### Scenario: The server answers and the platform does not
- **GIVEN** a write server that answers and a deployment platform that does not
- **WHEN** an action through that platform is attempted
- **THEN** what is reported is the platform being unreachable, and not the
  server

### Requirement: Recognising the platform's answer is the adapter's; raising is the action's own
The deployment platform's adapter SHALL say what each failed request means, as
one of two kinds - the platform unreachable (no answer, or a fault of its own, a
5xx) or the platform refusing (a 4xx, or an answer it cannot read) - each
marked with whether the request is known not to have been applied, by the rule
the deployment platform's and the flag provider's write paths share - save that
an answer saying another operation is already in progress is never known not to
have been applied, whatever its status. One shared function of the
write tier SHALL turn such a failure into the refusal it leaves known, and SHALL
return it rather than raise it. Each tool SHALL raise its own exception carrying
that refusal, and no shared helper SHALL raise on a tool's behalf.

Which status and which shape of body mean "this platform is not answering for
itself" is a fact about the platform, and a second copy of it is a second copy
that comes to disagree with the first. What the caller should then be told is
not a fact about the platform at all: it is the action's own business, and each
module's name for its failure is what that module's callers catch.

#### Scenario: The five tools read the same answer the same way
- **GIVEN** a response in which the platform reports a fault of its own
- **WHEN** each of the five tools receives it
- **THEN** all five are given the same kind of failure by the adapter, and
  turn it into a refusal through the one shared function

#### Scenario: The shared refusal raises nothing
- **WHEN** the function that turns a platform failure into a refusal is read
- **THEN** it returns the refusal and raises no exception of its own

### Requirement: The write server can discard named cache entries

The write server SHALL expose a tool that discards a named set of cache entries and
answers with how many of them were removed. A discard that removes none SHALL be
refused as an exhausted action rather than answered with a count of zero, and a
call naming no keys SHALL be refused, saying it left nothing, without asking the
store.

It takes the keys and nothing else that identifies them: no service, no shopper, no
pattern. A tool taking a pattern would be a tool whose blast radius its caller
cannot state, and one taking a service would be one that composed keys from a
format the server holds - which is the service's own and not the server's.

#### Scenario: Named entries are discarded
- **GIVEN** a cache holding the entries a call names
- **WHEN** the tool is called with those keys
- **THEN** they are removed and the number removed is returned

#### Scenario: Entries no longer there are an exhausted action
- **GIVEN** a cache holding none of the entries a call names
- **WHEN** the tool is called with those keys
- **THEN** it is refused as an exhausted action, and no count is returned

#### Scenario: No keys named
- **WHEN** the tool is called with no keys
- **THEN** it is refused, saying it left nothing, and the store is not asked

#### Scenario: The tool takes no pattern
- **GIVEN** the tool's schema
- **WHEN** it is read
- **THEN** it accepts a list of keys, and nothing that could match keys it was not
  given

#### Scenario: A cache that could not be reached is reported as such
- **GIVEN** a cache endpoint nothing is listening on
- **WHEN** the tool is called
- **THEN** it reports a platform that could not be reached, apart from an action
  that failed, exactly as the other write tools do

### Requirement: The first write tool that reaches a datastore declares that it does

The write server SHALL state, in the tool's own description, that this write reaches
the cache directly rather than through the deployment platform.

Every other write in this tier goes to a control plane or a flag provider, and a
reader of the tool list is entitled to know that one of them does not. No control
plane offers this write: the platform's built-in resource actions reach a workload's
lifecycle and its size, and none of them reaches what a cache holds.

#### Scenario: The description says where the write goes
- **GIVEN** the tool's description as the model reads it
- **WHEN** it is read
- **THEN** it says the write is issued to the cache itself

### Requirement: The discard is a typed method on the client package

The write client SHALL expose the discard as `WriteTier.discard_cache_entries`, a
typed method taking the keys and returning `CacheEntriesDiscarded`, which carries
the count removed, as every other write tool is exposed.

#### Scenario: The client exposes it as a method
- **GIVEN** the `WriteTier` the write client package builds
- **WHEN** the discard is called
- **THEN** it is called as a typed method, with the keys as a sequence and a
  `CacheEntriesDiscarded` carrying the count as its result
