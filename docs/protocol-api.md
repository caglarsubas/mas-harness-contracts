# Protocol gateway API, v1alpha1

This is a source contract. It claims no running gateway, gives no authority to any call, selects no transport and no
broker, and copies no text of a protocol specification. The documents:

- openapi/protocol.openapi.json: eight routes;
- schemas/v1alpha1/protocol/: the closed documents, the error, and the shared definitions;
- schemas/v1alpha1/events/protocol-cloud-event.schema.json and asyncapi/protocol-events.asyncapi.json: seven events;
- tests/fixtures/protocol/: vectors, and the closed form of a sequence;
- scripts/check_protocol.py: reads the vectors. Standard library only.

A rule has a number, P01 and up. A schema or the OpenAPI document holds what one document can show of it ("$comment"
or "x-rule" is the number). The checker holds what takes more than one document. It names a schema's rule too when a
document has the right form and does not fit what happened.

## Routes

| Number | Route | What it does | Success |
|---|---|---|---|
| 1 | POST /protocol/v1/endpoints | registers an endpoint or a new version of it | 201 |
| 2 | GET /protocol/v1/endpoints/{endpointId} | the newest version, with activeVersion | 200 |
| 3 | POST /protocol/v1/endpoints/{endpointId}:validate | starts a validation; read the result by route 2 | 202 |
| 4 | POST /protocol/v1/endpoints/{endpointId}:activate | makes one verified version the active one | 200 |
| 5 | GET /protocol/v1/endpoints/{endpointId}/capabilities | the frozen manifest of the active version, whole | 200 |
| 6 | POST /protocol/v1/capabilities/{capabilityId}:invoke | one call; holds until it has ended or rests | 200, 202 |
| 7 | POST /protocol/v1/invocations/{invocationId}:cancel | asks for a cancel; it has no body | 200, 202 |
| 8 | GET /protocol/v1/invocations/{invocationId} | the record, never the output | 200 |

There is no route for the platform's own offer to outsiders, and none that disables an endpoint: the registry does
it. HEAD on these routes answers 405 with the route's methods in Allow and no body.

## The order of the checks

1. The identity (401).
2. The form of the headers and the body. 400 MALFORMED_JSON is only for bytes that are not strict JSON. Every other
   fault of form, of a header, the length, the depth and the arguments among them, is 422 INVALID_REQUEST. Only
   openapi and asyncapi have a code of their own (P15).
3. The target: 404 (P02). For routes 3 and 4 the version named is part of the target. Then the role (403 FORBIDDEN):
   the 403 never tells that something exists elsewhere.
4. The key and the invocationId, against the store: a replay is answered here (P08, P12), a clash refused (P09,
   P10).
5. State (409 ENDPOINT_NOT_ACTIVE for a call and for route 5, STATE_CONFLICT for routes 1, 3 and 4), manifest (409
   CAPABILITY_CHANGED, P20, P21), allowedCapabilities and the input schema (P20), side effect, deadline, capacity,
   policy and, for a call, the caller's limits (P83), in any order. If more than one refusal fits, any one of them
   is right. A record is stored only when all have passed.

A replay is therefore answered from the store also when the endpoint has moved on, the deadline has passed or the
gateway is full.

## A second POST of route 6 with the same key while the first call runs

It is answered at once: 202 and the record as it stood when the replay came, without the output. Nothing is sent,
and the second request is not held until the call ends. The first request is still answered as if there had been no
second one. If the call has ended or is at rest, the replay gets 200 and the record. If the second request comes
before a record is stored, it waits for the first one's admission and no longer, also when its body differs. If the
first is admitted, the second gets the record as first stored, with 202. If the first is refused, the second is
judged as a first request. The caller who wants the outcome reads route 8. The output is only in the first answer;
whoever lost it asks again with a new invocationId and a new key, which is safe because version 1 admits only calls
without a side effect.

What the checker cannot tell: whether and when a request was refused, if it was answered 500 before its effect was
stored, if its caller hung up, or if it has no answer although the gateway restarted or an earlier request had its
key; and a refusal may be seen later than it was made. The checker therefore lets the next request with the same key
pass such a request, and takes it as refused from then on. Its silence there is no rule: P08 holds, and the next
request waits until the first one is admitted or refused.

## Choices of form

- Arguments and output travel as JSON text (argumentsJson, outputJson). So no member is open, and inputDigest and
  outputDigest are over exact bytes, those of the UTF-8 text.
- keyMapping of a secret reference is a list of {key, as}, not an open map.
- A registration names the manifest by its digest; the bytes come from the registry. Route 5 gives them back.
- Arguments are not stored. A call that was not sent before a restart can therefore not be sent after it (P39).
- The border of an unknown outcome is the stored RUNNING, not the first byte: after a restart nobody can tell
  whether the byte went out (P29).
