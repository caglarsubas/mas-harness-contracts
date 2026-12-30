# How each protocol pair is spoken, v1alpha1

This is a source contract. It claims no running gateway, gives no authority to any call and copies no text of a
protocol specification. CON-PROTOCOL-001 (docs/protocol-api.md, rules P01 to P83) says what the platform's side sees.
This page says which messages go over the wire, so that those rules hold. It adds rules W01 to W42 and changes none of
CON-PROTOCOL-001's.
The closed tables stand in pairs/: one file per pair. Where this page and a table differ, that is a fault to report.
Conversations that show the rules stand in tests/fixtures/protocol-pairs/: FORM.md there says what their members mean,
and scripts/check_traces.py judges them.

Sources: of MCP docs/specification/2026-07-28 ("N") and 2025-11-25 ("O"); of A2A docs/specification.md ("S" and a
section) and specification/a2a.proto ("proto").

> Method, field and state names follow the Model Context Protocol specification, versions 2025-11-25 and 2026-07-28
> (modelcontextprotocol/modelcontextprotocol, commit 88fe441100626c7a07778661ce13ae4491e116c9; Apache-2.0, older parts
> MIT, see its LICENSE). No specification text or schema is copied here.

> Method, field and state names follow the A2A Protocol specification, v1.0.1 (a2aproject/A2A, commit
> 3303592588e388e62e0f69f701af531d2f4e3991; Apache-2.0). No specification text or schema is copied here.

**Words.** The far side is the server or agent. RESULT, ERROR, PROTOCOL_ERROR, INPUT_REQUEST, AUTH_REQUEST,
CANCEL_CONFIRMED, CANCEL_REFUSED, CANCEL_NOT_SUPPORTED, CANCEL_RECEIVED and LOST are CON-PROTOCOL-001's words for what
a sequence shows. PROGRESS and NOTHING are this page's words: both leave the call's state as it is; what follows for
the asking, the stream or the session its rule says.

## 1. All pairs

- W01. The revision is named to the far side in the pair's own way and is never switched. If the far side offers
  another one, the gateway leaves.
- W02. Only HTTPS, only to the registered address; for a2a also the card's address (W33). No redirect is followed. If
  the name leads to an address that is not allowed, or the certificate does not fit, a call ends before RUNNING with
  ADDRESS_REFUSED or IDENTITY_MISMATCH. A further attempt that meets one of the two is not sent, no further attempt
  goes out in this call after it, and the call goes on as after a loss (P38): such a finding speaks against the far
  side and not against the line, and a further attempt can start work twice. The same holds if, after RUNNING, any
  other connection of this call meets one of the two (the GET of W27, a reply of W30, a GetTask, a CancelTask): no
  further attempt goes out in this call after it. RUNNING is stored for a further attempt only when its connection
  stands, so attempts does not rise without one. If there was no connection at all, it may be tried again; each such
  try counts with the attempts towards the four of P33, and none goes out before a Retry-After (W08). The transport
  over a child process, plain HTTP and every other binding are not used. For mcp, Accept names both application/json
  and text/event-stream with each POST, and at least text/event-stream with a GET; a DELETE needs none. More than that
  is no fault. A request with a body names Content-Type application/json, without a parameter, and one without a body
  names none; beside a media type that we receive a parameter, such as charset, is allowed, since the texts say nothing
  of one. In a2a the text rules it (S 9.1), N shows it in its examples (streamable-http 304, 336, 444), and for O it is
  our choice. In a media type capitals and small letters are the same, here and in W33.
- W03. The credential goes as a Bearer token into the Authorization header of each request to that address, and
  nowhere else: not into an address, a body, a log or an event. A server that needs it in another form is refused,
  loss AUTH.
- W04. Nothing of the caller goes out but the arguments: no organization, caller, key, invocationId, correlationId or
  trace header. Ids that the wire needs are random and made for that use.
- W05. The gateway declares no ability and no extension.
- W06. Only messages of the pair's table are sent. A notification that the table does not name is NOTHING. So is a
  message that belongs to no attempt (P29), and a response with the id of an older one; for an error without an id see
  W07.
- W07. An answer to the call is a JSON-RPC response with the id of a request of the newest attempt; in a2a a GetTask
  belongs to its attempt. It counts as one with any HTTP status, except as W08 says for 401 and 403. An error without
  an id (in a2a: with the id null) means that the far side could not read the id. In the HTTP answer to such a
  request, also on its stream, it counts as that request's error; with 408, 429 or 5xx it counts as no response.
