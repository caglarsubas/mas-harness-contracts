# Knowledge retrieval contracts: the word search

`CON-RETRIEVAL-001` publishes source contracts: nine schemas, three routes, the
38 rules RT01 to RT38, a checker and its vectors. It is no search, no index and
no store, and it shows of no running system that it keeps these rules.

| Part | Where |
|---|---|
| Forms | `schemas/v1alpha1/retrieval/` |
| Routes | `openapi/retrieval.openapi.json` |
| Checker | `scripts/check_retrieval.py` |
| Vectors, and the form of a vector | `tests/fixtures/retrieval/` |

Where a schema can say a rule, it does. This page says the rest, and it is the
only source for whoever writes vectors of their own.

## Words used here

- **Passage:** a stretch of a document's stored text. **Reference:** the four
  members that name it.
- **Source:** where documents come from. **Version:** one document as received,
  named by the SHA-256 of its bytes.
- **Generation:** one built index. One is active at a time; the **swap** makes
  the next one active in a single step.
- **Accepted, waiting:** a version is accepted when the platform takes it, and
  waits until a generation that holds it is active.
- **Resolve:** read a passage again by its reference.
- **Given passages:** those that the model got to write the answer from. **Named
  passages:** those of them that the answer's text names as its sources.
- **Last check:** the question, before an answer goes out, whether each given
  passage may still be shown, named or not.
- **Checking service:** the service of the knowledge plane that makes the last
  check. **Delivering service:** another one, which holds the answer and sends it.
- **Withheld:** an answer that the last check does not let out.
- **Class:** all sources with equal access attributes (RT19).
- **Telling words:** the words of a question that say something. **Floor:** the
  least share of them that a passage must hold.

## The three routes

| Route | Request | Reply | Refusals |
|---|---|---|---|
| `POST /knowledge/v1/retrieve` | retrieve-request | retrieve-answer | 400, 401, 403, 503 |
| `POST /knowledge/v1/passages:resolve` | resolve-request | resolve-answer, at most 262,144 bytes | 400, 401, 503 |
| `POST /knowledge/v1/answers:check` | resolve-request | answer-ending, and nothing else | 400, 401 |

- 200 stands for every answer, also NO_MATCH, a passage that is not available,
  and an answer that is withheld. 400 is REQUEST_INVALID. 401 has no body. 403 is
  SEARCH_NOT_PERMITTED, for the search only. 503 is INDEX_UNAVAILABLE or
  PERMISSION_UNAVAILABLE, and for the search also INDEX_STALE.
- `answers:check` never answers 403 or 503: a permission service, a store or a
  list of withdrawn sources that is away is the withheld ending (RT17, RT35).
- The operation's id travels in the header `Planeon-Operation-Id`, not in the
  request. `retrieve` and `answers:check` need it; `passages:resolve` does not.
- Tenant and person come from the proof of identity (RT11).

## Every closed word, and whether a new try makes sense

`retryable` says to the person whether the same question can end otherwise
without somebody changing something first. Each word has one fixed value (RT36).

| Ending | reason | When | retryable |
|---|---|---|---|
| ANSWERED | absent | the last check passed | false |
| WITHHELD_AT_LAST_CHECK | absent | at least one given passage may no longer be shown, named or not | true |
| NOT_ANSWERED | NO_MATCH | nothing matched that this person may see, or the model's answer names none of the given passages | false |
| NOT_ANSWERED | ANSWER_SOURCES_UNREADABLE | the names in the model's answer cannot be read, or one of them is not that of a given passage | false |
| NOT_ANSWERED | INDEX_UNAVAILABLE | the store, an active generation or the list of withdrawn sources is not there | true |
| NOT_ANSWERED | INDEX_STALE | the limit of RT16 has passed | true |
| NOT_ANSWERED | PERMISSION_UNAVAILABLE | the permission service is away before the search | true |
| NOT_ANSWERED | SEARCH_NOT_PERMITTED | this person may not search at all | false |
| NOT_ANSWERED | MODEL_UNAVAILABLE | the model gives no whole answer: no reply, its time limit and that of the count included; a reply that is cut off, at the output limit or on the way, or that cannot be read as a reply; or any other status than 200, 400, 401, 404 and 422, so also 403, 429, 500, 503 and 504 | true |
| NOT_ANSWERED | BUDGET_EXHAUSTED | not even the first passage fits | false |
| NOT_ANSWERED | PASSAGE_SUPERSEDED | a passage was superseded (RT14) | true |
| NOT_ANSWERED | LAST_CHECK_UNAVAILABLE | the checking service gives no reply (RT35) | true |

| Refusal | When | retryable |
|---|---|---|
| INDEX_UNAVAILABLE, INDEX_STALE, PERMISSION_UNAVAILABLE | as above | true |
| SEARCH_NOT_PERMITTED | as above | false |
| REQUEST_INVALID | the request has not the closed form | false |
| PASSAGE_NOT_AVAILABLE | RT13 | false |
| PASSAGE_MISMATCH | the reference's digest does not fit the stored text | false |