- An answer of the far side that was not stored before a restart is lost, and the outcome is unknown.
- INPUT_REQUIRED and AUTH_REQUIRED raise no event: the caller holds the first answer already.
- capability.changed is raised for DISABLED and REVOKED once, for the version that was ACTIVE or DEGRADED, and not
  at all if there was none. A replaced version goes to DECLARED without an event (P19). DEGRADED to ACTIVE raises
  endpoint.verified.
- A sequence holds the policy service's answer as the gateway took it: ALLOW, DENY or none. So the checker cannot
  tell whether an ALLOW with obligations or an unknown outcome was rightly taken as DENY (P05). Its silence there is
  no rule; the gateway's own tests show it.
- A sequence holds the caller's limits as the gateway took them, governance's status if it gave none, or null for no
  answer. A version of an endpoint may name its protocol, at the start of the sequence or in its registration. P83
  is judged by the version that takes the call. A version without a protocol is not judged, and the checker's
  silence about the limits there is no rule. With a policy step of DENY or UNAVAILABLE it does not judge which of
  403 and 503 was given. Without a policy step it judges the code by the limits step, if there is one. If one request
  has several limits steps, the last one counts; for a2a, limits that refuse the hand-over stay, whatever comes after
  them.
- The checker knows two reasons for a 503 of an invoke: the policy service (P05) and the limits (P83). A 503 of
  another route it takes as it is.
- A sequence holds the registry's word at the moment the gateway has it. When the order was given does not show
  (P80).
- A read by an Alpha 2 agent loop is an evidence reference and no step of the loop's trace. So the record gives the
  capability, the manifest digest and the output digest, and names no sandbox profile (P68).
- A version's validation that hangs has no bound in version 1.
- The start of a sequence must be one that can be: active is the version that is ACTIVE or DEGRADED, an endpoint has
  at most one, no version stands twice, and DISABLED or REVOKED is the state of all its versions or of none. A RESULT
  or RESULT_INVALID names its size, and a CANCEL an attempt that was stored. The checker refuses anything else as no
  sequence.

## What the checker does not judge

A refusal needs its cause in the sequence: at the arrival, at the answer or between them. Without one the checker
refuses it. It is silent in the places that the section above names and in these. None of these silences is a rule.
The list holds the silences that are known. It may not be complete: that the checker accepts a sequence shows only that
it found no broken rule.

- 401 and 403 FORBIDDEN: a sequence shows no identity and no role.
- 400 and 422 INVALID_REQUEST of a first request: a sequence shows neither the form of its body nor whether the
  arguments fit the input schema (P20). 422 UNSUPPORTED_PROTOCOL of a registration that names no protocol.
- allowedCapabilities: a sequence has no place for the list. Each capability of a manifest counts as allowed there,
  so a 403 for this reason cannot be shown.
- A stored change without any step of the policy service, on routes 1, 3, 4 and 6 alike: a sequence need not show that
  the service was asked. 403 POLICY_DENIED without any such step on routes 1, 3 and 4, and any 403 POLICY_DENIED on
  routes 2, 5, 7 and 8. A step that comes after the change is stored, or on routes 1, 3 and 4 after that 403, is no
  silence: it breaks P05. On route 6 the 403 may come from the caller's limits, so a step after it is not judged.
- What route 5 shows, and Retry-After on a 429: a sequence has no place for them. The API document holds the
  header's form (P59).
- A version that stands at the start of a sequence and is not active: whether it was active before is not shown. So
  404 and a 409 both pass for a capability that only such a version has, and so does STATE_CONFLICT for an
  activation that it may forbid (P22).
- Why a call that was never RUNNING failed: a sequence has no step for an address, an identity, a revision or a
  connection that the gateway refused or did not get. If the version was withdrawn too, it does not judge which of
  the two came first, nor, within 1,000 ms after a cancel, whether such a failure came before the cancel.
- That the gateway lets go of a connection (P38).
- An answer of the far side that comes after its attempt was lost, or that names an attempt before the newest one: a
  sequence does not tell how it came, and no rule says that none can come. The checker takes it like any other. After
  the gateway closed the stream as its CANCEL none is taken (P74).
- A record of a call, or the state DISABLED of an endpoint, that is stored once more as it stands and without an event:
  nothing changes, and it passes.
- P14: it tries two readings of a whole sequence, one that forgets at once after 24 hours and one that never
  forgets. One that forgets some keys and keeps others may be refused wrongly. So may the answer to a request from
  before the 24 hours were over, if it shows the old call after both the key and the invocationId were used anew.