- W08. This rule goes before W09. A JSON-RPC response of the call is a whole strict JSON object with the request's id
  (or without one, by W07) and either result or error; whether its result has the text's form is asked by W09. HTTP
  status, first row that fits:

| Status | Means for the call |
|---|---|
| 401; 403 whose challenge has insufficient_scope as its parameter error | AUTH_REQUEST |
| any other with a JSON-RPC response of the call | that response (W07) |
| 408, 429, 5xx without one | LOST: no word of the far side is there |
| another 4xx without one, its body whole | ERROR |
| 3xx with its whole body, and 2xx whose whole body, no stream, holds none | PROTOCOL_ERROR |

  A stream that ends in good order without an answer is a whole body too, for 3xx and 4xx; for 2xx see W09. With a
  status that is not 2xx an event that is not strict JSON is an event without a JSON-RPC response, and the row of the
  status decides at the stream's end. So the same bytes mean the same in a body and on a stream. 401, and a 403 that
  the first row, W14 or W26 names, count from the header lines, and so does each 401 and 403 to a CANCEL and to the GET
  of W27. If an answer names several challenges, the first parameter error in them counts. Any other status from 300 on
  counts with its whole body; if that is cut off, it is LOST. A status can come from a proxy in between. For 401, 403
  and 407 nothing shows whose it is, and they are taken as the far side's. 408, 429 and 5xx are never taken as its
  word. If such an answer names a Retry-After, neither a further attempt (P75) nor the next GetTask goes out earlier;
  if that time is not before the deadline, none goes out. Retry-After is seconds or a date. A date is measured against
  the Date of the same answer, and without one against our own clock. It counts from every such answer of the call,
  also to initialize, CancelTask, a reply of W30 and the GET of W27. What waits is a further attempt, a further
  initialize and the next GetTask, and nothing else. A validation sends nothing again after such an answer, but for the
  list that W15 reads once more, and does not wait.
- W09. Only a whole body or a whole event of a stream is judged. An event with empty data or none is NOTHING; its id
  and its retry count for W27. With 2xx, what is judged and is not strict JSON is PROTOCOL_ERROR; that holds for every
  event. With another status W08 goes first. The text's form is asked only of an answer to our request: an object
  without a method that has the request's id, or an error without an id (W07). If its form is wrong, it is
  PROTOCOL_ERROR; a result without a member that the text requires is such a one. Any other event of strict JSON whose
  form is wrong is NOTHING. For a body that holds no answer W08 has the rows. Four things are no wrong form: a missing
  resultType (W25); whatever ttlMs and cacheScope hold, also nothing, since no answer is kept (W12); an unknown kind
  of content (W20); and the form of a further entry of the list, but for its name (W18). Of P53 only the strict JSON
  holds here, not its 1 MiB and its depth. What the end of a connection cut off is no answer, and the attempt is LOST.
  A comment line of a stream is NOTHING. A stream that came with 2xx and ends or breaks without an answer is LOST,
  unless W27 or W37 says otherwise; with another status W08 has the word.
- W10. No progress and no log message is asked for. What comes all the same is PROGRESS.
- W11. After an end the gateway lets go of the connection. That is no CANCEL (P38), whatever the protocol makes of it.
- W12. No answer is kept for a second call, and no list for a second validation, whatever a cache hint allows.

## 2. Validation and health

- W13. A validation makes the steps of its table in order and stops at the first finding; only the session's end is
  still asked for (W29). In a2a steps 4 and 5 are both made before it stops, and lostSemantics names each loss (P51).
  If the comparison of the list shows several findings, the first one in the order of W14's table is given; all of an
  entry count, also if its name comes twice or remoteName does not take it.
- W14. The findings. CON-PROTOCOL-001 names these words and does not explain them; this table does.

