# code-fix-agent Specification

## Purpose
TBD - created by archiving change 2026-09-15-code-fix-proposes-a-pull-request. Update Purpose after archive.
## Requirements
### Requirement: A fix is proposed, never applied
The system SHALL propose a code fix as a **draft** pull request and SHALL NOT
merge one. Neither MCP server SHALL expose a function that merges, and the
binding the Code-Fix agent holds SHALL contain none - the guarantee being the
absence of the capability rather than a check a later caller could skip (§13).
Draft SHALL NOT be a parameter any caller can vary.

#### Scenario: A proposal is opened as a draft
- **WHEN** a patch is proposed
- **THEN** the pull request is opened as a draft, from the branch carrying the
  fix onto the branch it fixes

#### Scenario: There is no way to merge
- **WHEN** the tools available to Code-Fix are enumerated
- **THEN** no tool merges a pull request, applies infrastructure, or otherwise
  puts the change into service

### Requirement: What comes back is a place a person can read
The system SHALL return the pull request's number and the address it can be read
at. A fix that could not be proposed SHALL be distinguishable from a fix that
was not warranted.

#### Scenario: A proposed fix carries its address
- **WHEN** a pull request is opened
- **THEN** what the walk records is the address a human can open, and the
  incident's account says where it is

#### Scenario: Nothing to fix is an answer
- **WHEN** the agent submits a patch with no files in it
- **THEN** no branch is written and no pull request is opened, and the incident
  records that no code-level fix was found

#### Scenario: A repository that refused is not reported as a proposal
- **WHEN** the repository cannot be reached or refuses the work
- **THEN** the incident records that the fix could not be proposed, which is
  distinct from no fix being found, and the walk continues to the postmortem

### Requirement: A fix does not change whether a file can be run
A file the fix changes SHALL keep whether it could be run at the commit the fix is
written on. A file the fix adds SHALL be an ordinary one, and so SHALL a symbolic
link the fix writes, whose content would otherwise be read as an address. Where the
files of that commit cannot be listed, no branch SHALL be written: whether a file can
be run is then not known, and is not guessed.

#### Scenario: A script that starts an image is fixed
- **GIVEN** a fix that changes a file that can be run
- **WHEN** the fix is written to its branch
- **THEN** the file can still be run

#### Scenario: A fix brings a file of its own
- **WHEN** a fix adds a file
- **THEN** the file cannot be run, whatever its name says

#### Scenario: The files cannot be listed
- **WHEN** the repository does not answer what its files are
- **THEN** no branch is written, and the incident records that the fix could not be
  proposed

### Requirement: A patch is whole files
The system SHALL submit each changed or added file in full rather than as a
diff, and SHALL bring a regression test with the fix where one can be written.
Files sent as a text that holds them SHALL be read as the files they are. A
submission that still does not fit the shape its tool asks for SHALL be sent back
once, saying which part of it does not, and none of it SHALL be proposed: a patch
short of a file is not the patch the model meant.

A submitted file whose content is not the language its path names SHALL be put
back to the model for another attempt rather than written out. A path in no
language Argus reads - it reads Python alone - names none, and its file SHALL
NOT be put back for this. Parsing is the only evidence available here - the
agent proposes statically and never runs what it writes - so whether the content
is source at all is the one thing that can be established before a branch
exists. It also catches a file that ends mid-statement inside an answer that was
otherwise complete, which is the half of truncation a cut-short response does
not cover.

It is put back rather than dropped because the model has already decided what to
write: an elision is a wrapping failure, not a judgement failure, and the
submission that follows is usually the fix written out properly. A file that
never arrives as source SHALL end the run as one that never answered, so that no
branch carries a file nothing can read.

A submitted file whose whole content stands in for the file - a bare word, or
`...` - SHALL be put back in the same way and never dropped, because the files
left would be proposed as a fix without the one the fix is in. A Python file that
is only its docstring is a file, and is kept.

A submission whose files, in a language Argus reads, leave out code the files
they replace hold SHALL be put back saying what is missing, by file: functions,
classes, methods and top-level names no longer defined, functions whose body is
gone, and functions, classes and top-level code that lost lines where a comment
or a bare `...` now stands. What was already told and is still gone was meant to
go, and SHALL NOT be told again; a submission missing nothing else SHALL go on.
A test file SHALL be held to the number of its tests instead of their names,
since a renamed test is not a lost one, but a test whose body is gone SHALL be
told whatever the number. A replaced file SHALL be compared wherever it is in
the repository. Where the source being replaced cannot be read, nothing SHALL be
compared, and the pull request SHALL say so. A replaced file in no language
Argus reads, or one that does not parse as its own, SHALL NOT be compared, and
the pull request SHALL name it.

#### Scenario: Files sent as text are the patch they hold
- **GIVEN** a submission whose files arrive as a text holding the list of them
- **WHEN** the submission is read
- **THEN** the files the text holds are proposed, and the model is not asked again

#### Scenario: A submission short of a file's content is sent back whole
- **GIVEN** a submission of four files, one of them with no content
- **WHEN** the submission is read
- **THEN** none of the four is proposed, the model is told which file has no
  content, and what it submits next is the fix proposed