- Whether a request counted, where the sequence does not show it: it was answered 500 before its effect was stored, or
  its caller hung up, or it has no answer although the gateway restarted or an earlier request had its key. The
  checker tries each reading of each such request by itself, and each request that a stored record may belong to. A
  cancel of these kinds that changes nothing (P43) may have been admitted, and then its key is taken, or refused. It
  refuses a sequence only if no reading fits, and names the rules that the first one breaks. A request without an
  answer in any other place counts: end a sequence after the answers. After 4,096 readings without a fit the checker
  stops and says READINGS: the sequence is not judged. Shorter sequences help.
- How long an answer takes, and whether one comes at all: a replay that is held (P12), a first answer long after the
  end (P77) and a request that nobody answers pass.
- The aggregateVersion, the detail and the correlation of an endpoint's event: a sequence does not hold the first
  two, and it does not compare the third (P04). Nor does it judge the first number of an endpoint's events that it
  sees (P64): the sequence does not tell how many came before.
- Numbers: a whole number that is written as 1.0 is an integer for JSON Schema; the checker refuses it. The
  maxLength of outputJson counts characters, P54 counts bytes: P54 decides.
- A whole number that is too large for a double, and half of a surrogate pair written as an escape: P53 does not
  name them. The checker takes some and refuses others.

## Numbers that are this contract's own

Four numbers come from no other document: 256 capabilities in a manifest (P57), 1 MiB for a manifest (P53), 24 hours
for a record and a key (P14), and 1,000 ms. The 1,000 ms bound nine things: the end of a call after its deadline
(P38), its end or its rest after the answer that gives it (P29), its end after a restart (P39), after its cause if
RUNNING was never stored (P23), after the word REVOKED (P82), after a withdrawal once nothing is out (P82) and after
the gateway closed the stream as its CANCEL (P74); the end of a validation after a restart (P79); and the state
DISABLED or REVOKED after the registry's word (P80). A bound that was over while the gateway ran was missed, and no
later answer and no later restart takes that back. That the gateway ran is shown by what only it does: it stores,
sends or answers. All limits are bounds of form, no promise of speed or capacity.

## States and events of a call

Three words for the states of a call. Open: ACCEPTED, NEGOTIATING, RUNNING. At rest: INPUT_REQUIRED, AUTH_REQUIRED.
Ended: SUCCEEDED, CANCELLED, TIMED_OUT, FAILED, OUTCOME_UNKNOWN.

| State | remoteExecution | Event when it is stored |
|---|---|---|
| ACCEPTED, NEGOTIATING | NOT_SENT | none |
| RUNNING | POSSIBLE | protocol.invocation.started.v1, for the first attempt only |
| INPUT_REQUIRED, AUTH_REQUIRED | ANSWERED | none |
| SUCCEEDED | ANSWERED | protocol.invocation.completed.v1 |
| FAILED, TIMED_OUT, CANCELLED | NOT_SENT or ANSWERED | protocol.invocation.failed.v1, from an open state or from rest |
| OUTCOME_UNKNOWN | POSSIBLE | protocol.invocation.outcome_unknown.v1 |

The other three: protocol.endpoint.verified.v1, protocol.endpoint.degraded.v1, protocol.capability.changed.v1.

## The rules

### Tenant, caller, admission

- P01. No member of a request names the organization. It comes from the workload identity and from nowhere else.
- P02. What belongs to another organization is answered exactly as what does not exist: 404 NOT_FOUND. Only
  UNAUTHENTICATED, MALFORMED_JSON and INVALID_REQUEST may come before that answer. FORBIDDEN may not. A version that
  route 3 or 4 names and that does not exist is an unknown target too. An endpointId is unique within its
  organization only: to register one that another organization has is an ordinary registration, and route 1 has no
  404.
- P03. X-Harness-Correlation is required on every POST and is a version 4 UUID.
- P04. The correlation of the request that opened the call stands unchanged in its record and in each of its events.
  An event that no request caused carries a new version 4 UUID, made by the gateway.
- P05. Nothing is stored for a new call, a new endpoint version, a validation or an activation before the policy
  service has said ALLOW. Every answer of the service that is not a plain ALLOW counts as DENY, also an ALLOW with
  obligations and an outcome that the gateway does not know. DENY is answered 403 POLICY_DENIED, and not before it has
  come; no answer from the service 503 DEPENDENCY_UNAVAILABLE.
