# deployment-diff-retrieval Specification

## Purpose
TBD - created by archiving change investigator-reads-what-a-deployment-changed. Update Purpose after archive.
## Requirements
### Requirement: What a deployment changed is retrievable by naming its revision

The system SHALL offer, on the read-only tier, a tool that answers what one
deployment of a named service changed, taking the deployment's revision as its
only subject. The revision SHALL be the same reference the change channel reports
for that deployment, so that the two channels compose without the caller
translating between them.

The caller SHALL NOT be required to name the revision deployed before it. That
revision is in the deployment history and not in anything the caller has seen, so
a caller supplying it would be supplying a guess - and a comparison against a
guessed base is a description of the wrong change that reads exactly like a
description of the right one.

#### Scenario: A deployment's changed files are returned for its revision alone
- **GIVEN** a deployment history in which a named revision was preceded by
  another
- **WHEN** what that revision's deployment changed is requested, naming only the
  service and that revision
- **THEN** the files that differ between the preceding revision and the named one
  are returned

#### Scenario: The revision the change channel reported is the one that is accepted
- **GIVEN** a change event reporting a deployment
- **WHEN** that event's own reference is passed to this channel
- **THEN** it identifies the deployment, with no other reference required

### Requirement: The base of the comparison is the revision deployed before

The system SHALL take as the base of the comparison the revision the deployment
history records as deployed immediately before the named one, not the named
commit's parent in the repository.

A deployment is a change between two deployed states, and several commits can land
between two synchronisations. The commit's parent would then describe a fraction
of what the deployment shipped, while looking like the whole of it.

Where the deployment immediately before is of the same revision, the settings of the
application changed and the revision did not, and what is answered is said in the
requirement on that. A synchronisation made again with nothing changed is no
deployment, and is not looked at here.

#### Scenario: Several commits between two deployments are all reported
- **GIVEN** a deployment whose revision is several commits ahead of the revision
  deployed before it
- **WHEN** what it changed is requested
- **THEN** every file that differs across all of those commits is reported

#### Scenario: A deployment with nothing before it says so
- **GIVEN** a revision that is the earliest in the deployment history
- **WHEN** what it changed is requested
- **THEN** the answer states that there is no earlier deployment to compare it
  against, and it is not reported as a deployment that changed nothing

### Requirement: A deployment of the platform's settings alone is said to be one

The system SHALL say of a deployment that replaced another of its own revision that
what it changed is the application's own settings on the deployment platform, and
SHALL say it before anything else. Where another revision ran before the two, it
SHALL then give what the deployment that put the revision in its place changed, said
to be of that deployment and not of the latest one, or why the two revisions were not
compared.

An image or a parameter set on the application is in no file. Given the comparison
alone, a reader takes the files in it for what the latest deployment changed, and
given a comparison of the revision with itself, for a deployment that changed nothing
and can be ruled out. For the same reason the answer SHALL NOT claim to list every
file the deployment changed.

The answer to any deployment SHALL say when that deployment landed. The platform
records every synchronisation, so a revision can be among the changes read more than
once, and this is what tells which of them the answer is about.

#### Scenario: The settings changed and the revision did not
- **GIVEN** a revision that replaced another, and was then deployed again with another
  image set on the application
- **WHEN** what it changed is requested
- **THEN** the answer first says that both deployments are of the same revision and
  that the application's settings changed
- **AND** then gives the files that differ from the revision before it, said to be of
  the earlier of the two deployments
- **AND** does not claim to list every file

#### Scenario: No other revision was ever deployed
- **GIVEN** a history that holds one revision, deployed twice with other settings
- **WHEN** what it changed is requested
- **THEN** the answer says that the settings changed and that there is no change of
  revision to compare, and does not call it the earliest deployment

#### Scenario: The same settings are synchronised again
- **GIVEN** a revision synchronised again with nothing changed
- **WHEN** what it changed is requested
- **THEN** the answer is that of the deployment that put the revision out, and is dated
  by it

#### Scenario: The write-up names the settings as what set the incident off
- **GIVEN** a cause that names a revision, whose latest deployment changed the settings
  alone and came before the incident began
- **WHEN** the postmortem is written
- **THEN** its trigger is the deployment that changed the settings, said as the
  revision deployed again with other settings, with the time and the person of that
  deployment and not of a later synchronisation

### Requirement: The two revisions are compared where they were deployed from

