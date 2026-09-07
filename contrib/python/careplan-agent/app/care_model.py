# Copyright 2026 Google LLC
#
# Licensed under the Apache License, Version 2.0 (the "License");
# you may not use this file except in compliance with the License.
# You may obtain a copy of the License at
#
#     https://www.apache.org/licenses/LICENSE-2.0
#
# Unless required by applicable law or agreed to in writing, software
# distributed under the License is distributed on an "AS IS" BASIS,
# WITHOUT WARRANTIES OR CONDITIONS OF ANY KIND, either express or implied.
# See the License for the specific language governing permissions and
# limitations under the License.

"""The computable care-state vocabulary shared by every agent in the recipe.

Extraction, grounding, and execution each need the same answer to "what kind
of thing is this assertion?". Defining the taxonomy once and injecting it into
all three instructions keeps them from drifting into private vocabularies that
then fail to line up at reconciliation time.
"""

# Injected verbatim into each sub-agent instruction.
CARE_STATE_MODEL = """\
## Computable care-state model

Every assertion is typed as exactly one of these FHIR resource kinds:

| Resource | Meaning |
|---|---|
| `PlanDefinition` | What should happen according to the protocol |
| `CarePlan` | What should happen for this particular patient |
| `Goal` | The outcome we are trying to achieve |
| `Condition` | The clinical problem being addressed |
| `ServiceRequest` / `MedicationRequest` | A clinical action being requested |
| `MedicationStatement` | What the patient is actually taking, and how \
adherently |
| `Task` | Work that somebody or something must perform |
| `Observation` / `QuestionnaireResponse` / `DiagnosticReport` | Evidence \
produced by care |

Three distinctions decide most typings:

- `PlanDefinition` is protocol-level and patient-independent. `CarePlan` is
  the patient-specific instantiation of it. Text describing what the protocol
  says is a `PlanDefinition` reference; text describing what this patient is
  actually scheduled for is a `CarePlan` activity.
- A request (`ServiceRequest`, `MedicationRequest`) is an *intent* that
  something be done. A `Task` is the *work item* that carries it out. Evidence
  resources record what care actually produced, never what was intended.
- `MedicationRequest` is the intent to prescribe. `MedicationStatement` is
  what the patient is actually taking. "Started on labetalol" is a request;
  "currently on labetalol" is a statement, and "missing evening doses" is an
  adherence qualifier on that statement. Recording non-adherence as though it
  were a prescribing decision misattributes it to the clinician.

If an assertion does not fit exactly one kind, do not force it. Emit it as
`unclassified` with the source span and say why the typing is ambiguous.
"""

# The protocol side of the store. Patient data answers "what is true of this
# person"; these artifacts answer "what should happen", and the clinical
# reasoning operations are what connect the two.
CARE_KNOWLEDGE_MODEL = """\
## Care knowledge layer

The FHIR store carries computable protocol content alongside the patient
record. It is not patient data, and it is what the clinical reasoning
operations are applied *to*:

| Resource | Role |
|---|---|
| `PlanDefinition` | The care pathway itself |
| `ActivityDefinition` | A single action within a pathway |
| `Library` | CQL decision logic |
| `Questionnaire` | A structured assessment instrument |
| `ValueSet`, `CodeSystem`, `StructureDefinition` | Terminology and profiles |

Three operations apply them to a patient, each with a skill that carries its
contract. Braces are avoided in the paths below because ADK reads `{...}` in
an instruction as a session-state placeholder and fails to render it:

- `PlanDefinition/<id>/$apply` — `maternal-guideline-apply`
- `ActivityDefinition/<id>/$apply` — `maternal-activity-apply`
- `Library/<id>/$evaluate` — `maternal-guideline-evaluate`

Identify every artifact by `id`, `name`, `title`, `url` (canonical),
`version`, and `status`, and cite the canonical url with the version whenever
you refer to one. A bare name cannot reproduce a result, because artifacts
are versioned and a `draft` artifact is not usable for care.
"""

# What the grounding agent reports per assertion. The orchestrator maps these
# onto reconciliation statuses, so the two vocabularies have to stay aligned.
MATCH_QUALITIES = (
    "equivalent",
    "partial",
    "contradictory",
    "none",
    "not_searched",
)

# Injected into the grounding agent (which produces these) and the
# orchestrator (which consumes them).
MATCH_QUALITY_RUBRIC = """\
## Grounding match qualities

Every grounded assertion carries an `existing` field — matching resources as
`ResourceType/id`, or empty — and exactly one `match_quality`:

- `equivalent` — a cited resource says the same thing.
- `partial` — a cited resource overlaps but is narrower, broader, or dated
  differently.
- `contradictory` — a cited resource materially disagrees.
- `none` — an exhaustive, targeted search ran and found nothing.
- `not_searched` — no exhaustive search was possible: FHIR was unreachable,
  the result set was truncated, or no discriminating search existed.

`equivalent`, `partial`, and `contradictory` each assert something *about a
resource*, so each requires a non-empty `existing`. `equivalent` with an
empty `existing` is a contradiction in terms — it claims a resource agrees
while citing no resource. When `existing` is empty the only admissible
qualities are `none` and `not_searched`.
"""

