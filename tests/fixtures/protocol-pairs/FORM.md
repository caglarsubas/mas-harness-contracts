# The form of a conversation, and the names of its members

For whoever writes or reads the conversations in this folder. It explains each step. The rules stand in
docs/protocol-pairs.md (W01 to W42) and docs/protocol-api.md (P01 to P83), not here.

## 1. The form
A file holds ASCII alone: write any other sign in a text as \u and four hex digits. All times are whole milliseconds on
one clock from 0. `deadline` is a time on it. Steps stand in the order in which they happen; two may have the same
time.

- **given**: the registered address, whether a credential is registered, the health before (`health`, only for HEALTH),
  and the manifest. In the manifest you write each schema itself, not its digest: it means "the digest of this schema".
  For an mcp tool without an outputSchema write `true`.
  Each capability of the manifest has the sideEffect NONE (P34).
- **calls**: what the caller asks for, one or two calls. Empty for a validation and a health check.
- **id, text, reaches, notReached.** `text` says in one sentence what a conversation shows. `reaches` names the rows
  of the tables that it uses, or a rule if it uses none: in the files of the checker's writer by the checker's count,
  in the file of another author by their own. `notReached` stands beside the conversations: the rows that none of them
  uses, each with the reason. In own-wrong.json `reaches` says nothing; `meant` is the rule that a conversation breaks
  on purpose, and `named` the one that the checker gives.
- **expect.calls**: for each call its end, in the order of `calls`. `endsFrom` and `endsUntil` are the first and the
  last moment at which that end may be stored. `restedAs` is the state in which it rested before, else null. `output`
  is what the caller gets, else null. A trace goes on until every call has ended.
- **How long an end may wait.** What an answer gives, an end or a rest, is stored at most 1,000 ms after the answer
  was taken. If the gateway restarted before that, P39 goes first; if another bound ends earlier, that one holds.
- **A lost call that stays open.** P74 lets it stay open until its deadline, and no rule asks for that. So if our
  caller cancels it after the loss, an end before the cancel, with NOT_REQUESTED, is right as well. Write the one that
  your steps show. Whoever runs a gateway against the trace must take the other as right too.
- **expect.check**: for a validation VERIFIED or INCOMPATIBLE with its reason and losses. For a health check HEALTH_KEPT
  (it was good and is good), HEALTH_LOST or HEALTH_RESTORED; the reason is null but for HEALTH_LOST.
  HEALTH_LOST: a step failed, whether the health was good or lost before.
- **expect.mustNotGoOut**: a row of `messages` or `refused`, and the time from which the rules forbid it; 0 is
  "never". It holds for the whole trace, so for each of its calls: as the trace stands, no gateway that keeps all
  rules could send it at that time or later. Do not name what was free and was only not taken, such as a further
  attempt after a loss. A connection that was tried and not made (`noconnect`) was allowed up to that moment. That the
  steps are complete is another thing: it says what this one gateway did, not what is forbidden.
- **The edge of such a time.** "At most" and "at the earliest" take the moment itself in (W42). So `from` is at the
  earliest one millisecond after the last moment that is still allowed: if a message may go out up to 1000, it is
  1001.
- **When a cancel is stored.** No step shows the moment at which the cancel of our caller is stored. It counts as
  stored at the moment of the ask, if no step shows otherwise. If nothing answers it, no CANCEL went out and the end
  can be stored before the deadline, two words are true of that end: NO_ANSWER, and NOT_REQUESTED if it was stored
  before the cancel (P38). NO_ANSWER is the one to write; whoever runs a gateway against the trace takes the other as
  right too.
- **`endsFrom` goes with that word.** An end that tells NO_ANSWER is not before the ask of the cancel. One that tells
  NOT_REQUESTED counts from the answer or the loss on, and is stored before the deadline (P38). One that tells REFUSED
  or NOT_SUPPORTED is not before the answer that said so. If that answer came when the end could have been stored
  already, an end with NO_ANSWER is right too, and that moment is its `endsUntil`.