The system SHALL compare the two revisions in the repository the deployment history
says they were deployed from, and SHALL NOT take the repository holding the service's
source for it. Manifests are often kept in a repository of their own, and a commit of
one is no commit of the other.

Where the two are not known as commits of one repository Argus can read, the system
SHALL answer that nothing was compared and why, SHALL say that this clears the
deployment of nothing, and SHALL NOT ask the code host. A chart's version is no
commit, a platform may record none, and a service whose manifests moved was deployed
from two repositories.

Which repository a deployment came from SHALL be asked of the code host, by the address
the platform recorded, and SHALL NOT be told from whether Argus knows a page a person
could open it at. A company's own code host serves repositories Argus reads and pages it
does not know. An address the code host does not serve names no repository it may be
asked about, since one of its own may have the name.

#### Scenario: Manifests are in a repository of their own
- **GIVEN** a service whose source is in one repository and whose two latest
  deployments were synced from another
- **WHEN** what the latest changed is requested
- **THEN** the files that differ between the two in the repository they were synced
  from are returned

#### Scenario: Manifests are on a company's own code host
- **GIVEN** two deployments of a service synced from a repository of the code host
  Argus is configured to ask, whose pages Argus does not know
- **WHEN** what the latest changed is requested
- **THEN** the files that differ between the two are returned
- **AND** the deployment is said to come from that repository, with no link to it

#### Scenario: The repository is on a host the code host does not serve
- **GIVEN** a deployment synced from an address on another host
- **WHEN** what it changed is requested
- **THEN** the answer says that no two commits are known for it, and the code host is
  not asked

#### Scenario: What was deployed is a chart's version
- **GIVEN** a deployment whose revision is the version of a chart
- **WHEN** what it changed is requested
- **THEN** the answer says that no two commits are known for it and that nothing was
  compared, and it is not reported as a deployment that changed nothing

### Requirement: The answer carries what changed in each file, not only which files

The system SHALL return, for each differing file, both its path and the change
made to it, as the difference itself rather than as a classification of it.

A path alone leaves the caller inferring configuration from a directory name,
which is the inference that fails: the difference between a port that moved and a
function that was rewritten is legible in the change and is guesswork in the path.

The system SHALL NOT label a path as code or as configuration. Which directories
hold configuration belongs to the repository being read and differs between
repositories, so a label applied here would be this system deciding something it
cannot know.

What became of a file SHALL be said by one of a fixed list of words: added, removed,
modified, renamed, copied, changed or unchanged. A code host's word that is none of
them is a comparison that could not be made, since a caller reads the word and nobody
knows what it would say.

A file that was moved SHALL be said with where it was, whether or not it was also
edited. A file with no change to show SHALL be said with the reason: that it was moved,
or is a copy, and the comparison counts no line of it changed; that it was a copy the
deployment took away; or that the comparison carries none for it. That no line changed
SHALL be said only where the code host counts none, since it also leaves out a change
that is too large and one to a file that is not text.

#### Scenario: A file was only moved
- **GIVEN** a deployment that moved a file and changed no line of it
- **WHEN** what it changed is requested
- **THEN** the answer names the file, says where it was, and says that no line of it is
  counted as changed
- **AND** does not say that it is not text or that its change was too large

#### Scenario: A file was moved and the change to it is too large to carry
- **GIVEN** a deployment that moved a file and rewrote it, whose change the code host
  leaves out
- **WHEN** what it changed is requested
- **THEN** the answer says where the file was and that the comparison carries no change
  for it, and does not say that no line of it changed

#### Scenario: The code host has a word for a file that is none of these
- **GIVEN** a comparison that says of one file a word the code host does not document
- **WHEN** what the deployment changed is requested
- **THEN** the answer says the comparison could not be made, and no file is left out
  or said to be modified in its place

#### Scenario: A configuration change is shown as the value that moved
- **GIVEN** a deployment whose only change is one value in a configuration file
- **WHEN** what it changed is requested
- **THEN** the answer names that file and shows the value before and after it
  changed

#### Scenario: A code change is shown as the source that changed
- **GIVEN** a deployment that changed a source file
- **WHEN** what it changed is requested
- **THEN** the answer names that file and shows the lines that changed in it

#### Scenario: No path is labelled as code or as configuration
- **GIVEN** any deployment
- **WHEN** what it changed is requested
- **THEN** no path in the answer is described as being code or configuration