| Finding | When |
|---|---|
| ADDRESS_REFUSED | the name leads to an address that is not allowed; a redirect; the card names another address |
| ENDPOINT_UNREACHABLE | no connection; LOST by any rule |
| IDENTITY_MISMATCH | a certificate that does not fit; 401 or 403, with a credential or not, to all but a2a's card |
| REVISION_REFUSED | not offered; error -32602 to initialize; -32022, -32601 to server/discover; -32009 in a2a |
| SCHEMA_MISMATCH | any other error or HTTP 4xx, or an answer not of the text's form; a schema by W17 |
| MANIFEST_MISMATCH | the list and the manifest differ by W15 or W18; W19; W34; no tools are declared |
| LOSSY_TRANSLATION, with the loss | AUTH by W03; TASK by W16; ERROR by W33; CANCELLATION in no pair today |

  In every step the first three rows of this table go before the step's own rows, as far as they fit, and before the
  second reading of W15; to the card, 401 and 403 count as any other 4xx, with the whole body. A redirect whose answer
  is a stream counts from the event that would decide the step, or from the good end of the stream; if the stream
  breaks before that, it is LOST. The DELETE is no such step: nothing that comes of it is a finding (W29). Nor is our
  reply to a request of the far side, but for the address and the certificate (W30). The answer to a JSON-RPC request
  of a step is read as W08 says for the call: a JSON-RPC response counts with any HTTP status, but the first three
  rows of this table go before it. So an error with a 4xx goes by its code, also the one that refuses a cursor (W15).

- W15. The far side's list is read from its first page to its last, with the endpoint's credential. An empty cursor is
  a cursor. If a page's cursor is refused, the list is read once more from its start, and nothing of the first reading
  counts. Refused is error -32602 to a request with a cursor. A second refusal is SCHEMA_MISMATCH, as any other error.
  A name that comes twice, and that the manifest holds, is a finding.
- W16. A tool stays out of a manifest if it demands a task (O execution.taskSupport "required", also if the server
  declares no tasks), has the mark x-mcp-header (as a keyword at whatever place of inputSchema; the name of an
  argument, wherever it stands, and a value inside enum, const, default or examples are no mark), or has a name that
  remoteName does not take. If the manifest holds one that demands a task, the loss is TASK; for the other marks that
  the list shows, MANIFEST_MISMATCH. The MUST of N, that a client supports x-mcp-header, is not kept by version 1, on
  purpose (N streamable-http 368-371): no tool that had the mark when its list was last read is called. A tool that
  starts an agent stays out too. No list shows it, so whoever writes the manifest sees to it, and no validation looks
  for it.
- W17. A schema is JSON Schema 2020-12, named or not named. Another dialect is refused, and so is every reference that
  does not begin with #, also the empty one and one that leads back into the document by an $id. A reference is the
  keyword $ref or $dynamicRef, at whatever place of the schema; the name of an argument, and a value inside enum,
  const, default or examples, is none, as W16 says of the mark. Nothing is ever fetched for a schema. In a2a, where no
  list shows the schemas, the validation asks this of the manifest's own (W14). inputSchemaDigest and
  outputSchemaDigest are SHA-256 of the schema in the form of RFC 8785. For mcp these are the tool's own inputSchema
  and outputSchema as the list gives them, without a wrapper; for a tool without an outputSchema it is the schema
  true. That schema judges structuredContent alone. For a2a the output schema judges W20's whole object.
- W18. Each capability of the manifest is on the list under its remoteName, with both digests equal. Further entries
  of the list are no finding and can never be called (P20). Of a further entry only the name is read; its form and its
  schemas (W17) are no finding. An entry without a name, or whose name is no text, is not of the text's form (W09):
  nobody can tell whether it is a further one.
- W19. A tool with readOnlyHint false does not fit sideEffect NONE. True or missing proves nothing (P34); the default
  that the text gives, false, is not taken as a word of the server.
- W20. The output of an mcp call is one JSON object: content, and structuredContent or, if there is none, no such
  member. Of an a2a call: artifacts, or an empty list, and message, the status message or null. What goes is, at the
  protocol's own objects only: in mcp _meta, of a content part and of the resource in it; in a2a, of each artifact,
  message and part, metadata, extensions and the ids artifactId, messageId, contextId, taskId and referenceTaskIds.
  All else stays as it came, and nothing inside structuredContent, data or a text is touched. The task's own id,
  contextId, history and metadata are not in the object. A link is passed on and never fetched. An unknown kind of
  content is a part that cannot be translated (P50): in mcp an item whose type is a text that the pair's table does
  not name, in a2a a part with none of the four members that it names; a part with more than one of them is
  PROTOCOL_ERROR (W09). An item without a type, or whose type is no text, is PROTOCOL_ERROR (W09). A tool with an
  outputSchema and no structuredContent, or one that does not fit, is OUTPUT_INVALID (P29).