- **A final answer soon after a request for input.** Within 1,000 ms it takes the place of a rest that is not stored
  yet (P29); if the rest was stored, it changes nothing (P35). No step shows which. Write the one that your steps go
  on with; whoever runs a gateway against the trace must take the other as right too.
- **When a call counts as admitted.** At the ask. Of the admission a conversation shows, and the checker judges, only
  this: the manifest holds the capability and its input schema takes the arguments (P20), the deadline lies after the
  ask and at most 300,000 ms after it (P55), and the registry's word has not come (P37). The digest that the call
  names, allowedCapabilities, the capacity, the side effect, the key and the endpoint's timeoutSeconds are neither
  shown nor judged. What the policy service and the limits take (P05, P83) is not shown, so the 1,000 ms for the first
  CALL or the handshake (W42) count from the ask.
- **No release and no replacement.** The registry's word holds to the end of a conversation: the form shows no release
  (P80) and no replacement of the version (P19), so after a `registry` step no INVOKE follows.
- **The time in which a connection is being made.** It does not count for W42, and a trace shows no such time: each
  request goes out, or is a `noconnect`, within the time that W42 gives.

| Step | Meaning |
|---|---|
| ask | our caller asks for the call or for its cancel; or the platform asks for a validation or a health check |
| noconnect | a connection that a request needed was not made, and why; no `out` stands for that request |
| out | a request goes out. `http` is its name in this trace, used once; what comes back names it |
| status | the status line and the headers of the answer |
| body | the whole body of an answer that is no stream; so it never comes after an event or a comment of that answer |
| event | one whole event of a stream. `content` null: its data is empty or missing |
| comment | a comment line of a stream |
| end | the answer has ended: CLOSED in good order, BROKEN by a break, or broken before our first byte went out |
| close | we close the connection of a running request on purpose |
| registry | the registry's word on the endpoint reaches the gateway |
| restart | the gateway is up again |

- `call` and `attempt` say whose request it is. Both are null for a validation and a health check. `attempt` is null for
  the messages of a handshake and for the end of a session; for every other request of a call it is the attempt to which
  it belongs.
- For a `noconnect`, `attempt` is the number that the request would have had. For a further attempt that is the next
  number, and the same one again until one goes out. For a GET, a reply, a GetTask or a CancelTask it is the attempt
  to which it belongs, and null before RUNNING for the handshake.
- How an answer ends: `body` alone: whole. `status` and then `end` CLOSED, without a body: whole and empty. `body` and
  then `end` BROKEN: cut off. `status` alone: the answer is still open when the trace ends.
  Nothing of an answer comes after its end: after a `body` only an `end`, after an `end` nothing.
- `content` is JSON, or RAW for bytes that are not strict JSON or were cut off. After a cut comes an `end` with
  BROKEN. So a RAW event whose answer goes on with nothing but an `end` BROKEN counts as cut off, however much later
  that end comes; its id does not count, and its retry may count or not (W27).
- `headers`: those that a rule names, and those that decide something. One name stands once in a message, however it is
  written: capitals make no difference in it. A header of an answer that no rule reads changes nothing, and the checker
  says nothing of it. Write the credential as `Bearer CREDENTIAL`.
- A date in Retry-After stands beside a Date header in the same answer, and the time to wait is the difference of the
  two. Without that header it counts against our own clock (W08), which no step shows. Then write only a date that is
  past, or after the deadline, by every clock.
- Letting go of a connection after an end is not a step.
- Leave out what no rule asks for: no progress messages for decoration, no optional members without a purpose.

## 2. Names of the members that a message needs
docs/protocol-pairs.md does not repeat the form of the far side's messages. These are the names; those marked * are
required by the text.

**JSON-RPC, all pairs.** Request: jsonrpc*, id*, method*, params. Notification: the same without id. Answer: jsonrpc*,
id*, and either result or error (code*, message*, data). An error may lack the id in mcp; in a2a the id is then null.