- P83. Nothing is stored for a new call before governance has given the caller's current limits and they allow the
  call. They are read anew for each new call, and no earlier answer is used again. Once the call's record is stored,
  no limits are read for the same key, so a replay (P08) reads none; a second request that waits while the first
  runs may have read them before. A call to an endpoint of the protocol a2a hands a task on and needs a
  delegationDepth of 1 or more. A call to an mcp endpoint counts as no hand-over; what its server does behind the
  tool, the protocol does not tell. Each of the four autonomy levels allows a call without a side effect, and
  version 1 admits no other (P34). Limits too low: 403 POLICY_DENIED. Everything that is not a whole record with a
  known level is no record: governance's 404, its 409 (no level is allowed, or a required control has fallen), its
  503 (a maximum is missing), and no answer. Then 503 DEPENDENCY_UNAVAILABLE; no level is ever assumed. The record's
  maximumRisk binds side effects only, so version 1 does not look at it. A limit that is lowered later does not end
  a call that is stored. The route, and what "current" means in time, belong to governance's contract; until that
  route exists, no call goes out.
- P06. Version 1 has no signed admission envelope. No header and no member carries one, and none may be added in
  silence.

### Key and the caller's own id

- P07. Idempotency-Key is required on every POST: 16 to 128 visible ASCII characters. Only its SHA-256 is stored.
- P08. A replay is a request with the organization, key, route, target and body bytes of one whose record is stored.
  It sends nothing and changes nothing: one request stands for one call, one cancel, one version, one validation or
  one activation, and a further one needs a request of its own. It is answered with the stored record, never with an
  error of the steps after the third in the order of the checks, also when the endpoint has changed since. 400,
  INVALID_REQUEST, 401, 403 FORBIDDEN and 404 come before it. While the first request with a key is neither admitted
  nor refused, a further one with that key waits, also when its route, target or body differs. Several wait in the
  order of their arrival. When one is admitted, those that wait are replays or clashes (P09). When it is refused,
  the next is judged as a first request, and the others wait for that one. None waits longer than that. A caller
  that hangs up changes nothing: its request is still admitted or refused, and the next one waits for that. After a
  restart a request of which nothing is stored, neither a record nor, for a cancel that changes nothing, its key
  (P14), was never made: its key is free, and the next is judged as a first.
- P09. The same key with another route, target or body than those of the stored record is refused: 409
  IDEMPOTENCY_CONFLICT. The correlation is not compared. If no record is stored yet, P08 decides.
- P10. A new key with an invocationId that is already stored is refused: 409 IDEMPOTENCY_CONFLICT.
- P11. The output is given once, in the first answer to the invoke. No replay, no cancel and no read shows it.
- P12. A replay is answered at once and is never held. A replay of an invoke gets the record as it stood when the
  replay came (or as first stored, if there was none yet): 202 for an open call, 200 for one at rest or ended. A
  replay on another POST route gets that route's success status; for a cancel, P43 decides.
- P13. A request refused with an HTTP error leaves no record, and its key and its invocationId stay free. 500 is the
  exception.
- P14. The record of a call and the key of its invoke are kept for at least 24 hours after the end state, a key of
  routes 1, 3, 4 and 7 for at least 24 hours after its effect was stored, or, if a cancel changes nothing, after it
  was admitted. After that the gateway may still know them or not; both are right. A caller never uses a key or an
  invocationId again for something else.

### Endpoint and capability

- P15. The protocol and its revision are one of three pairs: mcp 2026-07-28, mcp 2025-11-25, a2a 1.0. openapi and
  asyncapi are known names that version 1 refuses with 422 UNSUPPORTED_PROTOCOL.
- P16. A registration carries a reference to a secret, never a value. No answer gives the reference back, only
  credentialBound.
- P17. An endpoint address is https, with a host name, an optional port and a plain path. User, query, fragment,
  percent signs and IPv6 literals are refused.
- P18. Every document is closed: each member is named, all are required, an unknown one is refused.
- P19. A change is a new version, one higher than the last. The version that takes calls stays until another is
  activated. The switch is one transaction: the new version becomes ACTIVE, and the replaced one, ACTIVE or
  DEGRADED, goes to DECLARED without an event of its own. Going back means to validate and to activate it anew.
- P20. A call names the manifest digest that it was written against. If the active one differs: 409
  CAPABILITY_CHANGED. The same answer, whatever digest the call names, if the active manifest does not hold the
  capability. A capability that no endpoint ever activated is unknown: 404. One that the active manifest holds and
  allowedCapabilities does not name is refused: 403 POLICY_DENIED; a name in that list that the manifest does not
  hold has no effect. Arguments that do not fit the capability's input schema are refused before a record is stored:
  422 INVALID_REQUEST.
- P21. An activation names one version and its manifest digest. Both must match the version that becomes ACTIVE.
  Another manifest digest: 409 CAPABILITY_CHANGED.
- P22. A capability stands once in a manifest. It belongs to one endpoint of the organization: the first that
  activates a version whose manifest holds it. It stays there for good, also after REVOKED, so a call that was
  written for one server never lands on another one. allowedCapabilities plays no part in this. Another endpoint may
  register and validate a version with it, but not activate it (P36).