- W21. Health is the validation's steps again. It is lost if a step fails, and restored if all pass (P81). How often
  it is asked is the gateway's own choice, but N lets a client fetch a list again and again only with jitter and
  backoff, a MUST (N server/utilities/caching 78-84).

## 3. mcp 2026-07-28

- W22. No handshake and no session. Each request carries in _meta the protocolVersion, a clientInfo that names only
  the program, and empty clientCapabilities; and the headers MCP-Protocol-Version, Mcp-Method and, for tools/call,
  Mcp-Name (N basic/index 368-385; streamable-http 250-302).
- W23. The CANCEL is the closing of the response stream (CANCEL_BY_CLOSING), also before a stream has begun. Nothing
  can answer it: remoteCancel ends as NO_ANSWER, and the call at most 1,000 ms after it (P74). Once a request for a
  sign-in was taken (AUTH_REQUEST; INPUT_REQUEST does not occur in this pair), also before its rest is stored, no
  CANCEL goes out: a stored cancel stays REQUESTED, and a call at rest ends TIMED_OUT with NO_ANSWER (P35).
- W24. A broken connection is LOST, and so is a stream that came with 2xx and ended without an answer; neither can be
  taken up again. The far side takes it as a cancel. A further attempt (P75) is a new request with a new id. After a
  loss there is nothing left to close, so no CANCEL goes out.
- W25. resultType: "complete" or missing is a final result; "input_required" goes by the table, but with neither
  inputRequests nor requestState its form is wrong (N schema.ts 575), PROTOCOL_ERROR; any other value is
  PROTOCOL_ERROR (N basic/index 75-85). In a validation every value but "complete" or none is SCHEMA_MISMATCH.

## 4. mcp 2025-11-25

- W26. initialize names 2025-11-25, empty capabilities and a clientInfo that names only the program; each later
  request carries the header MCP-Protocol-Version: 2025-11-25. initialize and notifications/initialized come before
  RUNNING and are part of making the connection: if they fail at a call, RUNNING is never stored and the call ends
  NOT_SENT (P23), with the word of its cause: REVISION_REFUSED if the answer names another revision or is error
  -32602; IDENTITY_MISMATCH for the certificate and for 401 or 403; ADDRESS_REFUSED for an address that is not allowed
  and for a redirect; ENDPOINT_UNREACHABLE for all else, also if no tools are declared. So a 401 to initialize is no
  AUTH_REQUEST, as it is for the call itself and in the other revision of mcp: nothing of the call has gone out. The
  next health check then stops at IDENTITY_MISMATCH, and the endpoint shows HEALTH_LOST (P69). If initialize is LOST,
  or if a message of the handshake gets no connection, it may be sent again, as often as the gateway chooses (P23),
  but a further initialize not before a Retry-After (W08), and none at the deadline or later; a further
  notifications/initialized is right before that time and after it. If it is not sent again, the 1,000 ms of P23 count
  from the last try. So, in each pair, TIMED_OUT before RUNNING is right only if at the deadline a try is out, or its
  stream waits to be taken up (W27), or the last one ended at most 1,000 ms before: a gateway that waits longer sends
  again. A further initialize goes out without a session id (W28). After every other failure the call ends.
  notifications/initialized waits for a good answer to initialize, and the next request for any 2xx to it. A caller's
  cancel before RUNNING ends the call at once (P40); initialize itself is never cancelled on the wire. After DISABLED,
  a replacement or REVOKED the handshake goes no further (P82); the DELETE is still asked for, but not after REVOKED
  (W29).
- W27. If a stream that came with 2xx ends or breaks without an answer, and an event id was received on it or on a
  stream that it goes on from, it is taken up again with GET and the last id received as Last-Event-ID, after the time
  that the last retry names and at least 1,000 ms. The time runs from the end of the stream; the last retry holds for
  this stream and each GET that takes it up. That holds for every stream on which an answer to a request of ours is
  awaited, also those of initialize and tools/list; the stream of our own reply is never taken up again. In a call it
  is the same attempt, no loss and no new one, and it goes on until the deadline, which holds before RUNNING too (P23);
  in a validation nothing bounds it (section 7). No other request names a Last-Event-ID. Only the id of a whole event
  counts, and not that of an event that was cut off; whether a retry in such an event counts, the texts do not say, and
  the time with it and the time without it are both right. Only the last id counts: without one, or if it is empty or
  not 1 to 256 printable ASCII characters, the stream is LOST, also after a good one; so it is if the GET is refused
  with any status, 401 and 404 too, is answered with 2xx and no stream, or gets no answer. Before RUNNING and in a
  validation the address, a redirect, the certificate, 401 and 403 keep their own words also for this GET (W14, W26).