**mcp, both revisions**
- tools/list: params cursor. Result: tools*, nextCursor. A tool: name*, inputSchema* (its type is object), outputSchema,
  description, annotations (readOnlyHint among them).
- tools/call: params name*, arguments. Result: content*, structuredContent (in 2025-11-25 an object, in 2026-07-28
  any value), isError.
- An item of content: type*; for text text*; for image and audio data* and mimeType*; for resource_link name* and uri*;
  for resource resource*, which has uri* and text or blob, both strings. Each may have _meta.
- What a server asks for, as a request in 2025-11-25 and inside inputRequests in 2026-07-28: roots/list has no params
  that it needs; sampling/createMessage: messages*, maxTokens*; elicitation/create: message*, and for a form
  requestedSchema* (type* object, properties*), for a page mode* url and url*.
- notifications/progress: progressToken*, progress*. notifications/message: level*, data*.

**mcp 2026-07-28**
- Each request: params has _meta*, with io.modelcontextprotocol/protocolVersion*, .../clientCapabilities* and
  .../clientInfo (name*, version*).
- Each result: resultType*. server/discover, tools/list: also ttlMs*, cacheScope* (public or private).
- server/discover: supportedVersions*, capabilities*. resultType input_required: inputRequests, requestState; at least
  one of the two is required.
- inputRequests: an object with one member for each request, under a name that the server chose; each has method* and
  params, and neither jsonrpc nor id.
- A task: this text gives no form for one, and no -32042 either. What stands beside them is free.

**mcp 2025-11-25**
- initialize: params protocolVersion*, capabilities*, clientInfo* (name*, version*). Result: protocolVersion*,
  capabilities*, serverInfo* (name*, version*).
- notifications/cancelled: params requestId. A tool may have execution with taskSupport.
- A task: taskId*, status*, createdAt*, lastUpdatedAt*, ttl* (a number or null), statusMessage, pollInterval. As the
  answer to a tools/call it stands in the result under task*.
- The data beside -32042: elicitations*, a list; each has mode* url, message*, elicitationId*, url*. The same
  elicitationId* stands in an elicitation/create for a page and in notifications/elicitation/complete.

**a2a 1.0** (names in JSON begin small and join words with a capital)
- Card: name*, description*, version*, supportedInterfaces*, capabilities* (extensions: uri, required), skills*,
  defaultInputModes*, defaultOutputModes*, securitySchemes, securityRequirements.
- Interface: url*, protocolBinding*, protocolVersion*, tenant. Skill: id*, name*, description*, tags*, inputModes,
  outputModes, securityRequirements. The tags and the four lists of modes hold texts, nothing else.
- securitySchemes: a name for each scheme; a Bearer token is httpAuthSecurityScheme with scheme* Bearer, a key is
  apiKeySecurityScheme with location* and name*; oauth2SecurityScheme has flows*, openIdConnectSecurityScheme has
  openIdConnectUrl*. Inside flows stands one of authorizationCode (authorizationUrl*, tokenUrl*, scopes*),
  clientCredentials (tokenUrl*, scopes*) and deviceCode (deviceAuthorizationUrl*, tokenUrl*, scopes*); scopes is an
  object. A requirement: schemes, a name of a scheme each, with list. The text
  does not say how several work together. W33 reads them as OpenAPI does: all schemes of one requirement are needed
  together, and of several requirements one is enough.
- SendMessage: params message*, configuration (returnImmediately, historyLength). Result: task or message.
- GetTask, CancelTask: params id*; GetTask also historyLength. Result: the task itself.
- Task: id*, contextId, status* (state*, message), artifacts, history, metadata. Artifact: artifactId*, parts*.
- Message: messageId*, role* (ROLE_USER or ROLE_AGENT, no other name), parts*, taskId, contextId. Part: one of text,
  raw, url (each a string) and data (any value); and mediaType, filename, metadata.