- P36. A version goes from DECLARED to VALIDATING, then to VERIFIED or INCOMPATIBLE; both may be validated again;
  VERIFIED to ACTIVE; ACTIVE to and from DEGRADED; back to DECLARED when it is replaced (P19) or released (P80); any
  state but REVOKED to DISABLED or REVOKED. REVOKED is final. A DISABLED or REVOKED endpoint takes no new version. Until
  DISABLED or REVOKED is stored, the state before it decides over register, validate and activate; a version that is
  stored in that time gets the word's state with the others (P80). A register, validate or activate that the state does
  not allow is refused with 409 STATE_CONFLICT. So is, in the transaction of the switch, the activation of a version
  with a capability that belongs to another endpoint (P22). Nothing else is.
- P37. Only an ACTIVE endpoint takes a new call, and none is admitted after the registry's word DISABLED or REVOKED
  (P80), also before that state is stored. Route 5 needs an ACTIVE or a DEGRADED version. Otherwise: 409
  ENDPOINT_NOT_ACTIVE.
- P69. The reason of an endpoint fits its state: none while DECLARED, VALIDATING, VERIFIED or ACTIVE; HEALTH_LOST
  for DEGRADED; the registry's for DISABLED and REVOKED; the finding's for INCOMPATIBLE, or GATEWAY_RESTARTED (P79).
- P79. A validation ends as what it found: VERIFIED without a finding, else INCOMPATIBLE with that finding. An
  endpoint that cannot be reached is a finding: ENDPOINT_UNREACHABLE. A validation that a restart cut off ends
  INCOMPATIBLE, GATEWAY_RESTARTED, at most 1,000 ms after the restart, also if something was found and not stored,
  unless DISABLED or REVOKED is stored for it within that time (P80).
- P80. Only the registry disables, revokes and releases; the gateway does none of them by itself. Its word is for
  the whole endpoint, in one transaction: every version that is not REVOKED becomes DISABLED or REVOKED; a release
  brings every DISABLED version to DECLARED. A release does not take back a DISABLED that is not stored yet: that is
  stored first, with its event. A REVOKED does take its place. A DISABLED does not take back a REVOKED that is not
  stored yet, also if a RELEASED came between them; it changes nothing. There is one event, for the version that was
  ACTIVE or DEGRADED just before, and none if there was none. The word counts from the moment the gateway has it,
  here and in P82, not from the moment the order was given. The state DISABLED or REVOKED is stored at most 1,000 ms
  after the word, or after the restart if the gateway was down. If a second word comes before the first is stored,
  the 1,000 ms count from the first. How long an order takes to reach the gateway belongs to the registry's
  contract; this contract sets no bound for it.
- P81. ACTIVE becomes DEGRADED only after the health was lost, and ACTIVE again only after it was restored. A
  version that is activated starts with its health good; for DEGRADED it needs a loss that comes after that.

### States of a call

- P23. FAILED: RUNNING was never stored (NOT_SENT), or the far side has answered (ANSWERED). The reason belongs to
  that one of the two. ENDPOINT_UNREACHABLE: the gateway gave up making the connection. How often it tries before
  that is its own choice; at the deadline the end is TIMED_OUT. An end for which RUNNING was never stored, in
  whatever state, is stored at most 1,000 ms after its cause.
- P24. TIMED_OUT: RUNNING was never stored (NOT_SENT) and nobody had asked for a cancel, or the far side has
  answered with a request for input (ANSWERED). The reason is always DEADLINE_EXCEEDED.
- P25. CANCELLED: RUNNING was never stored (NOT_SENT), or the far side has answered (ANSWERED). The reason is
  CANCELLED_BY_CALLER.
- P26. OUTCOME_UNKNOWN: RUNNING was stored and no answer of the far side was taken, and only then. The reason is
  GATEWAY_RESTARTED, ENDPOINT_WITHDRAWN, CONNECTION_LOST, CANCEL_NOT_CONFIRMED or DEADLINE_EXCEEDED; P74 says which.
- P27. SUCCEEDED: the far side has answered, there is no reason, and the record holds the output's digest. No other
  state holds one.
- P28. ACCEPTED and NEGOTIATING: NOT_SENT, no attempt. RUNNING: POSSIBLE, one attempt or more. INPUT_REQUIRED and
  AUTH_REQUIRED: ANSWERED. None of them has a reason.