- The word of a refused search, or its NO_MATCH, is also the reason of the ending
  that follows from it, letter for letter. Another reason, or another ending, breaks RT24.
  One refusal has no ending: with REQUEST_INVALID the platform itself has asked wrongly, so the
  task ends FAILED and no answer-ending is written. An ending that stands there all the same
  breaks RT24, whatever its word.
- **NO_MATCH ends an operation in two cases:** the search found nothing, or the model was given
  passages and its answer names none of them. So it says that the passages do not hold the answer,
  and the person reads that no answer was found. A model that forgets to name its source ends here
  too. The ending does not tell the two apart; the step `model` of a sequence does.
- **ANSWER_SOURCES_UNREADABLE:** a name that cannot be read, or that belongs to no given passage,
  would leave the list of sources short or wrong. One such name is enough, whatever the others are.
- **In both cases no text goes on, and so no last check is needed.** One that is made all the same
  is no fault; the ending stays the one named here, whatever that check says, and also if it gets no reply.
- **MODEL_UNAVAILABLE and BUDGET_EXHAUSTED** end an operation whose model gave no whole reply, or
  was not asked. After a whole reply neither is true, and the last check decides, or one of the two
  cases above.
- **BUDGET_EXHAUSTED:** "fits" has three bounds: the greatest input, the model's
  window less the reserved output, and what is left of the task's budget. If the
  first passage fits and not all do, passages are left out from the end of the
  order and the rest is counted again; that is an answer, not this word.
- **A task that ends FAILED has none of the three endings.** If the search is refused with
  REQUEST_INVALID, or the model answers 400, 401, 404 or 422, the platform itself has
  asked wrongly: the task ends FAILED and no answer-ending is written. Every other reply of
  the model that is no whole answer ends with MODEL_UNAVAILABLE, so that the person gets a
  word and no silent end.
- **false forbids nothing.** A person may ask again at any time.
- **true starts nothing.** No client, queue or service reads it as an order (RT34).
- An outcome is MATCHES or NO_MATCH. A resolved passage is CURRENT or SUPERSEDED.

## The rules

### What a search answers

- **RT01** Every word is out of a closed list, no form has a member that is not
  named in it, nothing is free text, and `null` stands nowhere.
- **RT02** MATCHES has 1 to 16 passages, NO_MATCH the empty list, a refusal no
  such member.
- **RT03** An index that is away or out of date is a refusal, never an empty list.
- **RT04** The permission to search is asked before the index's state is told.
  Without it the answer is SEARCH_NOT_PERMITTED, and PERMISSION_UNAVAILABLE if the
  permission service is away, also when the store is stopped.
- **RT05** A withheld passage leaves no trace: no number, no gap, no word.
- **RT07** NO_MATCH says nothing of documents or of waiting versions.
- **RT08** `outputDigest` covers the list of references only, in their order.
- **RT18** `indexedThrough` is always there: the time up to which accepted versions
  are in the generation. `newerVersionAccepted` is true only if a newer version of
  the source is accepted that this caller may see.
- **RT20** `requestDigest` covers the closed request and the caller, that is tenant
  and person from the proof of identity. It names no audience and no operation, and
  it is told in no ending.

### Requests and references

- **RT10** A reference has four members: `sourceId`, `documentVersion`, `passage`
  with `start` and `end`, and `passageDigest`. The passage has at least one byte;
  its text has these bytes and this digest.
- **RT11** The tenant and the person come from the proof of identity. A request that
  names either is refused.
- **RT21** A passage has at most 2,048 bytes. A document has at most 1,048,576: a
  passage that ends behind that breaks RT21, and RT10 beside it.
- **RT22** A citation is right if it holds the whole expected passage of the same
  document version.
- **RT28** A question has 1 to 2,000 characters and at most 8,000 bytes of UTF-8. A
  character is a Unicode code point, counted as sent: nothing is put together, taken
  apart or trimmed before the counting, so a letter and an accent of its own are two.
  A question that holds U+0000 or half of a surrogate pair alone is refused like one that is
  too long. No other sign is a reason to refuse it.

### Reading again

- **RT12** The permission is asked at each reading.
- **RT13** One refusal, PASSAGE_NOT_AVAILABLE, stands for a passage that is unknown,
  another tenant's, withheld, withdrawn or no longer kept. PASSAGE_MISMATCH is told
  only to a person who may see the source.

`passages:resolve` gives one result for each reference, in its order. It asks the
permission by the source's id alone.

### Versions, swaps and clocks