- W28. A session lives within one call and is shared by its attempts. No request of our API can carry a session id. It
  stands in no record, event, evidence or log. If the far side gives one with its answer to initialize, with any
  status, it goes with every later request of the call, the GET and the DELETE too; if it gives none there, none is
  sent. An id that comes with any other answer is not taken. initialize itself never carries one, also when it is sent
  again. With that a new session begins: from then on only the id counts that its own answer gives, and an older
  session is left to the far side. A 404 to a request with the id says that the session is over. It says so from its
  header lines, also if its body is cut off, and no DELETE goes out for that session (W29). It says one thing more: no
  further attempt goes out in this call, also if the session was over before RUNNING, unless a further initialize has
  begun a new one. The text's MUST, to start a new session, binds a client that goes on: such a call does not go on,
  and the next call opens a new session. Before RUNNING the 404 has the word of the request that it answers: to the GET
  it is a LOST initialize (W27), which may be sent again, and then the new session counts; to notifications/initialized
  it ends the call (W26); to a reply it is NOTHING: the next request still goes out with the id that is over, and its
  own answer decides. O asks for a new initialize there at once (O basic/transports 213-215). That is not kept in this
  one case, on purpose: when the 404 came, nothing was asked of a tool yet. The price: the call ends NOT_SENT, or a
  validation ends with a finding; or, if the next request is the tools/call itself, it goes out with the id that is
  over, and the call ends FAILED, REMOTE_ERROR, or, if the request is lost, OUTCOME_UNKNOWN.
- W29. The end of the session is asked for with HTTP DELETE after the call's end, but not at the deadline or later
  (P38) and not after REVOKED (P82), nor for a session that is over (W28). Whether it works changes nothing, neither
  in the call nor in a validation. The session of a validation is ended the same way, also after a finding. A session
  that is not ended this way, also after a restart, is left to the far side. For an id that comes only after the
  call's end a DELETE may go out, and none is asked for.
- W30. The far side can send requests on each stream, also on those of initialize and of a validation. A ping gets an
  empty result. Every other one gets the error -32601. That is chosen for elicitation/create too, where the text names
  -32602 for a mode that is not declared: we declare no ability at all. A reply may go out up to 1,000 ms after its
  request, also if the answer, a loss, the last step or the end came in between, but not at the deadline or later, not
  after REVOKED, not after the DELETE and not after a further initialize, which leaves the older session to the far
  side (W28). It is asked for only if none of these came within that time. "The answer" is that of the stream on which
  the request came: with it, what is owed for the requests of that stream falls away. The end of that stream, good or
  broken, is such a loss, also where it is the stream of our own reply; an end after which W27 takes the stream up
  again is none. A request that comes on a stream after the answer of that stream may be replied to in the same time
  and need not be: the gateway may let such a stream go. O asks for an answer to every ping, without exception (O
  basic/utilities/ping 29). Version 1 asks for none once the answer of that stream, a loss or the last step has come.
  That duty is not kept there, on purpose: the connection on which the ping came is done with. The gateway may answer
  all the same within the 1,000 ms, and should where the session goes on. If the POST of our reply is refused,
  redirected or gets no answer, that is NOTHING; a 404 to it says what W28 says. The call goes on. Before RUNNING and
  in a validation an address that is not allowed and a certificate that does not fit keep their own words also for our
  reply (W14, W26). That the reply gets no connection at all is NOTHING there too.
- W31. The CANCEL is notifications/cancelled with the id of the newest attempt's request. It changes remoteCancel by
  the table and never ends the call (P73). Once a request for input was taken (INPUT_REQUEST or AUTH_REQUEST), also
  before its rest is stored, nothing is in progress any more, and no CANCEL goes out: a stored cancel stays REQUESTED,
  and a call at rest ends TIMED_OUT with NO_ANSWER (P35). The CANCEL goes out also after the newest attempt was lost
  by a break or by the end of its stream, or while its stream waits to be taken up (W27), as long as the call is open
  and the session is not over: a break is no cancel for the far side. After a 408, 429 or 5xx to the newest attempt
  none goes out, by our choice. What the GET of W27 is answered with does not count here, but for a 404, which ends
  the session (W28). A CANCEL that gets no connection, or whose connection is not safe, has not gone out. It is tried
  again as W37 says for CancelTask, as long as it may go out.

