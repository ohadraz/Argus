# llm-hypothesis-generation Specification

## Purpose
Covers how Argus turns retrieved evidence into a hypothesis: the real Claude
call behind a typed seam, the enforced response shape, and the domain rule that
a cause and a confidence travel together or not at all.
## Requirements
### Requirement: A real LLM produces the hypotheses from retrieved evidence
The system SHALL have a real Claude model produce its hypotheses from the
evidence the investigation retrieved. Its answer SHALL give, for each
explanation, a summary, a cause type (possibly undetermined), a confidence
between 0 and 1, the evidence it relied on, and - where the cause is about a
specific named thing - the subject it is about.

#### Scenario: An answer is produced from evidence
- **GIVEN** an investigation that retrieved metric buckets and log lines
- **WHEN** the model answers
- **THEN** each explanation carries a summary, a cause type, a confidence in
  `[0, 1]`, and the supporting evidence

#### Scenario: A flag-toggle verdict names the flag it blames
- **GIVEN** evidence in which one feature flag's evaluation changed
- **WHEN** the hypothesis is requested and the model names a feature-flag
  toggle as the cause
- **THEN** the hypothesis carries that flag's name as its subject, as a field
  rather than only inside its prose

### Requirement: The model's response shape is enforced, not parsed by hand
The system SHALL constrain the model's answer to the hypothesis schema through
a strict tool, rather than extracting fields from free text.

#### Scenario: An answer that cannot be read is not accepted
- **GIVEN** an investigation asking for its answer
- **WHEN** the model answers with an explanation the domain rules refuse
- **THEN** no partially-read hypothesis is returned, and the answer is sent
  back to the model saying what could not be read

### Requirement: A hypothesis carries a cause and a confidence together, or neither
The system SHALL reject the construction of a hypothesis that has a cause type
without a confidence, or a confidence without a cause type. A hypothesis with
no determined cause SHALL never be acted on, and this SHALL be enforced by the
system rather than relied upon from the model. Confidence SHALL decide nothing
the system does: a hypothesis naming a cause is worth trying at any confidence.

#### Scenario: A confident verdict naming no cause cannot be built
- **WHEN** a hypothesis is constructed with no cause type but with a confidence
- **THEN** construction fails

#### Scenario: A cause without a confidence cannot be built
- **WHEN** a hypothesis is constructed with a cause type but no confidence
- **THEN** construction fails

#### Scenario: An undetermined hypothesis is never acted on
- **GIVEN** a hypothesis with no determined cause
- **WHEN** the walk looks for a candidate worth trying
- **THEN** it is passed over, and the incident does not route to `mitigating`
  on its account

#### Scenario: A doubtful cause is still tried
- **GIVEN** a hypothesis naming a cause at a low confidence
- **WHEN** the walk looks for a candidate worth trying
- **THEN** it is offered as the one to try

### Requirement: The LLM is reachable only through an injectable typed seam
The system SHALL expose the model behind a typed client interface that callers
depend on, and SHALL allow that client to be substituted at the call site, so
that tests exercise the loop without contacting the API.

#### Scenario: A substituted client keeps a test offline
- **GIVEN** a test that supplies its own client returning a fixed hypothesis
- **WHEN** the Investigator investigates
- **THEN** the fixed hypothesis is used and no network call is made

### Requirement: A hypothesis carries the subject its cause is about
The system SHALL carry, on a hypothesis, the specific thing its cause names -
for a feature-flag toggle, the flag's name - as a typed field distinct from the
summary. The subject SHALL be absent where the cause names nothing specific or
where no cause was determined.

The field exists so that a later phase can act on the Investigator's conclusion
without re-deriving it. A conclusion that survives only as prose forces every
consumer to either parse English or repeat the investigation, and two phases
investigating the same incident separately can reach different answers, of
which the acting one is not the reasoning one.

#### Scenario: A named subject reaches the consumer as a field
- **GIVEN** a verdict naming a feature-flag toggle and the flag it blames
- **WHEN** the verdict becomes a hypothesis
- **THEN** the flag's name is readable from a field on the hypothesis

#### Scenario: An undetermined verdict names no subject
- **GIVEN** a verdict that identified no cause
- **WHEN** the verdict becomes a hypothesis
- **THEN** the hypothesis has no subject

#### Scenario: A subject without a cause cannot be built
- **WHEN** a hypothesis is constructed with a subject but no cause type
- **THEN** construction fails, because a named subject with nothing to blame it
  for is not a conclusion

#### Scenario: The subject is persisted with the hypothesis
- **GIVEN** a hypothesis naming a subject that was stored
- **WHEN** it is read back
- **THEN** the subject is present, so the record of the incident says what was
  blamed and not merely that something was

### Requirement: A named subject is drawn from the evidence, not invented
The system SHALL instruct the model to name a flag, a revision or a service
only as it appears verbatim in the evidence it was given, a file by its path in
the repository, and a key nested in a configuration file by its full dotted
path, and SHALL NOT treat a subject as authorization on its own: a consumer
acting on one SHALL confirm it against the system that owns it before acting.

A name the model invents therefore fails confirmation rather than reaching a
write. This keeps the model's role to selecting among facts the evidence
already contains.

#### Scenario: The prompt constrains where a subject may come from
- **WHEN** the answer is asked for
- **THEN** it says that a flag, a revision or a service is copied verbatim
  from the evidence, a file is named by its path, and a nested key by its full
  dotted path

### Requirement: An answer is every explanation the evidence supports, ranked
The answer tool SHALL ask for a list of explanations that is never empty, each
with its own summary, cause type, confidence, supporting evidence and subject.
The list SHALL be ranked by the model, most likely first, and that order, less
any candidate long-term memory moves to the back, SHALL be the order the
explanations are tried in; the system SHALL NOT re-sort it by confidence.

#### Scenario: An answer of several explanations becomes several candidates, in order
- **GIVEN** an answer listing three explanations
- **WHEN** it is turned into hypotheses for the incident
- **THEN** three hypotheses are produced, each carrying its own cause,
  confidence and subject, and ranked in the order the model listed them

#### Scenario: Every explanation is held to the same coherence rules
- **GIVEN** an answer in which one explanation names a subject but no cause type
- **WHEN** it is turned into hypotheses
- **THEN** the answer is not accepted, whichever place that explanation holds
  in the list

### Requirement: The answer asks for competing explanations, not padding
The answer tool SHALL describe each explanation as a competing account of the
same evidence, and ask for every one the evidence supports, best first.

#### Scenario: Evidence supporting one explanation yields one
- **GIVEN** evidence that supports exactly one explanation
- **WHEN** the model answers
- **THEN** it names that explanation alone

### Requirement: Evidence carries what was already tried and refuted
The evidence given to the model SHALL be able to include the attempts already made for this incident - what was changed, to what state, and that the service did not return to baseline. It SHALL be stated as recorded fact rather than as an instruction about what not to say.

#### Scenario: A resumed investigation is told what failed
- **GIVEN** an incident where a named flag was set off and the service did not recover
- **WHEN** evidence for a later round is built
- **THEN** it contains that flag, the state it was set to, and the fact that the service did not recover

#### Scenario: A first investigation carries no attempts
- **GIVEN** an incident with no attempt yet made
- **WHEN** evidence is built
- **THEN** it carries no attempts section