- **RT14** No superseded passage is delivered. A passage is superseded from the swap on that
  makes a generation active with a newer version of its source, not from the acceptance of
  that version. Until then it is CURRENT, and `newerVersionAccepted` tells of the waiting one
  as RT18 says. The word said too late breaks RT14: CURRENT, or an ANSWERED
  of the last check, after the swap. The word said too early breaks RT15: SUPERSEDED, or
  PASSAGE_SUPERSEDED at the last check, before the swap.
  If the last check finds that a passage
  was superseded, and every passage may still be shown, it hands over NOT_ANSWERED
  with PASSAGE_SUPERSEDED. The first time the delivering service searches once more,
  under a new operation id, on another generation and with the same `requestDigest`;
  the second time that is the ending. Withheld goes before superseded, so this word
  never stands for an answer of which something was withheld. The delivering service
  knows whether it was the first time. For the new search and its answer everything
  starts anew: operation id, last check and bound.
- **RT15** The old generation answers until the swap.
- **RT16** The clock runs from the acceptance of the oldest waiting version; a newer
  one does not start it again. When it has run for longer than the tenant's limit,
  the search answers INDEX_STALE. The last successful reading of the sources' events has
  the same limit. `passages:resolve` never refuses with INDEX_STALE, and that word there
  breaks RT16: it reads one passage by its reference, and permission, withdrawal and
  deletion are read anew each time.
- **RT17** A withdrawn source leaves at once and the rest stays. Search, resolve and
  last check read the withdrawn sources themselves, in the same snapshot as the
  passages, and wait for no event. If they cannot be read, or the store of the passages
  cannot, search and resolve refuse with INDEX_UNAVAILABLE, and the last check withholds.
  The record then says NOT_CONFIRMED; another reason that is not true as well breaks RT26,
  and an answer let out breaks RT17.

The event `data.source.revoked.v1` starts a withdrawal; its form stays the
producer's. The withdrawn sources are read through one narrow view of ingestion, a
named exception to "each service reads only its own schema". The view names two things
and nothing else, by id alone: withdrawn sources, and document versions whose bytes were
deleted.

A limit that stays: a source that is refused after a new ontology version leaves no
record and no event, so no clock can run from it. It shows as not up to date only
when its last assessment runs out.

### Who may see what

- **RT19** The permission comes before the cut at `topK`. The search asks for access
  classes, not for documents, and the question carries no source id. A generation has
  at most 128 classes. A class is refused or allowed as a whole. The sources of
  the given passages are asked by id before the answer goes out, at the last check together with
  their classes (RT38); one refusal, of a source or of a class, refuses the answer.
  The search asks for its classes by `POST /trust/v1/policy:decideList` too, in one call:
  at most 128 rows of classes without a source's id, none twice; the row that asks for the
  search itself goes in the same call, and its form is the trust plane's. Another route or
  a second call breaks RT19. A search that answers MATCHES or NO_MATCH has asked for every
  class of the active generation but those whose sources in that generation are all withdrawn;
  one left out breaks RT19, also if nothing in it would have matched. A class whose sources in
  that generation are all withdrawn may be asked for or left out; if it is asked for, the reply
  needs a row for it like for any other. A generation holds plain text and
  Markdown alone, so the class of sources that have nothing but rows (JSON, NDJSON, CSV) is none of
  its classes; a row for a class that the active generation does not hold breaks RT19 as well.
  A search that cannot ask for all
  refuses with PERMISSION_UNAVAILABLE. The rows for the classes are not judged if the person
  may not search, no generation is active, the store or the list of withdrawn sources is
  away, or the index is out of date: the classes cannot be read then, or are not needed.

A class is all sources with equal attributes out of a closed list of four:
`classification`, `residency`, `connectorKind` and `readerGroups`. Its id is the digest
of these attributes, and the permission service makes it. A source's definition never
changes, so its class does not either: a later version of a source that comes with another class,
or with other attributes, breaks RT19. In a vector a class has a name in place of the
digest.

`classification` is PUBLIC, INTERNAL, CONFIDENTIAL or RESTRICTED. `residency` is a list of
1 to 32 different regions, each of the form `^[a-zA-Z0-9][a-zA-Z0-9._:/-]{0,127}$`, in
ascending order by code point. `connectorKind` is FILE, HTTP, POSTGRESQL or EVENT. The source's
registration judges these three, and no vector of this contract does.

`readerGroups` names the groups that may read the source: 1 to 16 different ids, each
of the form `^[a-zA-Z0-9][a-zA-Z0-9._:/-]{0,127}$`, so ASCII only, in ascending order by
code point: capitals before small letters. They are compared exactly. A person has to be in at least one
of them; the rules on classification and region hold besides. Each delivery names the
groups, and its two signers sign them too. A source without them is not registered;
missing never means everybody: that is a group of its own. Who belongs to a group stands
in the signed policy of the permission service and not here: whoever joins or leaves
changes no source and no class. Other groups for a source mean a new source.