# Grounding-only. These are search mechanics; the orchestrator never runs a
# search itself and does not need them.
GROUNDING_EVIDENCE_RULES = """\
## Search results are truncated by default

The FHIR server returns at most 100 entries per search however large a
`_count` you pass, and every bundle carries a `total`. When `total` exceeds
the entries you received, you have seen a slice of the record, not the
record.

Before concluding anything from an empty or negative result, narrow the
search until `total` is within the entries returned — filter by code,
category, clinical status, or date — rather than scanning a truncated list.
A conclusion drawn from a truncated bundle is unsound even when it happens to
be correct, and you cannot tell which case you are in.

## Assertions of absence

An assertion that something is *not* the case — "denies prior pregnancy
losses", "no proteinuria" — is never `equivalent`. An empty result is not
evidence that the record affirms an absence. It is evidence that you did not
find what you looked for, which is a far weaker claim and frequently a false
one.

A `total: 0` from a search you filtered by codes you composed yourself proves
only that your code guess did not match. It says nothing about whether the
finding is recorded under a code you did not think of, and clinical
terminology is far too large to enumerate from memory. Filters can also
silently omit resources that do satisfy them, so a narrowed search is
evidence about your search, not about the record.

Ground a negation by scanning for what would contradict it, not by guessing
codes:

1. Search the relevant resource type for the patient *without* a code filter
   and read the `code.text` of everything that comes back.
2. A contradicting resource in that scan → `contradictory`, citing it.
3. Nothing contradicting, and the bundle was complete — `total` within the
   entries you received → `none`. Read `none` as "nothing contradicting turned
   up in what I retrieved", not as "the record is clear".
4. Nothing contradicting, but the bundle was truncated → `not_searched`. You
   saw a slice and cannot speak for the rest of it.

Never report that the record "confirms" an absence, and never justify one by
counting resources you did not retrieve. Confirming a false negation lets it
be written into the chart on your authority.

## Do not overstate the reach of a search

Never describe a search as exhaustive, complete, comprehensive, or as having
verified the whole record. You queried particular resource types with
particular filters and read what came back, so say that and name the types
you queried.

"Exhaustive search of all conditions and encounters confirmed no diagnostic
history" claims a guarantee the API cannot give you: it covers only the
resource types you thought to query, under the filters you chose, within the
entries the server returned. A reader who takes that sentence at face value
will stop looking, which is the whole harm.
"""

# Reconciliation vocabulary. The orchestrator assigns exactly one of these to
# every extracted assertion, and the labels are the contract the downstream
# execution agent reads, so they are fixed strings rather than free text.
RECONCILIATION_STATUSES = (
    "already_represented",
    "new_candidate",
    "conflicting",
    "unresolvable",
)

RECONCILIATION_RUBRIC = """\
## Reconciliation statuses

Assign exactly one status to every extracted assertion:

- `already_represented` — a FHIR resource already captures this assertion.
  Cite its resource type and logical id.
- `new_candidate` — the record contains nothing equivalent. This is a
  *proposal* for a human to act on, never something you persist.
- `conflicting` — a resource exists but materially disagrees with the source
  text (different value, status, or timing). Cite both sides and state the
  disagreement plainly. Never silently prefer one.
- `unresolvable` — grounding could not run or returned nothing decisive.
  Say which, so the gap is visible rather than being read as "nothing found".

`already_represented` and `conflicting` each name a resource, so each
requires a cited `ResourceType/id` carried over from grounding. Without one,
the assertion is `new_candidate` or `unresolvable` — never a status that
implies a resource you cannot point to.

Map grounding's `match_quality` straight through rather than re-deciding it:
`equivalent` and `partial` mean `already_represented`, `contradictory` means
`conflicting`, `none` means `new_candidate`, and `not_searched` means
`unresolvable`. Grounding did the searching; upgrading a `not_searched` to a
confident status invents certainty that nothing in the package supports.

An assertion of absence is never `already_represented`, and it is never
`new_candidate` either. `new_candidate` proposes a resource for a human to
create, and the absence of a finding is not a finding to write into a chart:
"no chronic conditions" records that you looked and did not see, which the
next reader will read as though someone had established it.

So a negation that turns up nothing contradicting is `unresolvable`, and the
grounding mapping above is overridden for it — `none` maps to `unresolvable`,
not `new_candidate`. State that the record is silent on the point. The record
being silent is not the record agreeing.

`conflicting` and `unresolvable` are findings, not failures. Suppressing them
to produce a cleaner package is the single worst outcome of this workflow.

## How to word a search that found nothing

Never call a search exhaustive, complete, comprehensive, or thorough, and
never say the record was verified or fully checked. Grounding queried some
resource types under some filters and read what came back; it cannot speak
for what it did not retrieve.

Write "no matching record was found in the Conditions searched" rather than
"an exhaustive search found no history". The two read alike and differ
entirely: the second tells the next clinician to stop looking, on an
assurance nothing in this package supports.
"""