#### Scenario: Content that is not source is put back rather than written
- **GIVEN** a submission whose file names a Python path and whose content does
  not parse as Python - a pointer to a patch written into the explanation, or an
  answer that stopped mid-file
- **WHEN** the submission is read
- **THEN** the file named is put back to the model as not source, and the fix
  submitted in its place is the one proposed

#### Scenario: A file that is never source reaches no branch
- **GIVEN** a model that submits content which is not source until its budget
  runs out
- **WHEN** the reading ends
- **THEN** the run is reported as one that never answered, and no branch is
  written and no pull request opened

#### Scenario: A placeholder is put back rather than dropped
- **GIVEN** a submission of two files, one of them the word `PLACEHOLDER`
- **WHEN** the submission is read
- **THEN** the file that is a placeholder is named to the model, and nothing is
  proposed until it arrives as a file

#### Scenario: A file sent with its code left out is put back with the names
- **GIVEN** a submission whose module holds one function of the three the file
  on the branch defines
- **WHEN** the submission is read
- **THEN** it is put back naming the two that are gone, before its explanation is
  judged and before it is asked its question

#### Scenario: A function sent as its name alone is put back
- **GIVEN** a submission whose module still names a function of the file it
  replaces, with `...` where its body was
- **WHEN** the submission is read
- **THEN** it is put back saying that function's body is missing

#### Scenario: Something else left out is put back on its own
- **GIVEN** a submission put back for one name, and submitted again with that
  name still gone and another one gone too
- **WHEN** the submission is read
- **THEN** it is put back naming the second alone

#### Scenario: A removal that was meant is accepted the second time
- **GIVEN** a submission put back for the names it no longer defines
- **WHEN** the same files are submitted again
- **THEN** the submission is asked its question, and those are the files proposed

#### Scenario: A renamed test is not a lost one
- **GIVEN** a submission whose test file has as many tests as the one it
  replaces, one of them under another name
- **WHEN** the submission is read
- **THEN** it is not put back for it

### Requirement: A turn that answers more than once is asked for one answer
A turn that submits more than one patch, or a patch beside the report that nothing
needs changing, SHALL have none of them taken: every one of those calls SHALL be
told so, and the agent SHALL be asked to answer once. A turn that answers the
question asked of a patch both ways SHALL be asked the question again. An answer
given twice the same way SHALL be taken. Where the budget is already spent, one
call past it SHALL be given for this, once.

#### Scenario: Two patches in one turn are neither of them opened
- **WHEN** a turn submits two patches
- **THEN** nothing is written, both calls are told why, and the patch submitted
  after is the one asked about

#### Scenario: A patch beside the report that none is needed is not dropped
- **WHEN** a turn submits a patch and reports that nothing needs changing
- **THEN** neither is taken, and the agent is asked for one answer

#### Scenario: A yes beside a no is no answer
- **GIVEN** a patch the agent is asked about
- **WHEN** a turn answers both yes and no
- **THEN** the question is asked again, and no pull request is opened by that turn

### Requirement: An explanation nobody checked says so
Where the fix that is proposed is not one the explanation judge read and found
sound, the pull request SHALL say, under the explanation, that it was not checked
against what the agent read, and why: the judge did not answer, no time was left,
the explanation was submitted in a call granted past the budget, or the fix was
submitted again after the check. The fix SHALL be proposed all the same, and what
was submitted again SHALL NOT be judged again. An explanation with no words in it
SHALL carry no such line.

#### Scenario: A judge that did not answer is said in the pull request
- **GIVEN** a submission every check lets through
- **WHEN** the explanation judge does not answer
- **THEN** the pull request is opened, and its body says the explanation was not
  checked because the model that checks it did not answer

#### Scenario: A rewrite past the budget is not judged and says so
- **GIVEN** a submission sent back on the last call the budget allows
- **WHEN** it is submitted again in the call granted for that
- **THEN** its explanation is not judged, and the pull request says it was not
  checked

#### Scenario: A fix submitted again after the check says so
- **GIVEN** a submission sent back for a claim its judge flagged
- **WHEN** it is submitted again with that claim corrected
- **THEN** it is not judged again, and the pull request says it was submitted
  again after the check and not read since

#### Scenario: An explanation its judge found sound carries no line
- **WHEN** the explanation judge answers and flags nothing
- **THEN** the pull request says nothing of the check

### Requirement: A fix brings the test that proves it
The system SHALL propose the test exposing the bug alongside the change that
fixes it, in the same pull request, and SHALL withhold no path from the patch -
a repository with a file the agent may not write is one where a fix cannot
carry its own evidence. Whether a patch is correct SHALL be answerable from
outside the repository, by running the proposed tests against the base branch
and against the fix.

#### Scenario: A proposed fix carries its own test
- **WHEN** a patch is submitted for a fault in the code
- **THEN** it includes the test that fails against the deployed branch and
  passes against the fix

#### Scenario: No path is withheld from a patch
- **WHEN** a patch names a file anywhere in the service's repository
- **THEN** it is written, tests included - what bounds the change is that it
  lands on a branch nobody runs and that merging is a person's act