A reply counts only if it is for this person, organization and question and has exactly one
row for each row that was asked, and no other. Else it counts as no reply: at the search
PERMISSION_UNAVAILABLE, at the last check withheld. That holds also for a row that need not
have been asked: a search that asked for a class of withdrawn sources, got no row for it and
answers MATCHES or NO_MATCH breaks RT19, and a record that names the `decisionId` of such a
reply breaks RT06. If the question itself leaves out a row that had to be asked, or has one
twice, its reply counts as none too, and the question breaks RT19 at the search and RT38 at
the last check. A source that is withdrawn need not be asked at the last check; if it is not,
its class is not asked either, unless another source that is asked has it. A yes with
obligations counts as a no.

Class 129 is refused when its source is registered, and again when a generation is
published. It is never left out without a word.

**Said openly:** a rule against one single document costs the whole answer. The
search does not know the rule and finds the passage; the last check refuses it, and
each new try ends the same way until the policy is corrected. By then the passage
has been given to the service that writes the answer and to its model, but not to the
person. Whoever wants to keep a document from a person at the search gives its source
reader groups of its own, and so a class.

### What is found, and in which order

- **RT23** Only plain text and Markdown is found and cited. That a source of rows
  cannot be searched stands in the source's own status, never in an answer.
- **RT27** What is found, and in which order, depends on the question, the passages'
  text, the generation's word setting and floor, the permission and the list of
  withdrawn versions, and on no term of the ontology.
- **RT29** A passage is found if it holds at least the floor's share of the question's
  telling words. Different words count once. The order is share, closeness,
  reference. Of two found passages of one document version that share bytes, only the
  earlier in the order is given. This is decided one by one, in the order: a passage is
  left out if it shares bytes with one that is already given, and only then. So if A
  overlaps B and B overlaps C, and A does not overlap C, A and C are given. Passages share bytes
  only within one document version, and a version is seen as a whole or not at all; so a
  passage that the caller may not see never leaves out another. `topK` counts after that.
  Word setting and floor
  belong to the generation. Nothing is counted over passages that the caller may not
  see.

**Share:** the greater one first. **Closeness** is the number of words in the shortest
stretch of the passage that holds, at least once, each of the question's telling words
that the passage has. All words in the stretch count, the silent ones too. The smaller
number comes first; if it is the same, the reference decides: by `sourceId`,
`documentVersion`, `start` and `end`, the smaller first.

The generation's fixed word setting alone decides which words are telling. How often a
word occurs plays no part in that, nor in the share. A question without any telling word is valid and gets
NO_MATCH, decided after the permission and the state of the index, before any passage
is searched. So a stopped store never answers NO_MATCH.

The stored text comes from the extraction `planeon.text-identity`, version 1: strict
UTF-8, nothing changed. Rows of JSON, NDJSON and CSV are rewritten into canonical
records when they are read, so a place in the record is no place in the file. A tenant
with sources of rows only gets NO_MATCH; a page for users must read the sources'
status beside it, in the member `search` of
`GET /knowledge/v1/sources/{id}/readiness`, which another packet adds.

The search calls no domain service when a question comes. The accepted ontology and
mapping versions are settled when a generation is built and activated.

### How an answer ends

- **RT24** `ending` and `retryable` are always there. Only ANSWERED has `references`,
  1 to 16, and `showForSeconds`, a whole number from 1 to 30, and it always has both.
  Only NOT_ANSWERED has a `reason`, and always. A member that does not apply is
  absent, never null and never empty.
  **All given passages are checked, and only the named ones are handed on.** The request for the
  last check has the references of all given passages, in the order in which the model got them.
  The ANSWERED of the checking service has the references of that request, all of them and in
  their order; one that stands there twice stands here twice. The ANSWERED with which the
  delivering service ends the operation has those of the named passages alone, each once, in the
  order in which the answer first names them; at least one, and none that was not checked. So a
  no to a passage that the model was given withholds the answer, also if the answer does not name
  it: the model has read it. That ending does not tell which other passages were given.
- **RT25** For a withheld answer `retryable` is always true.
- **RT36** `retryable` has one fixed value for each word, as in the tables above.
- **RT34** "Withheld" is a result, not an error, and no part of the platform tries
  again by itself. A new try is a new operation that the person starts, with a whole
  new search. A second last check under a withheld operation id is withheld again,
  without asking anybody, for as long as the tenant keeps the evidence.
- **RT35** If the checking service gives no reply, the delivering service ends with
  NOT_ANSWERED and the one reason LAST_CHECK_UNAVAILABLE, whatever the permission's
  state is, and no text of the answer goes out. A reply that is no ending counts as no
  reply. The checking service turns each of its own timeouts, and every refusal that it
  meets, into the withheld ending; so silence means that this service is away, and
  nothing about a passage. A reply that comes after the end changes nothing
  and counts as no reply: a text that goes out on it breaks RT35 and RT37, and an end changed
  by it breaks RT35.

### The last check

