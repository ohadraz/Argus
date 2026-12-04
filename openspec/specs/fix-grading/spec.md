# fix-grading Specification

## Purpose
Whether a recorded Code-Fix patch actually works, decided by running the Target Service own tests against it. Code-Fix proposes statically and never learns; this is the only thing that finds out, and it spends nothing to do so.
## Requirements

### Requirement: A recorded fix is graded by the Target Service's own tests

The system SHALL decide whether a recorded Code-Fix patch works by running the
Target Service's test suite against it, and SHALL reach that verdict without
calling a model. Code-Fix proposes statically and never learns whether its patch
works; this is where that is found out, against patches already captured in the
committed corpus.

The suite is the Target Service's `tests/io_shop`, never its whole `tests`: the
harness suite beside it asserts the planted faults are still present, so every
working fix breaks it by design. The suite SHALL first pass on the Target
Service as committed, before anything is written, so that every later failure
is attributable to what the patch wrote. A patch whose every file is
configuration MAY come without a test; the run of its test files alone is
skipped, and the whole patch SHALL still leave the suite green.

#### Scenario: A patch that fixes the fault and proves it

- **WHEN** a recorded patch's test files alone are written to a worktree of the
  Target Service and those test files alone are run, and then the whole patch is
  written and the suite is run
- **THEN** the first run SHALL fail and the second SHALL pass
- **AND** the patch SHALL be reported as holding up

#### Scenario: The service was not sound to begin with

- **WHEN** the suite fails on the Target Service before any patch is written
- **THEN** no patch SHALL be reported as holding up

#### Scenario: A patch whose test proves nothing

- **WHEN** a recorded patch's test files alone are written and run, and they pass
- **THEN** the patch SHALL be reported as having brought a test that passes
  without the fix
- **AND** it SHALL NOT be reported as holding up, whatever the whole patch does

#### Scenario: The red run fails on an import

- **WHEN** the patch's test files, run alone, fail because they will not import
  against the Target Service without the fix
- **THEN** the red run SHALL count as failing, as a failing assertion does: a
  fix that adds a module, a class or a constant leaves its test unable to import
  until it is applied
- **AND** the suite having passed before anything was written is what makes the
  import error the patch's rather than the Target Service's

#### Scenario: The tests that failed are the tests that pass

- **WHEN** the whole patch is applied after a red run
- **THEN** every test that failed in the red run and belongs to the patch's test
  files SHALL pass
- **AND** a patch whose own failing tests still fail SHALL NOT be reported as
  holding up

#### Scenario: A patch that breaks the service

- **WHEN** the whole patch is written and the suite fails
- **THEN** the patch SHALL be reported as leaving the suite red
- **AND** it SHALL NOT be reported as holding up

#### Scenario: A walk that proposed no fix

- **WHEN** a corpus contains no `submit_fix` answer
- **THEN** that scenario SHALL NOT be graded
- **AND** it SHALL NOT be counted as a failure, unless its scenario is one
  declared as having to carry a fix

#### Scenario: A walk that had to propose a fix went quiet

- **WHEN** a recorded corpus for a scenario declared as having to carry a fix
  contains no `submit_fix` answer
- **THEN** grading SHALL fail, naming that scenario

### Requirement: The grader is written by a human, not by the agent it grades

The grader SHALL live under `tests/eval/` and SHALL be subject to the same
prohibition as every other test here: Claude proposes it and a human applies it.
The patches it grades were produced by a prompt Claude wrote, so a grader Claude
also wrote would be the agent marking its own work.

#### Scenario: The grader needs changing

- **WHEN** the grader's behaviour has to change
- **THEN** the change SHALL be proposed for a human to apply
- **AND** it SHALL NOT be written directly by Claude, nor moved outside `tests/`
  to make that possible

### Requirement: Grading never spends money and never records a result

Grading SHALL make no model call, and SHALL write no results file. Its inputs -
the recordings and the Target Service - are both committed, so a verdict for any
commit is recovered by checking that commit out and grading again. A stored
result would duplicate what version control already holds and would go stale the
moment a corpus is re-recorded.

#### Scenario: A verdict is recovered rather than looked up

- **WHEN** the verdict for an earlier corpus is wanted
- **THEN** grading SHALL be run again against that commit
- **AND** no file recording earlier verdicts SHALL exist to consult

#### Scenario: Grading reports as a gate

- **WHEN** any graded patch does not hold up
- **THEN** the run SHALL print which patch and why, and SHALL exit non-zero

### Requirement: Grading leaves the Target Service's tracked files and uncommitted work as they were

Grading SHALL leave the Target Service's tracked files and any uncommitted work
in its checkout as they were. What it writes there is the Target Service's own
environment, synced from the lock at HEAD and keeping whatever else is installed
in it, and the git records of its worktrees, pruned when grading ends. The
baseline, and each patch, SHALL be graded in a throwaway git worktree of the
Target Service's HEAD, one worktree each, so that no patch sees another's files
and somebody's uncommitted work in the checkout is neither graded nor touched.
Each worktree SHALL be removed when its grading ends, whether or not it
succeeded.

#### Scenario: The Target Service has uncommitted changes

- **WHEN** grading starts and the Target Service's tree is not clean
- **THEN** grading SHALL run against HEAD, and the uncommitted changes SHALL be
  left as they were

#### Scenario: Grading fails part-way

- **WHEN** the suite cannot be run, or grading raises after writing a patch
- **THEN** that patch's worktree SHALL be removed, and the Target Service's
  tracked files and uncommitted work SHALL be as they were before grading began