### Requirement: The reading is bounded and the cause is given
The system SHALL tell the agent what the investigation concluded rather than
asking it to investigate again, and SHALL bound how long it may read. The bound
SHALL NOT be expressed to the model.

#### Scenario: The agent is told the cause
- **WHEN** Code-Fix is invoked
- **THEN** the hypothesis the walk reached is put to it, and the incident it is
  fixing is named so the branch can be named after it

#### Scenario: A model that never answers proposes nothing
- **WHEN** the agent reads without ever submitting within its turns
- **THEN** nothing is written and nothing is proposed

### Requirement: Which retrieval channel the agent gets is configured
The system SHALL assemble the agent's retrieval tools from configuration -
substring search, retrieval by meaning, or both - and SHALL retain both
implementations whichever is configured. Neither SHALL replace the other, so
that which one localizes a fault better on a given repository stays a question
the benchmark can put rather than one the code has already answered.

#### Scenario: The agent is offered what it was configured to have
- **GIVEN** retrieval by meaning is the configured channel
- **WHEN** the agent's tools are assembled
- **THEN** the meaning channel is among them, and the loop is otherwise unchanged

#### Scenario: Both channels can be offered at once
- **GIVEN** both channels are configured
- **WHEN** the agent's tools are assembled
- **THEN** it may search by substring and by meaning within the same attempt

#### Scenario: Neither implementation is removed
- **WHEN** the retrieval implementations available to the agent are enumerated
- **THEN** both substring search and retrieval by meaning are present, whatever
  is configured

### Requirement: The agent is told when what it searched is behind
The system SHALL state in the agent's opening message, as a fact rather than a
caveat, when the index it will search describes an earlier commit than the
deployed branch, naming the commit indexed and the commit deployed. The agent
SHALL NOT be left to infer this from what it reads.

A limitation the model cannot detect from the inside is stated to it, on the same
rule the investigation loop follows for a bound it cannot see: a model reading
passages from an earlier commit reports the same confidence as one reading
current code, because it cannot miss what it was never shown.

#### Scenario: A behind index is stated up front
- **GIVEN** the index describes an earlier commit than the deployed branch
- **WHEN** the agent is opened
- **THEN** the message states that the code it can retrieve may not be the code
  deployed, and names both commits

#### Scenario: A current index is not remarked on
- **GIVEN** the index describes the deployed commit
- **WHEN** the agent is opened
- **THEN** the message says nothing about staleness

### Requirement: A retrieval channel that failed is not a failed attempt
The system SHALL answer a failed retrieval call as a tool result the agent reads,
as it does for every other tool, and SHALL NOT end the attempt on one. An agent
offered both channels SHALL be able to fall back to the other.

#### Scenario: An unreachable index costs one turn
- **GIVEN** the vector store cannot be reached
- **WHEN** the agent retrieves by meaning
- **THEN** it is told the call failed, keeps the turns it has left, and may
  search by substring instead

### Requirement: A fix may carry the repair of what the fault already wrote

The system SHALL allow a proposed fix to contain, beside the change that stops
the fault, a second file that repairs the data the fault has already written.

Some faults leave a residue. A write path that stopped keeping two values in step
is fixed by a patch, and every value it already wrote stays wrong afterwards -
so a pull request holding only the patch is a pull request that closes an
incident while leaving the damage in place. Both belong in one pull request,
because they are one change: a reviewer approving the fix is approving what has
to happen to the rows behind it.

#### Scenario: The repair is proposed beside the fix
- **GIVEN** a cause whose fault has already written wrong values
- **WHEN** a fix is proposed for it
- **THEN** one pull request carries both the change that stops the fault and a
  script that repairs what it wrote

#### Scenario: An ordinary fix is unchanged
- **GIVEN** a cause whose fault left nothing behind
- **WHEN** a fix is proposed for it
- **THEN** the pull request carries the change alone

### Requirement: A repair is proposed and never run

The system SHALL NOT execute a repair it proposes, and SHALL hold no capability
that could. A repair rewrites stored data and cannot be undone by putting a value
back, which places it outside what Argus may do unasked by the same rule that
keeps it from merging its own pull requests (§13).

#### Scenario: Nothing in the binding can run a repair
- **WHEN** the functions available to the Code-Fix agent are enumerated
- **THEN** none of them executes a script against the target's data

#### Scenario: The pull request says the repair is owed
- **GIVEN** a pull request carrying a repair script
- **WHEN** its body is read
- **THEN** it says the repair has not been run and that a person must run it

### Requirement: The deployment's configuration is part of what the agent can find

The source scope the agent lists and searches SHALL include the directory holding
the service's deployment configuration, alongside its source and its tests. A
fault in a values file or a scrape configuration is a fault in the service as
deployed, and a fix the agent cannot find the file for is one it guesses at.
Both retrieval channels SHALL answer the same scope.

#### Scenario: A configuration file is listed
- **WHEN** the agent lists the repository's files
- **THEN** the files under the deployment configuration directory are among them

#### Scenario: A configuration file is found by search
- **WHEN** the agent searches for a string that appears only in the scrape
  configuration
- **THEN** that file is returned