- **RT30** The service that delivers an answer is another one than the one that makes
  the last check. It asks by `answers:check`, gets the ending alone, and does not
  resolve the references itself in place of that check.
- **RT33** What the checking service hands over for a withheld answer is the same for
  all three reasons: the same body byte for byte, the same status code, but for the
  operation's own id and time.
- **RT38** The last check asks for a fresh decision, never a kept one, by
  `POST /trust/v1/policy:decideList` and by no other route. In one call stand the
  sources of all given passages, each with its id and its class, and all their classes without an
  id: at most 16 and 16, none twice (rows of the call, not references of the request); the
  row that asks for the search itself goes in the
  same call, and its form is the trust plane's. If the person may no longer search at all, the
  answer is withheld with PERMISSION_GONE, whatever the other rows say: a no to that row is a
  no to every row of the call. The record then counts every given passage, but for one
  that has another true reason too; a smaller number breaks RT06. If no reply came, nobody knows
  of a no, and the record says NOT_CONFIRMED here too; another reason breaks RT26. An answer let
  out all the same breaks RT12 and RT38 if the right to search is gone, and RT38 alone if no
  reply came. The call has one decision id. A decision that was
  made before the last check was asked for, or that has ended when the reply is handed
  over, is no yes.

Every call of that route carries the calling program's own token, made out to the
permission service, in the header `Planeon-Workload-Token`, and beside it exactly one
of two: the statement who asked, in `Planeon-Asked-By`, or a person's token made out to
the permission service. With the statement goes the header `x-correlation-id`, a UUID in
small letters; a call without it gets 401. The same holds for a statement that reaches one of the
three routes of this page: without a good `x-correlation-id` it gets the same 401 without a body.
The checking service uses the statement. The form
of both is the trust plane's.

An index that is out of date is none of the three reasons: by itself it neither
withholds nor refuses at the last check.

### The record of what was withheld

- **RT06** What was withheld stands in evidence as a number and digests, in the closed
  form withheld-evidence, and never with a text.
- **RT26** The record has one true reason: PERMISSION_GONE; NOT_CONFIRMED, also for a
  reference whose digest does not fit; or SOURCE_WITHDRAWN_OR_NOT_KEPT.
- **RT31** No reply and no handover holds the record's id, its digest or the decision's
  id, and each record holds a random value of its own.
- **RT32** If the record cannot be written, the answer is withheld all the same, with
  the same ending, and the record waits unchanged in the writer's outbox until it is
  accepted or until the tenant's period for these records has ended.

| Member | What it holds |
|---|---|
| organizationId, operationId | the tenant from the proof of identity; the operation |
| stage | LAST_CHECK. SEARCH stands in the form for later: nobody counts what the permission leaves out before the search |
| reason | one of the three; an answer withheld for two reasons has two records |
| count | how many of the given passages were withheld for this reason |
| sourceDigests | the `documentVersion` of each document concerned, each once, in ascending order; at least one, at most `count` |
| time | when it was decided, UTC |
| producer | the service that wrote it, the one that makes the last check |
| randomValue | 32 random bytes as 64 small hex digits, new for each record |
| decisionId | the permission service's id of the one call; always there with PERMISSION_GONE, with the other two if a reply came that counts, else absent |

- If one answer needs two records, both name the same call. If a class was refused,
  `sourceDigests` names every document of that class among the given passages.
- **Every withheld passage stands in evidence.** RT06 breaks if a withheld answer has no record, if
  the records leave out a passage that was withheld for their reason, or if the counts of the records
  together are smaller than the number of those passages, also where `sourceDigests` is complete, as
  with two passages of one document. RT06 breaks also if the `count` of one record is greater than that
  number. A passage with two true reasons has to be counted for one of them, and may be counted for
  both. RT26 is for a reason that is not true:
  it is true for no given passage, or `sourceDigests` names a document that was not withheld for it.
  Then that is RT26 alone as far as the counts go: the `count` of this record is judged by its form
  alone (not smaller than the number of `sourceDigests`), and whether the records together count
  enough is not judged. Two records with the same reason break no rule by that, also if both count the
  same passage.
  If the evidence store is stopped and no record was written, that is RT32.
- A call that is refused as a whole is no "no": no row counts then, and the reason is
  NOT_CONFIRMED.
- A reply that counts as no reply leaves no `decisionId`; one in the record breaks RT06. A
  reply whose yes has ended, is too short (RT37) or was made before the last check was asked
  for (RT38) is a reply that counts, and its id stands in the record.
- The random value is there because all other members can be guessed: who had the
  record's digest could try the three reasons.
- The checking service writes the record. It alone sees all three reasons.

### How long an answer may go out