## 5. a2a 1.0

- W32. Only the binding JSONRPC, with the header A2A-Version: 1.0. No streaming: SendMessage with returnImmediately
  true, then GetTask, never two at once, and CancelTask if a cancel is stored, also beside a GetTask. The next GetTask
  goes out at the earliest 1,000 ms after the last answer to a SendMessage, GetTask or CancelTask of this call, or, if
  none came, after the end of its connection. historyLength is 0. The price: an answer can be up to two seconds late
  (W42), and there are more requests than with a stream.
- W33. The card is read at /.well-known/agent-card.json of the registered host and port, without the credential and
  with the header A2A-Version: 1.0, which the text asks of each request (S 3.6.1). Of its supportedInterfaces the first
  with JSONRPC and 1.0 is taken; it must have the registered address, in every part that an address can have, and no
  tenant. Scheme and host are compared in small letters, the default port is filled in, the path is taken as it is, and
  an empty query or fragment is none. An address that cannot be read is another address. No extension has required
  true. If the card asks for a sign-in, a Bearer token alone meets at least one of its requirements; if the skill of
  W34 has requirements of its own, at least one of these too. A Bearer token meets a scheme of HTTP Bearer, OAuth 2 or
  OpenID Connect. Whether a credential is registered is not asked here; the GetTask shows it if TaskNotFoundError is
  its answer. The platform neither gets nor renews the token (section 7): an expired or a bound one shows as 401, here
  as IDENTITY_MISMATCH (W14). The card has the skill of W34, and application/json among the skill's own input modes,
  or, only if it names none, among the default ones. A mode is compared letter for letter, but for capitals (W02): with
  a parameter it is another one. Then one GetTask with a random id must be answered with TaskNotFoundError, or with
  error -32602, since a random id may have a form that this agent does not take. TaskNotFoundError shows the revision
  and the credential. Error -32602 shows the revision alone, since the text does not say which of the two is looked at
  first, the credential or the parameters; the first call shows the rest as 401. The request starts nothing.
- W34. A manifest of a2a holds exactly one capability, and its remoteName is the skill's id. No request of A2A can
  name a skill, so with two the agent could not know which one is meant. Its schemas are written by a person: a card
  has none. A skill whose id remoteName does not take cannot be used.
- W35. The message has the role ROLE_USER and one part: data, the arguments, mediaType application/json. Its messageId
  is the same in all attempts of a call, so that an agent can see a repetition. No contextId, taskId, metadata or
  extensions.
- W36. The task's state decides, by the table. Each state of proto TaskState stands there once. At rest the asking
  ends, but for W40.
- W37. An attempt is LOST only if SendMessage brings no answer. Once the task's id is known, a GetTask that W08 or W09
  calls LOST is NOTHING and is asked again until the deadline. So is one that is answered with error -32603: that
  speaks of trouble inside the far side and not of the task. So is a GetTask or a CancelTask that gets no connection,
  or whose connection meets an address that is not allowed or a certificate that does not fit: nothing goes out on
  such a connection, and to ask starts no work. It is asked again at W32's pace, counted from the end of the try,
  until the deadline. For the next GetTask the end of such a try counts like an answer (W32), whichever of the two it
  was. The next CancelTask waits only for a try of its own. In the same case the GET of W27 stays LOST.
- W38. An answer with a message and no task is a part that cannot be translated: nothing in it says whether it is a
  result or a question, and S 3.7 keeps results out of messages. **Agents that answer with a message instead of a task
  cannot be used in version 1.**
- W39. CancelTask needs the task's id. If a cancel is stored before SendMessage is answered, the CANCEL waits for the
  id. If the id never comes, no CANCEL goes out. The task's id is not kept over a restart: no CancelTask and no
  GetTask goes out after it.
