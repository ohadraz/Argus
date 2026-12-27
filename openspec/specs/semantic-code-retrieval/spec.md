# semantic-code-retrieval Specification

## Purpose
TBD - created by archiving change 2026-09-17-rag-retrieval-for-code-fix. Update Purpose after archive.
## Requirements
### Requirement: The source can be retrieved by meaning
The system SHALL answer a description of what some code does with the passages
of the service's source that are nearest it in meaning, ranked, and bounded at
eight passages (`MOST_PASSAGES_WORTH_ANSWERING`), a bound the caller does not
set. It SHALL NOT require the description to appear in the source.

#### Scenario: Code is found by what it does
- **GIVEN** source that divides by `len(purchases)` and a repository containing
  the phrase nowhere
- **WHEN** retrieval is asked for "divides by a count that can be zero"
- **THEN** that passage is among the answers

#### Scenario: The answer is bounded
- **WHEN** retrieval answers
- **THEN** no more than eight passages come back, nearest first

### Requirement: A retrieved passage names where it is
The system SHALL answer each passage with the path and line span it occupies, as
`path:start-end` on a line of its own, followed by its text on the lines below -
where the substring channel answers each matching line as `path:line: text`. A
model that has read either answer SHALL be able to go on to read the whole file
from the path it names.

#### Scenario: A hit carries its address
- **WHEN** a passage is returned
- **THEN** its first line is the path and the line span it came from, and its
  text follows

### Requirement: Nothing near enough is an answer, and not reaching the index is not
The system SHALL distinguish a query that matched nothing near enough from an
index that could not be consulted. A store that cannot be reached SHALL raise
rather than answer emptily, and an index nobody has built yet SHALL be answered as
nothing to search, never as a search that found nothing.

#### Scenario: A query with no near passage says so
- **WHEN** retrieval finds nothing above the nearness it requires
- **THEN** it answers that nothing in the source is near that description, which
  is a fact about the source

#### Scenario: An unreachable index is not an empty answer
- **WHEN** the vector store cannot be reached
- **THEN** the call fails, and does not report that the source contains nothing
  like the description

#### Scenario: An index never built says so and nothing of the source
- **GIVEN** a repository no index was ever built of
- **WHEN** retrieval is asked
- **THEN** the model is told that nothing is indexed yet, and is not told that no
  passage reads like its description

### Requirement: Retrieval states when the index is behind
The system SHALL tell a caller, with the answer, when the chunks searched
describe an earlier commit than the repository is at, naming both commits. A
caller SHALL NOT have to ask a second question to learn this. The notice SHALL be
handed over apart from the passages, and SHALL be shown to the model outside the
fence that marks what was retrieved.

#### Scenario: A behind index is declared with its answer
- **GIVEN** an index whose stored chunks describe an earlier commit than the
  deployed branch
- **WHEN** retrieval answers
- **THEN** the answer states that it is behind and names the commit it describes
  and the commit deployed

#### Scenario: A current index says nothing extra
- **GIVEN** an index describing the deployed commit
- **WHEN** retrieval answers
- **THEN** the answer carries the passages and no staleness notice

### Requirement: Retrieval searches only the commit the index describes
The system SHALL take a ref - the branch or commit the caller works against -
and SHALL use it only as what the index's own commit is compared with, for the
notice above; the passages SHALL be searched as the index holds them, never at
the ref. The index describes one commit at a time, and a caller naming another
SHALL find no way to search at it. Code-Fix SHALL fill the ref itself, with the
commit its fix is cut from, and SHALL NOT offer it to the model.

#### Scenario: The ref decides only the notice
- **GIVEN** an index describing one commit
- **WHEN** retrieval is asked at a ref naming another
- **THEN** the passages answered are those the index holds, and a notice beside
  them names both commits

#### Scenario: The model has no ref to pass
- **WHEN** the retrieval tool's parameters are enumerated as Code-Fix offers
  them
- **THEN** none of them names a commit, ref or branch