- **RT37** An answer is sent, for the first time or again, no later than
  `showForSeconds` after the request for its last check, by the delivering service's
  clock, and a sending that still runs then stops. The number is the smaller of 30 and
  the life of the yes in whole seconds, rounded down; of several lives the shortest. The
  life is `expiresAt` less `evaluatedAt`, both from the one reply of the permission
  service. With less than one second, or a yes that has ended when the reply is handed
  over, the answer is withheld and the record says NOT_CONFIRMED. At the bound the text
  is deleted wherever it was stored for delivery. An old text gets no new last check;
  the person asks again.
- **RT09** A stored answer is not asked again as long as its text is kept. After a crash
  the delivering service asks for the last check and delivers. It may read the passages again
  before that; it need not, for the last check asks for each of them. A new search that
  the platform starts by itself while the text is kept breaks RT09, and so does a second search
  under the same operation id, whoever starts it. A person may ask again at any time, under a
  new operation id. If the text is gone, the person asks again.

Why from the request: the permission is judged after the request was sent, so request
plus life never lies behind the end of the yes. Why `expiresAt` less `evaluatedAt`: both
times are the permission service's own, so no clock is held against another one.

An ANSWERED that arrives after its own bound is of no use, nor one with less than one
second left: the delivering service ends with NOT_ANSWERED and LAST_CHECK_UNAVAILABLE.
That holds for an answer that was not handed on yet. One that was handed on before keeps
its ending; only the new sending does not happen. A yes whose life is under one second
is another case: the checking service withholds it.
Who hands the text on hands on what is left, rounded down, and nothing if less than one
second is left. This binds the ending with which the delivering service ends the operation:
its `showForSeconds` is the number that was handed over, less the time since the request for
the last check, rounded down to whole seconds. Another number breaks RT37.
The number is no trace of anything withheld; it is for the services, and
a page does not show it.

**Said openly:**

- A source that is withdrawn enters no new answer from that moment. An answer that was
  already checked can still be shown for up to 30 seconds.
- How long a new policy needs to reach the permission service has no bound here. The 30
  seconds count from a change that the service knows of.
- A policy whose yes lives shorter than the check and the handover take gives no answer.
- The bound is for sending and storing. What stands on a person's screen by then is not
  taken back.

## Canonical JSON and the two digests