- P29. remoteExecution and the outcome tell what happened. NOT_SENT: RUNNING was never stored. POSSIBLE: RUNNING was
  stored, and no final answer and no request for input was taken; it never goes back to NOT_SENT, also if no byte went
  out. ANSWERED: a final answer (P42) or a request for input was taken. While RUNNING: a result gives SUCCEEDED; one
  that does not fit the output schema FAILED, OUTPUT_INVALID, but a part that cannot be translated (P50) goes first
  and a too large output (P54) second; an error of the far side FAILED, REMOTE_ERROR; an answer that belongs to the
  call and breaks the protocol FAILED, REMOTE_PROTOCOL_ERROR, both also with a part that cannot be translated; a
  confirmed cancel that nobody asked for FAILED, REMOTE_CANCELLED. A progress message and bytes that belong to no call
  change nothing. What is a result, an error or a request for input is told by the protocol's map, not by the outer
  form of the message. What an answer gives, an end or a rest, is stored at most 1,000 ms after the answer was taken.
  A final answer that is taken within that time, before the rest is stored, takes the place of the rest. A request for
  input that the deadline overtakes gives no rest any more: P38 bounds the end. If the gateway went down within these
  1,000 ms, P39 goes first; if another bound ends earlier, that one holds.
- P30. RUNNING with POSSIBLE and the number of the attempt is stored before the first byte of that attempt is sent.
- P31. An end state never changes, in no member.
- P32. The states follow in order: ACCEPTED, NEGOTIATING, RUNNING, then an end or a rest. From ACCEPTED and
  NEGOTIATING also FAILED, TIMED_OUT or CANCELLED. None is skipped.
- P33. At most four attempts.
- P34. A capability whose sideEffect is not NONE is refused in version 1: 422 SIDE_EFFECT_NOT_ADMITTED.
- P35. INPUT_REQUIRED and AUTH_REQUIRED are rest states: version 1 has no route that sends the input. They end only
  as CANCELLED, by a cancel that was asked for and confirmed, or as TIMED_OUT. Whatever else arrives at rest, a
  result or an error too, is dropped and changes nothing. So TIMED_OUT after a rest does not say that nothing more
  happened on the far side.
- P38. Nothing is sent at the deadline or after it, no CANCEL either, and an answer that arrives then is not taken.
  The end of a call that is open or at rest is stored at the deadline or at most 1,000 ms after it, no other change
  is. What was taken before the deadline still gives its end. A request for input that was not stored by then:
  TIMED_OUT, ANSWERED, DEADLINE_EXCEEDED, and NO_ANSWER if a cancel request came too and was not stored either. A
  cancel request that came before the deadline and was not stored by then, unless the gateway restarted in between
  (P08): a RUNNING call of which no answer was taken ends as OUTCOME_UNKNOWN with the reason that P74 gives, and
  NO_ANSWER, a call at rest as TIMED_OUT and NO_ANSWER, and one for which RUNNING was never stored as CANCELLED. An
  end of a call that was RUNNING, stored at the deadline or after it, tells NO_ANSWER if a cancel came before the
  deadline and the far side said nothing to it, also if the request was not stored. If such an end is stored before
  the deadline and the request was not, NO_ANSWER and NOT_REQUESTED are both right. If the gateway was down, the
  1,000 ms count from its restart, and for an open call P39 goes first. To let go of a connection at the deadline,
  after a withdrawal or after an end is not a CANCEL, whatever the protocol makes of it.
- P39. After a restart no call is sent again, open or at rest. RUNNING ends as OUTCOME_UNKNOWN, ACCEPTED and
  NEGOTIATING as FAILED and NOT_SENT, all with GATEWAY_RESTARTED and at most 1,000 ms after the restart. For an open
  call this goes before every other end, also if the version was withdrawn or a cancel was asked for before the
  restart. A call at rest stays as it is.
- P68. The record has no sandbox profile digest, not even an empty one.
- P70. endedAt is set in an end state and only there.
- P71. An answer holds an output only with SUCCEEDED.
- P72. attempts is the number of attempts stored: each time RUNNING is stored for a new attempt it rises by one, and
  never otherwise. It may be one more than the sendings.
- P74. The reason is what happened. For OUTCOME_UNKNOWN it is the first of these that holds. The gateway restarted:
  GATEWAY_RESTARTED. The version was withdrawn before the deadline (P82): ENDPOINT_WITHDRAWN. The newest attempt was
  lost before the deadline: CONNECTION_LOST. A cancel was asked for before the deadline and not confirmed, and the
  deadline came, or the gateway closed the stream as its CANCEL: CANCEL_NOT_CONFIRMED. The deadline came:
  DEADLINE_EXCEEDED. An attempt is lost when the connection breaks without the gateway's doing. Once the gateway has
  closed the stream as its CANCEL, no answer can come and none is taken. A RUNNING call of which no request for input
  was taken then ends at most 1,000 ms after the closing, with NO_ANSWER, and not only at the deadline. A request for
  input that was taken before the closing still gives its rest (P29); no confirmed cancel can follow, so that rest
  ends as TIMED_OUT (P35). A RUNNING call whose newest attempt was lost may stay open until its deadline, also if no
  further attempt follows, unless its version was withdrawn (P82). A CANCEL goes out by closing only while a stream is
  open, and it names the newest attempt, whose stream that is. It counts as open from the moment the newest attempt is
  sent, also before the far side begins to answer, until that attempt is lost or a final answer (P42) was taken. So
  there is none for an attempt that is stored and not sent, for a call at rest whose attempt was lost, and for an
  attempt sent before a restart.