- W40. The answer to CancelTask is read for the cancel only, by the table. It is no answer of the call (P73). Unless
  it says that this call's task is CANCELED, GetTask is asked again at W32's pace, and its answer goes by W36. If W41
  has ended the asking before, it is asked again only if the answer to CancelTask is this call's task. The price is
  one request more. At rest GetTask is asked from the stored cancel on, also while CancelTask has no answer: a
  CancelTask that was lost is not sent again, and a later CANCELED can be seen in no other way; at rest nothing else
  counts (P35). CANCELED gives ACKNOWLEDGED, also after REFUSED or NOT_SUPPORTED (P41, P42). By our choice the asking
  ends when an answer to SendMessage or GetTask shows the task in a state that the table calls TERMINAL.
- W41. TaskNotFoundError to GetTask is NOTHING, and it ends the asking, but for W40: the task may have ended well and
  been removed. The call then ends at its deadline as OUTCOME_UNKNOWN. That holds each time, also after W40 has begun
  the asking again.

## 6. All pairs: when it goes out

- W42. What these rules ask for goes out at most 1,000 ms after the first moment at which it may: the first CALL
  (tools/call or SendMessage), the handshake, the CANCEL, GetTask, the GET of W27, a reply of W30, the DELETE. If an
  answer moves that moment before the message has gone out (W32), the 1,000 ms run from the later one. If a restart
  shows that the gateway may have been down before that time was over, nothing is asked for (P39). The time in which a
  connection is being made does not count. For the DELETE of a call the moment is the storing of its end, for that of
  a validation the last step. A further attempt is never asked for (P33). GetTask, that GET and a reply go on after
  DISABLED or a replacement, and not after REVOKED (P82). "At the earliest" and "at most" take the moment itself in,
  on this whole page.

## 7. What this page does not hold

How often a health check runs, the wording of a log. That a real server follows the text. **A bound for a list without
end:** W15 reads to the last page, and nothing here says when to give up; it is the same gap as a validation that
hangs, which has no bound in version 1 either. A stream of a validation that is taken up again and again (W27) is the
same gap: O asks for a time limit for each request, as a SHOULD (O basic/lifecycle 246-263), and W27 runs such a
stream without one.
**A remote task after a restart.** It can go on running, and nobody here sees it (W39). An open call says so: it ends
as OUTCOME_UNKNOWN with GATEWAY_RESTARTED (P39). A call at rest stays and ends at its deadline (P35).
**Arguments in headers.** A client that uses Streamable HTTP supports x-mcp-header: a MUST of N (N streamable-http
368-371; a client on another transport may ignore it, 412-413). Version 1 does not support it, on purpose: no tool with
the mark can be used (W16).
**Answers to pings.** The receiver of a ping answers it promptly: a MUST of O (O basic/utilities/ping 29). Version 1
asks the gateway for no answer once the answer of the ping's stream, a loss, the last step or the end has come, and
forbids one at the deadline or later, after REVOKED, after the DELETE and after a further initialize, on purpose
(W30).
**A session that is over before RUNNING.** After a 404 to a request with the session's id the client sends a new
initialize: a MUST of O (O basic/transports 213-215). Version 1 does not send it when the 404 answers a reply of ours
before RUNNING, on purpose: the next request still goes out with that id, and its own answer decides (W28). The price:
a call that ends NOT_SENT, FAILED with REMOTE_ERROR or OUTCOME_UNKNOWN, or a validation with a finding.
**A question in a mode that we did not declare.** A client answers elicitation/create in such a mode with error
-32602: a MUST of O by its letter (O client/elicitation 698-700); the text does not say whether it binds a client that
declares no elicitation. Version 1 answers it with -32601, as every request but a ping, on purpose (W30). The price:
the server reads that the method is not known instead of that the params are wrong; it may not send us this request in
either case (O client/elicitation 77).
**How the endpoint's credential is got and renewed.** What the authorization pages of mcp ask of a client that gets
its own token (discovery, registration, the token request) is the work of whoever provides the credential. It has to
be issued for this far side; the gateway only sends it (W03).
**References in a schema.** Only one that begins with # is used (W17). JSON Schema also allows one that leads back into
the document by an $id; a tool with such a schema cannot be used in version 1. A client supports JSON Schema 2020-12: a
MUST of both texts (N basic/index 257 and 291, O basic/index 146 and 180). They do not name $id; 2020-12 allows it. For
such a reference version 1 does not keep that MUST, on purpose: it refuses the tool instead of reading its schema
wrongly. What a tool's description says is not in the manifest, so a change of it is not seen. A card's signature is
not checked.