Canonical JSON is UTF-8 without a byte order mark; members are sorted by code point;
there are no blanks between signs and **no newline at the end**; characters outside
ASCII are written as themselves, not as `\u`; `"`, `\` and control characters are
written in the shortest way that JSON has. A digest is `sha256:` and 64 small hex digits
over these bytes.

- `outputDigest` is over the array of the answer's references, in their order. For
  NO_MATCH it is over `[]`, that is
  `sha256:4f53cda18c2baa0c0354bb5f9a3ecbe5ed12ab4d8e11ba873c2f11161202b945`.
- `requestDigest` is over
  `{"organizationId":…,"request":…,"subjectId":…}`: `request` is the whole closed
  request with its `schemaVersion`, `organizationId` the published stable id, and
  `subjectId` the person from the proof of identity.

## Where this page is silent

- Whether a request without the right form gets REQUEST_INVALID or the refusal for the
  permission, if both are true.
- The same reference twice in one request: it is allowed and gets two results. Whether
  `count` counts it once or twice is not said.
- Which of two true reasons a record names for one passage.
- How an answer's text names a passage, and how a reader finds the reference that belongs to a
  name in the text.
- Whether a first PASSAGE_SUPERSEDED may be the ending without a new search.
- How long a text is kept, the tenant's limit of RT16, the word setting and the floor of a
  generation: they are the search's own.
- The time that an answer takes. It may differ between the three reasons. The service that
  is built must hand over every withheld reply at one fixed time after the start of the last
  check. Four times then stand in this order: the checking service's own limit for its
  questions, the fixed time, the delivering service's patience, and the bound of RT37.
  One that is withheld because the caller's own time is too short begins no check and goes out
  at once.
- A series of tries. A later try is a new search and says the truth of that moment, so a user
  can guess what an earlier reason may have been. Withdrawn and forbidden stay alike in every
  try.
- The loss of a record if the outbox itself cannot be written. The answer is withheld then too.
- Who keeps the records and who may read them. `EvidenceRecord` stays as it is and does not
  hold them.
- How the delivering service learns that a bound has ended, and what a page shows for a task
  that ended FAILED.
- "A newer version" exists only for a source that is one document.
- The form of the row that asks for the search itself. In a vector that permission stands in
  the grants alone, as `SEARCH`, and never as a row in `calls`; it counts also where `calls`
  stands.

## Vectors, and how to write one

A file of vectors is one JSON object:

```json
{"schemaVersion": "harness.planeon.ai/retrieval-vectors/v1alpha1", "documents": [], "sequences": []}
```

One of the two lists is enough. Their forms stand in
`tests/fixtures/retrieval/sequence.schema.json`: a document is `$defs/document`, a sequence
the schema itself, and each step says in its `$comment` what it means. Every vector has an
`id` of its own, the `rule` that it is for, and `good`, true or false. A bad vector may name in
`also` further rules that its fault breaks by this page, in ascending order and without its own
`rule`.

```text
python scripts/check_retrieval.py [--all] VECTORS.json
```

The checker names every rule that a vector breaks. A good vector is right if it breaks none;
a bad one if its own rule is among the broken ones, for one fault often breaks two. The last
line counts the vectors, names the rules of those that are not right, and says how many further
rules the bad ones broke. It also tells, by their numbers, the rules in `also` that it did not
find, and those that it found beyond `rule` and `also`. Neither makes a vector wrong. Exit code
0: all are right; 1: one is not; 3: the file cannot be taken
whole or holds no vector, and nothing was judged.

**A document** is one JSON value with its `form`: a schema's name without `.schema.json`, or one
of two more:

- `citation`: `{"expected": reference, "cited": reference}`, judged by RT22;
- `word-count`: `{"telling": 4, "matched": 2, "floor": {"numerator": 1, "denominator": 2}, "found": true}`,
  judged by RT29: found is right exactly if `matched` is at least 1 and
  `matched * denominator >= telling * numerator`.

Beside a `retrieve-answer`, `given` may name tenant, person and request; only then is
`requestDigest` judged.

**A sequence** is the story of one tenant. Times are milliseconds from 2030-01-01T00:00:00Z, by one
clock, and never go back. `organizationId`, `checks` and `delivers` are stable ids, `stableId` in
`schemas/v1alpha1/composition/common.schema.json`. A few things that the steps take for granted:

- `passages` lists every passage that a step names, with its true text and digest. A reference to a
  place that is not listed cannot be judged, but for a source or a version that was never accepted.
- Nobody may do anything before a `grant`: `SEARCH`, a source by its id, or a class by its name. A
  source that has a class needs both grants to be shown; the search asks the class, `passages:resolve`
  the source's id, the last check both.
- The checker does not search. `matches` names the passages that hold a telling word, with `matched`,
  the number of different telling words in it, and `closeness`, the length of the stretch, also those that
  may not be shown.
- An accept without `attributes` tells nothing of them and breaks no rule. Where `attributes` stands, it
  has exactly the four members; one that is missing or one more breaks RT19.
- A source without `class` is a class of its own. Its name in `calls` is the source's id, in the member
  `class`; the row for the class has no member `source` all the same. One grant, to the source's id,
  serves for both. So a later version without `class` breaks RT19 if an earlier one of its source had one, and
  one with a `class` if an earlier one had none.
- `calls` tells the question to the permission service and its reply; the reply then counts and not the
  grants. Without `calls` nothing is told of the question, and the grants count.
- `route` holds the method and the path with one blank between them, as in
  `POST /trust/v1/policy:decideList`.
- A request that breaks its own form, such as a question that is too long, is bad as a document. In a
  sequence the answer to it is judged: refused with REQUEST_INVALID, the `search` breaks no rule, and the
  sequence is good; answered with passages or with NO_MATCH, it breaks the rule that the request breaks,
  here RT28. A right request that is refused with REQUEST_INVALID breaks RT28.
  So it is with `resolve` and `check`: REQUEST_INVALID is the answer to a request without its form, and at
  the last check any other answer to it, a withheld ending too, breaks the rule that the request breaks.
  For the delivering service that refusal is no ending and so counts as no reply (RT35).
- `records`, `status` and `raw` are judged only where they stand.
- `model` tells what the model was given and what its answer names, both by the passages' names: `given`
  is the search's answer from its first passage on, left out only from the end; `names` holds some of
  them, each once, in the order in which the answer first names them. `[]` says that it names none, null
  that its names cannot be read or that one belongs to no given passage. The step stands after a search
  that found something and before the last check, and only if the model gave a whole reply: one that was
  cut off, or that cannot be read as a reply, is none. A step that cannot be so breaks no rule,
  but ends with exit code 3: `given` in another
  order or with a gap, a name that was not given, a step at another place. Without the step nothing is told
  of the model: then the request for the last check is not held against the given passages, the references
  of the ANSWERED that ends the operation are judged only by whether each was checked and stands there
  once, and after a search that found something neither NO_MATCH nor ANSWER_SOURCES_UNREADABLE can end
  the operation, for both rest on what the answer names.
- The events are read all the time while the part `EVENTS` runs.
- A step that no system could show, such as a reply of a stopped part, ends with exit code 3.

No step and no form holds a header of a call. So what this page says of tokens, of the statement
and of `x-correlation-id` has no rule number and no vector; the tests of the services show it.

**Which rule a fault breaks**, where it is not plain from the rule itself:

| Fault | Rules |
|---|---|
| a member that is in no form, a word outside its list, null | RT01, and RT10 inside a reference |
| such a member in a request, whose name speaks of tenant, organization, subject, user or person | RT11 too |
| in a retrieve-request, of term, concept, class, ontology or mapping | RT27 too |
| in an answer, of latest or newer; of count, total, withheld or hidden; of source | RT18; RT05; RT23 too |
| any such member in a NO_MATCH | RT07 too |
| in an ending or an answer, of record, decision or randomValue | RT31 too |
| in an ending, `requestDigest`; stage, count or withheld | RT20; RT24 and RT30 too |
| in a refusal, `passages` | RT02 too |
| a member of withheld-evidence that is missing or has not its form | RT06, for `randomValue` RT31 too, for `reason` RT26 too: it is one word out of the three |
| a wrong `retryable` | RT36, for a withheld ending RT25 too |
| a later version of a source with another class or other attributes, or without `class` where an earlier one had it, or with it where an earlier one had none | RT19 |
| an ending after a search that was refused with REQUEST_INVALID | RT24 |
| a passage shown that the caller may not see | RT05 and RT12 |
| a search or a check that the platform starts by itself: after "withheld"; after a second PASSAGE_SUPERSEDED; else | RT34; RT14; RT09 |
| an answer let out by the last check that was to be withheld | the rule of its reason: RT12 and RT38 (permission gone), RT17 (withdrawn), RT13 (not kept), RT37 (the yes too short), and RT32 if the evidence store was stopped |
| passages shown, or an answer let out, on a reply for another person, organization or question, with a row missing, twice or not asked for, or with an obligation taken as a yes | RT19 |
| an answer let out by the last check though no reply came | RT38 |
| a value outside the form or the bounds of its schema, where no other row and no rule names it: `topK` outside 1 to 16, a request with no reference or with more than 16, another `schemaVersion` | RT01 |
| a text sent without a last check, or after one that did not end with ANSWERED | RT37; after no reply RT35 too, after PASSAGE_SUPERSEDED RT14 too, after "withheld" with the evidence store stopped RT32 too |
| an ANSWERED of the checking service whose references are not those of the request for the last check | RT24 |
| where `model` stands, a request for the last check that has not exactly the references of the given passages, in their order: one less, one more or one twice | RT24 |
| an operation that ends with ANSWERED and a reference that was not checked or stands there twice, or, where `model` stands, with other references than those of the named passages in their order | RT24 |
| an operation that ends with another word than NO_MATCH where `names` is `[]`, or than ANSWER_SOURCES_UNREADABLE where it is null; with NO_MATCH, ANSWER_SOURCES_UNREADABLE, MODEL_UNAVAILABLE or BUDGET_EXHAUSTED where it holds a name; with any other reason where it holds a name and no last check was asked for; with NO_MATCH or ANSWER_SOURCES_UNREADABLE after a search that found something, where no `model` stands; a text that is sent where `names` is `[]` or null | RT24 |
| an operation that ends with ANSWERED without a last check; after a last check to which the checking service gave no reply; after "withheld"; after PASSAGE_SUPERSEDED | RT38; RT35; RT34; RT14 |
| an operation that ends with WITHHELD_AT_LAST_CHECK though no last check was asked for | RT35, and RT24 too where `names` holds a name |
| an operation that ends with another word than ANSWERED though the last check let the answer out, `names` does not stand as `[]` or null, and at least one second is left; after that, with another word than LAST_CHECK_UNAVAILABLE | RT37 |
| passages shown though no reply came to the search's own question (`reply` null in `calls`) | RT19; if the permission service is stopped, RT04 and RT12 too |
| PASSAGE_SUPERSEDED at the last check, or SUPERSEDED for a passage that is read again, before the swap | RT15 |

Where `names` stands as `[]` or null, the three rows on an operation that ends with ANSWERED, with
WITHHELD_AT_LAST_CHECK or with another word than ANSWERED do not count for its ending: a wrong ending
is RT24 alone there, and the right one is right at any time, also after the bound. An operation that
is ended twice with different endings breaks RT34 too, also where `names` is `[]`.

A missing member breaks RT01, but for these: `question` RT28; `retryable` RT36 and, in an ending,
RT24, in a withheld one RT25 too; `ending`, `reason`, `references` and `showForSeconds` of an
ending RT24; `indexedThrough` and `newerVersionAccepted` RT18; `outputDigest` RT08;
`requestDigest` RT20; `passages` RT02; a member inside a reference RT10; one of a record RT06,
`randomValue` RT31 too, `reason` RT26 too.

## What this does not show

That a search exists or keeps these rules; that it finds the right passage; that a cited passage
supports a sentence; that the rules are complete; that the vectors here are independent, since their
writer wrote the checker too (a second set, by an author who knew only an earlier state of this page
and the schemas, is named by its digests and counts in `tests/fixtures/retrieval/outside-set.json`,
with the rules that its two files cover together, not which of them have a good and a bad vector there); that a random value is
random; that a store keeps a record from anybody; speed, capacity, runtime or tenant acceptance.