- P75. The next attempt is stored and sent only after the last one was sent and lost, never after an answer, never
  after a CANCEL was sent, and no CALL goes out after a CANCEL went out, also not the first; never after a cancel
  was asked for and stored unless the attempt was stored before it (P40), and never after the version was withdrawn
  (P82). If the connection is lost after RUNNING was stored and before the first byte, there is no further attempt.
- P82. RUNNING is stored for an attempt and a CALL is sent only while the version that admitted the call is ACTIVE
  or DEGRADED and the registry's word DISABLED or REVOKED has not come. When that version is DISABLED, replaced or
  REVOKED before the call's deadline, it is withdrawn for this call, also if it becomes ACTIVE again later. DISABLED
  and REVOKED count from the word (P80), a replacement from the switch (P19). The reason is always the one that
  P74's order gives; when the word comes at the deadline or after it, that is not ENDPOINT_WITHDRAWN. If RUNNING was
  never stored, the call ends FAILED, NOT_SENT, ENDPOINT_WITHDRAWN, or CANCELLED if a cancel was asked for, at most
  1,000 ms after that moment. DISABLED or replaced: the attempt that is out may finish and its answer counts, and a
  CANCEL may go out; if no answer comes, the call ends as OUTCOME_UNKNOWN, ENDPOINT_WITHDRAWN: when the deadline has
  come, or, if the gateway closed the stream as its CANCEL, at most 1,000 ms after the closing (P74), or, if the attempt
  is lost or was never sent, at most 1,000 ms after the later of the withdrawal and the loss. REVOKED: from the moment
  the gateway has the registry's word (P80) nothing goes out, no CANCEL either, and no answer is taken; a call that is
  RUNNING ends as OUTCOME_UNKNOWN, POSSIBLE, ENDPOINT_WITHDRAWN at most 1,000 ms after that moment. If DISABLED or a
  replacement came too, the earlier bound holds. What was taken before the word is still stored in the same 1,000 ms: an
  answer gives its end, a request for input its rest or, if the deadline came first, TIMED_OUT. A call at rest stays
  until its deadline. If the gateway goes down within the 1,000 ms of this rule and before the end is stored, P39 goes
  first: the 1,000 ms count from the restart, and the reason is GATEWAY_RESTARTED.

### Cancel

- P40. A cancel request takes effect when it is stored, it is answered only after that, and no CANCEL goes out
  before it is stored. If RUNNING was never stored, what is stored is the end: CANCELLED, NOT_SENT, with
  remoteCancel NOT_REQUESTED. Once a cancel is stored, no attempt is stored or sent that was not stored before.
  REQUESTED may stand until the end, in a RUNNING call and in one at rest; an end turns it into NO_ANSWER. At most
  one CANCEL goes out for a call. A further cancel request changes nothing, sends nothing and is answered as P43
  says: 202 with the record while the call is RUNNING or at rest.
- P41. ACKNOWLEDGED and CANCELLED go together: once RUNNING is stored, a call is CANCELLED only if the far side
  confirmed it.
- P42. While the call is RUNNING, the first final answer of the far side wins: a result, an error, an answer that
  breaks the protocol, or a confirmed cancel. A result that comes before the confirmed cancel is the outcome. A
  request for input is not final: it gives the rest, and never SUCCEEDED or FAILED. If a part of it cannot be
  translated, P50 decides. The first request for input that is taken counts; a later one changes nothing, whatever
  its kind and its parts. A confirmed cancel that comes after the caller asked for a cancel gives CANCELLED and
  ACKNOWLEDGED, also when the gateway's CANCEL was not sent yet; it is not sent afterwards.
- P43. A cancel is answered with the record: 200 if the call has ended, 202 if it is RUNNING or at rest. A cancel of
  an ended call, or one that comes at the deadline or after it, changes nothing and sends nothing. A cancel that is
  refused with an error other than 500 was never one: no rule counts it, also before its answer. If RUNNING was
  never stored, the answer waits for the end and is 200: CANCELLED, or what came first gives: the deadline (P38), a
  restart (P39) or a failed connection (P23). A cancel at the deadline or after it gets the end that the call has
  without it. After a restart the same holds for a call that was RUNNING: a cancel that is not stored yet waits for
  the end (P39) and is answered 200. Both answers are right, 202 at once or 200 with the end, for a cancel that
  comes at the deadline or after it while the call is RUNNING or at rest, and for a further cancel after a restart
  if the first was stored before it. At rest on a REVOKED endpoint the answer is 202 as well: nothing goes out, and
  the call ends at its deadline.