### Requirement: The answer is bounded, and says where it was bounded

The system SHALL bound both how many files one answer describes and how much of
each file's change it carries, and SHALL state in the answer whatever was left
out.

One deployment can be a formatting sweep across a repository. An answer returned
whole would spend a caller's entire remaining context on a change nobody needed
in full - and an answer silently shortened would be read as the whole change,
which is how a cause gets attributed to the last file that happened to fit.

#### Scenario: A change too large to carry whole reports what was omitted
- **GIVEN** a deployment whose change exceeds the configured bound
- **WHEN** what it changed is requested
- **THEN** the answer carries as much as the bound allows and states that it is
  incomplete, naming what was left out

#### Scenario: A change within the bound is reported without a notice
- **GIVEN** a deployment changing one small file
- **WHEN** what it changed is requested
- **THEN** the whole change is returned and nothing is said about omission

### Requirement: The answer is not narrowed to the service's own source

The system SHALL report every path a deployment changed, and SHALL NOT narrow the
answer to the directories configured as holding the service's own source.

That scope exists so that an agent reading a repository reads the service rather
than the rig that stages faults against it, and it is right for the channels that
search and read source. It is wrong here, and inverting: the configuration a
deployment ships lives outside the source tree by definition, so a scoped answer
would hide exactly the file that distinguishes a configuration change - and would
hide it as an empty comparison, which reads as a deployment that changed nothing.

#### Scenario: A configuration file outside the source scope is still reported
- **GIVEN** a deployment whose only change is to a file outside the directories
  configured as the service's own source
- **WHEN** what it changed is requested
- **THEN** that file is reported, and the answer is not empty

### Requirement: A deployment that changed nothing is distinguishable from one that could not be read

The system SHALL report a deployment whose comparison found no differing file as
a deployment that changed nothing, and SHALL report a failure to make the
comparison as a failure, never as an empty answer.

"This deployment changed nothing" is a conclusion an investigation acts on - it
rules the deployment out as a cause. A repository that could not be reached, a
history that could not be read, or a comparison the source refused to complete
support no such conclusion, and must not arrive looking like one that does.

#### Scenario: An unreachable repository is reported as a channel that could not be read
- **GIVEN** a repository the read tier cannot reach
- **WHEN** what a deployment changed is requested
- **THEN** the answer says the comparison could not be made, and does not say
  that nothing changed

#### Scenario: Two revisions that differ in no file report that nothing changed
- **GIVEN** a deployment of another revision whose files are those of the one before it
- **WHEN** what it changed is requested
- **THEN** the answer says the deployment changed nothing

### Requirement: The channel answers only about deployments

The system SHALL answer this channel's question only for a change that is a
deployment, and SHALL say so plainly when asked about a change of another kind.

A feature flag's change has no revision and no repository behind it. Asked about
one, this channel has nothing to compare and the caller has confused two kinds of
change - a correction that is cheap to make and only if it is made.

The read tier SHALL say what is true of the flag and SHALL NOT name a channel to ask
instead: what a model calls each of its tools is said by whoever offers them. The
Investigator SHALL name to its model the tool that reports a flag's changes.

#### Scenario: A flag toggle's reference is refused with a reason
- **GIVEN** a change event for a feature flag toggle
- **WHEN** its reference is passed to this channel
- **THEN** the answer states that no deployment has that revision, and that a flag
  has no revision and no diff to read
- **AND** the Investigator's model is also told which of its own tools reports what
  changed about a flag

### Requirement: The Investigator is offered the channel and nothing it does not need

The system SHALL include this channel in the tools the Investigator is offered,
and the offered tool SHALL remain read-only like every other one it holds.

The channel SHALL NOT record a windowed reading of the investigation. A reading
says which minutes are already in front of the model, and this channel reads no
minutes - one recorded for it would put a windowed retrieval in the record for a
question that has no window.

#### Scenario: The channel appears in the Investigator's offered tools
- **GIVEN** an investigation about to open its conversation
- **WHEN** the tool definitions given to the model are inspected
- **THEN** this channel is among them, and none of the tools offered can change a
  flag, a deployment, or a pull request

#### Scenario: Reading what a deployment changed records no window
- **GIVEN** an investigation that has read what a deployment changed
- **WHEN** what that investigation has read is inspected
- **THEN** no reading with a window is recorded for this channel