- P44. A caller that hangs up has not cancelled. The call runs on.
- P73. remoteCancel tells what the far side said. NOT_REQUESTED: no cancel is stored (P38 has an exception), or
  RUNNING was never stored (P40). REQUESTED: one is stored, and no word that decides it has come; "received" is not
  a confirmation and stays REQUESTED. ACKNOWLEDGED: the far side confirmed it (P41). REFUSED: the far side answered
  the CANCEL with a refusal or with any other error. NOT_SUPPORTED: it answered that it has no such cancel. Neither
  value says whether the work stopped; the call's end says what is known. Which message gives them is told by the
  protocol's map. A protocol whose CANCEL gets no such answer never gives these two; there the end tells NO_ANSWER.
  NO_ANSWER: the end came first. REFUSED and NOT_SUPPORTED need a CANCEL that was sent, and they stay at the end. An
  answer to the CANCEL that does not confirm it, an error too, changes remoteCancel at most. It is no answer of the
  call (P42) and never ends it.

### Errors and answers

- P45. An error has a code from the list, its type, one fixed message, param null, and lostSemantics only with
  LOSSY_TRANSLATION, there never empty. No remote text. LOSSY_TRANSLATION stays in the list, but version 1 has no
  occasion for it as an HTTP error (P50, P51).
- P46. Each code has one HTTP status.
- P47. An HTTP error says that this request sent nothing to the far side. About a call that was admitted before, it
  says nothing: read the record. It holds only for an answer with this contract's closed error body, not for one
  that something in front of the gateway gives. What happened after sending is a state in a record, with 200. The
  one exception is 500, which says nothing: read the record. A request whose effect is stored gets no error but 500,
  on every route, and that 500 takes nothing back.
- P48. A route answers only with the statuses that the OpenAPI document gives it.
- P59. 429 names Retry-After, 1 to 60 whole seconds. It is no licence to retry by itself.
- P76. An error answer shows no record and no output.
- P77. The first answer to an invoke comes when the call has ended or rests, with 200.
- P78. An answer shows the stored record. For register, validate and activate that is the version that the request
  names or made, for read-endpoint the newest version, always with activeVersion beside it.

### Lossy translation

- P49. An endpoint record names lostSemantics if its reason is LOSSY_TRANSLATION, and only then.
- P50. A part of a result or of a request for input that cannot be translated is never skipped: FAILED, ANSWERED,
  LOSSY_TRANSLATION. An error of the far side and an answer that breaks the protocol keep their own reason, also
  with such a part (P29).
- P51. A validation that finds a lost meaning ends INCOMPATIBLE and names each one: CANCELLATION, AUTH, TASK, ERROR.
- P52. No member of the API switches this refusal off.

### Limits

- P53. A body is strict JSON in UTF-8, at most 1 MiB, at most 16 deep; so are the arguments inside it and a
  manifest. A member twice, a byte order mark, a number that is not finite and bytes after the end are refused.
  Depth is the number of brackets that are open at once, the outermost counted as 1.
- P54. An output is at most 8 MiB. A larger one ends FAILED, OUTPUT_TOO_LARGE. It is never cut and called a success.
- P55. The deadline is required, lies ahead, at most 300,000 ms and at most the endpoint's timeoutSeconds. Later is
  refused (422), never cut; that is measured when the request arrives. Passed is 504 DEADLINE_EXCEEDED; that is
  measured when the request arrives and again when it is admitted.
- P56. timeoutSeconds is 1 to 300, maxConcurrency 1 to 1024.
- P57. A manifest names 1 to 256 capabilities.
- P58. Calls in ACCEPTED, NEGOTIATING and RUNNING count against maxConcurrency. A call too many: 429
  CAPACITY_EXCEEDED.

### Events

- P60. Each event type has its own aggregate, transitions, reasons and detail. No other combination is an event. The
  detail of the three endpoint events names the endpointVersion. In capability.changed the manifestDigest is null
  after DISABLED and REVOKED, and previousManifestDigest is null if no version was ACTIVE or DEGRADED just before,
  as at a first activation.
- P61. An event holds no argument, output, address, host or remote text, and no digest of an input or an output.
- P62. A state and its event are stored in one transaction: the right type, subject and transition, with a new id. A
  change that has no event type stores none.
- P63. The partition is the organization, in the event and at its delivery.
- P64. The sequence of one aggregate rises with every event. aggregateVersion counts the changes of the aggregate
  that raise an event. It equals sequence, and it is not the endpoint's version.
- P65. A reader applies an event once, by its id.
- P67. An event refers only to a capability manifest, a policy decision or an invocation receipt.
