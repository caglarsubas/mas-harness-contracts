"""Checks wire traces of the protocol pairs against docs/protocol-pairs.md (W01 to W42), its tables and
CON-PROTOCOL-001's rules.

usage: check_traces.py --tables DIR --form trace.schema.json TRACES.json [--rows]
For each trace: OK, FAULT with the first rule that it breaks, or UNJUDGED where the rules are silent or this file is.
Exit code 0: each trace is OK; 1: one is not; 2: this text; 3: nothing was judged: the file cannot be read, has not the
form, holds no trace, a step out of its place or two headers of one name in a message, or a table or the form has other
bytes. A header of an answer that no rule reads goes by without a word.
The tables are read as data: each row has a function under its id (letter of the pair, list, number). A row without a
function, a function without a row, and a table with other bytes than those read by the author are errors at the start.
Standard library only. Writes nothing.
A claim in mustNotGoOut is asked of the gates that judge a sending: it is wrong if a gate would let one through at or
after its time, anywhere in the trace as it stands.
Of a call's admission it judges the capability's name and the arguments (P20), the deadline (P55) and the registry's
word (P37), and nothing else: not the digest that the call names, allowedCapabilities, the capacity, the side effect,
the key or the endpoint's timeoutSeconds. If it cannot read the input schema, that one question stays open; if it
cannot read the output schema, the end hangs on that question, and the conversation is UNJUDGED.
A call starts from a manifest that a validation can have passed: one with a mark, a name or a schema that W16, W17 or
W34 keeps out is refused at the ask. If two capabilities have the call's remoteName and other schemas, no step says
which one is called, and the conversation is UNJUDGED.

Readings of the author that no rule states in these words:
R2 a cancel counts as stored when it is asked, so no new attempt goes out after it (P40); the form says it too;
R3 a restart does not show when the gateway went down: an end whose cause came before it was stored in time or is
   lost, whichever the trace says (P29, P38, P39); a DELETE that went out before it shows that it was stored, and so
   does anything that the gateway sent, for whatever call, after the last moment of the end;
R4 the reason of a lost health is HEALTH_LOST (P69), not the finding's word;
R5 a request that broke before its first byte may be cancelled (W31), and nobody has to;
R6 if no CANCEL goes out though W31 and W42 want it after a loss, the call has ended by then: so endsUntil is that time;
R7 a Retry-After that is a date and has no Date beside it is measured against our own clock (W08), and no step shows
   that clock. So it is judged only where every clock says the same: a date before 2026 has gone by, and one from 2100
   on is after each deadline. Any other is UNJUDGED;
R8 once the asking has ended by a TERMINAL state (W40), no answer to CancelTask opens it again;
R9 a noconnect step does not name its message: where a GetTask and a CancelTask may both go, it can be either's
   (W37), and what follows is right if it is right for one of the two. A try keeps the pace, as a sending does.
   Where it can be that of a reply or of the next step of a validation, or of the DELETE, it is UNJUDGED;
R10 where the steps leave two courses open, each is judged by itself, and the trace is right if it is right for one: a
   final answer within 1,000 ms after a request for input came before the rest was stored, or after it (P29, P35); a
   try after the handshake was given up is a further one of the handshake, or that of the DELETE (W26, W29); the
   retry of an event that was cut off counts, or it does not (W27); and a try at a time when a reply may go out (W30)
   and the GET is due, or the CANCEL or a step of the handshake may go out, is that of the one or of the other, and it
   is that of each reply that is owed;
R11 an error with the id null and one without an id are the same thing in each pair (W07).
"""
from __future__ import annotations

import hashlib
import json
import re
import sys
from email.utils import parsedate_to_datetime
from pathlib import Path
from urllib.parse import unquote, urlsplit

PAIRS = {"mcp-2026-07-28": "N", "mcp-2025-11-25": "O", "a2a-1.0": "A"}
PINS = {"N": "0bacc73729d724ee0a6cb56a92283f7aca774ffebd754b555d072c6d5a799032",
        "O": "e262d38aec3227a17131059e18837dd576c1db04315e8e351f802ced0bee9a90",
        "A": "6e3f6728cbadf8e50085b0b1b2db704ecb1ed121046052c096bbe0a28be96cab"}
FORM = "63504b8749fe910494bc5e5df31250d7e25034367f17100b2a666828ed9f38d0"  # trace.schema.json
LISTS = {"m": "messages", "x": "refused", "s": "states", "a": "answers", "c": "cancelAnswers", "v": "validation"}
MEANS = {"RESULT", "ERROR", "PROTOCOL_ERROR", "INPUT_REQUEST", "AUTH_REQUEST", "LOST", "NOTHING", "PROGRESS",
         "CANCEL_CONFIRMED", "by states", "RESULT with a part that cannot be translated"}
STORE, SOON, PACE, MAX_OUTPUT, LONGEST = 1000, 1000, 1000, 8388608, 300000
NEVER = 10 ** 12
SHOWS = "out", "noconnect", "close", "restart"
REMOTE_NAME = re.compile(r"[A-Za-z0-9][A-Za-z0-9_./-]{0,127}")
DIALECT = "https://json-schema.org/draft/2020-12/schema"
META = "io.modelcontextprotocol/"
CARD = "/.well-known/agent-card.json"


class Fault(Exception):
    def __init__(self, rule, text):
        super().__init__(rule, text)
        self.rule, self.text = rule, text


class Unjudged(Exception):
    pass


# --------------------------------------------------------------------------------------------------- JSON and schemas
def once(items):
    if len({k for k, _ in items}) != len(items):
        raise ValueError("a member twice")
    return dict(items)


def no_number(word):
    raise ValueError(word)


def finite(text):
    value = float(text)
    if value in (float("inf"), float("-inf")):
        raise ValueError(text)
    return value


def strict(text):
    return json.loads(text, object_pairs_hook=once, parse_constant=no_number, parse_float=finite)


def norm(v):
    if isinstance(v, float) and v.is_integer():
        return int(v)
    if isinstance(v, dict):
        return {k: norm(x) for k, x in v.items()}
    return [norm(x) for x in v] if isinstance(v, list) else v


def canon(v):
    return json.dumps(norm(v), sort_keys=True, separators=(",", ":"))


def same(a, b):
    return canon(a) == canon(b)


SILENT = {"$schema", "$id", "$defs", "$comment", "title", "description", "default", "examples", "format", "deprecated",
          "readOnly", "writeOnly", "$anchor"}
TYPES = {"object": dict, "array": list, "string": str, "boolean": bool, "null": type(None)}


def is_type(v, name):
    if name in ("integer", "number"):
        return type(v) is int or type(v) is float and (name == "number" or v.is_integer())
    return isinstance(v, TYPES[name])


def fits(v, s, root):
    """Whether v fits the schema s. What cannot be read here is never passed over: UNJUDGED. That is a keyword that is
    not known, a pattern that pattern() does not take, an $id below the root (that is a document of its own, and a
    reference in it means something else), a pointer that leads nowhere, or a depth that it cannot follow."""
    try:
        if any(holds_id(x) for x in (inner_schemas(root) if isinstance(root, dict) else ())):
            raise Unjudged("a schema with an $id below its root")
        return fits_in(v, s, root)
    except (re.error, KeyError, IndexError, TypeError, ValueError, AttributeError, OverflowError, RecursionError) as e:
        raise Unjudged("a schema that the checker cannot read: %s" % type(e).__name__) from None


def pointed(ref, root):
    """What a reference inside the document names (RFC 6901, section 6): the percent signs first, then the parts."""
    if not ref.startswith("#") or re.search(r"%(?![0-9A-Fa-f]{2})", ref):
        raise Unjudged("a schema with the reference " + ref)
    path, whole = unquote(ref[1:], errors="strict"), root
    if path and path[0] != "/" or re.search(r"~(?![01])", path):
        raise Unjudged("a schema with the anchor " + ref)
    for part in path.split("/")[1:]:
        if isinstance(root, list) and not re.fullmatch(r"0|[1-9][0-9]*", part):
            raise Unjudged("a schema with the pointer " + ref)
        root = root[int(part) if isinstance(root, list) else part.replace("~1", "/").replace("~0", "~")]
        if isinstance(root, dict) and isinstance(root.get("$id"), str):
            raise Unjudged("a schema with an $id below its root")
    if root is not whole and holds_id(root):  # a place where fits() did not look, such as one in examples
        raise Unjudged("a schema with an $id below its root")
    return root


def holds_id(s):
    return isinstance(s, dict) and ("$id" in s or any(holds_id(x) for x in inner_schemas(s)))


SPACE = r"\t\n\x0b\x0c\r \xa0\u1680\u2000-\u200a\u2028\u2029\u202f\u205f\u3000\ufeff"  # what \s takes in ECMA-262
ESCAPE = r"\\(?:[dDwWsStnrfv^$\\.*+?()\[\]{}|/]|x[0-9A-Fa-f]{2}|u[0-9A-Fa-f]{4})"
IN_SET = re.compile(ESCAPE + r"|\\-|[^\]\\]", re.S)
TOKEN = re.compile(r"(?P<count>(?:[*+?]|\{[0-9]+(?:,[0-9]*)?\})\??)|(?P<open>\((?:\?[:=!])?(?!\?))|(?P<close>\))"
                   r"|(?P<edge>\^|\$|\\[bB])|(?P<bar>\|)|(?P<dot>\.)|\[(?P<no>\^|(?!\^))(?P<set>(?:%s)+)\]"
                   r"|(?P<one>%s|[^\\\[\]{}()])" % (IN_SET.pattern, ESCAPE), re.S)
KNOWN = {}


def pattern(p):
    """The pattern p as Python has to read it to say what ECMA-262 says with the flag u, the dialect that JSON Schema
    names. Only what is known to mean the same is taken; whatever else a pattern holds is UNJUDGED."""
    if p not in KNOWN:
        KNOWN[p] = re.compile(as_python(p), re.ASCII)
    return KNOWN[p]


def as_python(p):
    unsure = Unjudged("a schema with the pattern %a" % p)
    if re.search("[\ud800-\udfff]", p):
        raise unsure

    def one(word, inside=False):
        if len(word) == 1:
            return re.escape(word)
        if word[1] in "sS":
            if inside and word[1] == "S":
                raise unsure
            return SPACE if inside else "[%s%s]" % ("^" * (word[1] == "S"), SPACE)
        if word[1] == "u" and 0xD800 <= int(word[2:], 16) < 0xE000:
            raise unsure
        return word if word[1].isalpha() else re.escape(word[1])

    out, groups, last, at = [], [], None, 0  # last: where in out the piece begins that a count may follow
    while at < len(p):
        m = TOKEN.match(p, at)
        if m is None:
            raise unsure
        kind, word, at, here = m.lastgroup, m[0], m.end(), len(out)
        if kind == "count":
            # a turn of a loop that takes no sign: the two do not go on in the same way
            if last is None or word[0] != "?" and re.fullmatch("".join(out[last:]), "", re.ASCII):
                raise unsure
            out.append(word)
            last = None
        elif kind == "open":
            groups.append((here, word[-1] not in "=!"))
            out.append("(?:" if word == "(" else word)
            last = None
        elif kind == "close":
            if not groups:
                raise unsure
            start, counted = groups.pop()
            out.append(")")
            last = start if counted else None
        elif kind in ("edge", "bar"):
            out.append({"$": r"\Z", r"\B": r"(?!\b)"}.get(word, word))
            last = None
        elif kind == "set":
            parts, text = IN_SET.findall(m["set"]), ""
            while parts:
                if len(parts) > 2 and parts[1] == "-":
                    if any(len(x) == 2 and x[1] in "dDwWsS" for x in (parts[0], parts[2])):
                        raise unsure
                    text += one(parts[0], True) + "-" + one(parts[2], True)
                    del parts[:3]
                else:
                    text += one(parts.pop(0), True)
            out.append("[%s%s]" % (m["no"], text))
            last = here
        else:
            out.append(r"[^\n\r\u2028\u2029]" if kind == "dot" else one(word))
            last = here
    if groups:
        raise unsure
    return "".join(out)


def fits_in(v, s, root):
    if isinstance(s, bool):
        return s
    number, obj, arr, text = type(v) in (int, float), isinstance(v, dict), isinstance(v, list), isinstance(v, str)
    for word, want in s.items():
        if word in SILENT:
            continue
        if word == "$ref":
            good = fits_in(v, pointed(want, root), root)
        elif word == "type":
            good = any(is_type(v, n) for n in (want if isinstance(want, list) else [want]))
        elif word in ("const", "enum"):
            good = any(same(v, e) for e in (want if word == "enum" else [want]))
        elif word in ("minimum", "maximum", "exclusiveMinimum", "exclusiveMaximum"):
            good = not number or {"minimum": v >= want, "maximum": v <= want, "exclusiveMinimum": v > want,
                                  "exclusiveMaximum": v < want}[word]
        elif word in ("minLength", "maxLength", "minItems", "maxItems", "minProperties", "maxProperties"):
            mine = {"Length": text, "Items": arr, "Properties": obj}[word[3:]]
            good = not mine or (len(v) >= want if word.startswith("min") else len(v) <= want)
        elif word == "pattern":
            good = not text or pattern(want).search(v) is not None
        elif word == "uniqueItems":
            good = not (want and arr) or len({canon(x) for x in v}) == len(v)
        elif word == "required":
            good = not obj or all(k in v for k in want)
        elif word == "properties":
            good = not obj or all(fits_in(v[k], p, root) for k, p in want.items() if k in v)
        elif word == "additionalProperties":
            if "patternProperties" in s:
                raise Unjudged("a schema with patternProperties")
            good = not obj or all(fits_in(x, want, root) for k, x in v.items() if k not in s.get("properties", {}))
        elif word == "items":
            if "prefixItems" in s:
                raise Unjudged("a schema with prefixItems")
            good = not arr or all(fits_in(x, want, root) for x in v)
        elif word in ("allOf", "anyOf", "oneOf"):
            n = sum(fits_in(v, p, root) for p in want)
            good = {"allOf": n == len(want), "anyOf": n > 0, "oneOf": n == 1}[word]
        elif word == "not":
            good = not fits_in(v, want, root)
        else:
            raise Unjudged("a schema with the keyword " + word)
        if not good:
            return False
    return True


def schema_refused(s):
    """W17: another dialect, or a reference that does not begin with #."""
    if not isinstance(s, dict):
        return False
    if s.get("$schema", DIALECT) not in (DIALECT, DIALECT + "#"):
        return True
    if any(word in s and not str(s[word]).startswith("#") for word in ("$ref", "$dynamicRef")):
        return True
    return any(schema_refused(x) for x in inner_schemas(s))


def inner_schemas(s):
    """The schemas inside s. A name inside properties and a value inside enum or const is no keyword."""
    for word, x in s.items():
        if word in ("properties", "patternProperties", "$defs", "definitions", "dependentSchemas", "dependencies"):
            yield from x.values() if isinstance(x, dict) else ()
        elif word not in ("enum", "const", "default", "examples", "required", "dependentRequired", "$vocabulary"):
            yield from x if isinstance(x, list) else [x]


def holds_key(s, key):
    """W16: whether a schema has the mark as a keyword, at whatever depth."""
    return isinstance(s, dict) and (key in s or any(holds_key(x, key) for x in inner_schemas(s)))


# ------------------------------------------------------------------------------------ the text's forms (names only)
def media(text):
    """A media type without its parameters. Capitals make no difference in it."""
    return text.partition(";")[0].strip().lower()


def shape(v, need, may=()):
    """need and may: (name, type) pairs. Members that are not named are no fault."""
    return isinstance(v, dict) and all(k in v and is_type(v[k], t) for k, t in need) \
        and all(k not in v or is_type(v[k], t) for k, t in may)


ITEM = {"text": (("text", "string"),), "image": (("data", "string"), ("mimeType", "string")),
        "audio": (("data", "string"), ("mimeType", "string")), "resource_link": (("name", "string"), ("uri", "string")),
        "resource": (("resource", "object"),)}


def call_form(r, letter):
    more = [("structuredContent", "object")] if letter == "O" else []
    if not shape(r, [("content", "array")], [("isError", "boolean")] + more):
        return False
    for item in r["content"]:
        if not shape(item, [("type", "string")]) or not shape(item, ITEM.get(item["type"], ())):
            return False
        if item["type"] == "resource":
            inner = item["resource"]
            if not shape(inner, [("uri", "string")], [("text", "string"), ("blob", "string")]) \
                    or not {"text", "blob"} & set(inner):
                return False
    return True


def tool_form(x, letter):
    more = [("execution", "object")] if letter == "O" else []  # N has no such member
    return shape(x, [("name", "string"), ("inputSchema", "object")],
                 [("outputSchema", "object"), ("annotations", "object")] + more) \
        and x["inputSchema"].get("type") == "object" \
        and shape(x.get("annotations", {}), (), [("readOnlyHint", "boolean")]) \
        and (not more or x.get("execution", {}).get("taskSupport", "optional") in ("forbidden", "optional", "required"))


def list_form(r, names, letter):
    """W18: of an entry that the manifest does not name, only the name is read."""
    return shape(r, [("tools", "array")], [("nextCursor", "string")]) \
        and all(shape(x, [("name", "string")]) and (x["name"] not in names or tool_form(x, letter)) for x in r["tools"])


FOUR = ("text", "raw", "url", "data")


def parts_form(v):
    return all(shape(p, (), [(k, "string") for k in FOUR[:3]]) and sum(k in p for k in FOUR) < 2 for p in v)


def message_form(m):
    return shape(m, [("messageId", "string"), ("role", "string"), ("parts", "array")]) \
        and m["role"] in ("ROLE_USER", "ROLE_AGENT") and parts_form(m["parts"])


def task_form(x):
    if not shape(x, [("id", "string"), ("status", "object")], [("artifacts", "array"), ("history", "array")]):
        return False
    status = x["status"]
    return shape(status, [("state", "string")]) and ("message" not in status or message_form(status["message"])) \
        and all(shape(a, [("artifactId", "string"), ("parts", "array")]) and parts_form(a["parts"])
                for a in x.get("artifacts", []))


def texts(v):
    return all(isinstance(x, str) for x in v)


def needs_form(v):
    """W33: each requirement, and of each scheme that it names the list."""
    return all(shape(n, (), [("schemes", "object")]) and all(shape(x, (), [("list", "array")])
                                                              and texts(x.get("list", []))
                                                              for x in n.get("schemes", {}).values()) for n in v)


def scheme_form(s):
    """Of a security scheme only what W33 reads."""
    kinds = "httpAuthSecurityScheme", "oauth2SecurityScheme", "openIdConnectSecurityScheme"
    return shape(s, (), [(k, "object") for k in kinds]) \
        and (kinds[0] not in s or shape(s[kinds[0]], [("scheme", "string")]))


def card_form(c):
    if not shape(c, [("name", "string"), ("description", "string"), ("version", "string"),
                     ("supportedInterfaces", "array"), ("capabilities", "object"), ("skills", "array"),
                     ("defaultInputModes", "array"), ("defaultOutputModes", "array")],
                 [("securitySchemes", "object"), ("securityRequirements", "array")]):
        return False
    one = [("url", "string"), ("protocolBinding", "string"), ("protocolVersion", "string")]
    skill = [("id", "string"), ("name", "string"), ("description", "string"), ("tags", "array")]
    more = [("inputModes", "array"), ("outputModes", "array"), ("securityRequirements", "array")]
    return all(shape(i, one, [("tenant", "string")]) for i in c["supportedInterfaces"]) \
        and all(shape(s, skill, more) and texts(s["tags"] + s.get("inputModes", []) + s.get("outputModes", []))
                and needs_form(s.get("securityRequirements", [])) for s in c["skills"]) \
        and texts(c["defaultInputModes"] + c["defaultOutputModes"]) and needs_form(c.get("securityRequirements", [])) \
        and all(scheme_form(s) for s in c.get("securitySchemes", {}).values()) \
        and shape(c["capabilities"], [], [("extensions", "array")]) \
        and all(shape(e, [("uri", "string")], [("required", "boolean")])
                for e in c["capabilities"].get("extensions", []))


def result_form(letter, kind, r, names=()):
    if kind == "send":
        return isinstance(r, dict) and ("task" not in r or task_form(r["task"])) \
            and ("message" not in r or message_form(r["message"]))
    if letter == "A":
        return kind == "probe" or task_form(r)
    if not isinstance(r, dict):
        return False
    if kind == "discover":  # so here: the list of revisions is judged before the rest of the form (row 1)
        if not shape(r, [("supportedVersions", "array")]) or "2026-07-28" not in r["supportedVersions"]:
            return "supportedVersions" in r and isinstance(r["supportedVersions"], list)
    if letter == "N":
        final = r.get("resultType", "complete") == "complete"
        if kind != "call" and not final:
            return False
        if not final:
            return r["resultType"] != "input_required" or "inputRequests" in r or isinstance(r.get("requestState"), str)
    if kind == "init":  # another revision is judged before the rest of the form (table, row 1 before the last)
        return shape(r, [("protocolVersion", "string")]) and (r["protocolVersion"] != "2025-11-25" or shape(
            r, [("capabilities", "object"), ("serverInfo", "object")])
            and shape(r["serverInfo"], [("name", "string"), ("version", "string")])
            and shape(r["capabilities"], (), [("tools", "object")]))
    if kind == "discover":
        return shape(r, [("supportedVersions", "array"), ("capabilities", "object")]) \
            and shape(r["capabilities"], (), [("tools", "object")])
    return list_form(r, names, letter) if kind == "list" else call_form(r, letter)


# --------------------------------------------------------------------------------------------- one request, one arrival
class Fact:
    """What one step brings to one request. got: MINE its answer, WRONG its answer in a wrong form (W08),
    OTHER something else, BAD no message at all, EMPTY."""

    def __init__(self, ex, on, t, got=None, msg=None, how=None, why=None):
        self.ex, self.on, self.t, self.got, self.msg, self.how, self.why = ex, on, t, got, msg, how, why
        self.status, self.headers, self.stream, self.kind = ex.status, ex.headers, ex.stream, ex.kind


class Exchange:
    """A request and, for O, each GET that takes its stream up again."""

    def __init__(self, talk, kind, rid, t, http, session=False, cursor=None):
        self.talk, self.kind, self.id, self.t, self.http, self.cursor = talk, kind, rid, t, http, cursor
        self.with_session, self.last_id, self.retry, self.broke, self.over = session, None, 0, None, False
        self.resumed, self.sid = False, talk.session
        self.fresh()

    def fresh(self):
        self.status, self.headers, self.stream, self.whole = None, {}, False, False

    def resumable(self):
        """W27: only a stream that came with 2xx is taken up again, and only with a good last id."""
        return self.status is not None and 200 <= self.status < 300 and isinstance(self.last_id, str) \
            and re.fullmatch(r"[ -~]{1,256}", self.last_id) is not None

    def meant(self, v):
        """W09: only an answer to our request has to have the text's form."""
        if not isinstance(v, dict) or "method" in v:
            return False
        return "error" in v if v.get("id") is None else type(v["id"]) is type(self.id) and v["id"] == self.id

    def read(self, content):
        """What came, and its JSON; BAD has it in a list of one, and None if it is not strict JSON."""
        if content is None:
            return "EMPTY", None
        try:
            v = content["json"] if content["form"] == "JSON" else strict(content["raw"])
        except (ValueError, RecursionError):
            return "BAD", None
        if self.kind == "card":
            if not card_form(v):
                return "BAD", [v]
            # W14: with another status than 2xx the status decides
            return ("MINE", {"result": v}) if 200 <= self.status < 300 else ("OTHER", {})
        if not isinstance(v, dict):
            return "BAD", [v]
        good = v.get("jsonrpc") == "2.0"
        if "method" in v:
            good = good and isinstance(v["method"], str) and type(v.get("id", 0)) in (int, str)
            return ("OTHER", v) if good else ("BAD", [v])
        if ("result" in v) == ("error" in v):
            return "BAD", [v]
        if "error" in v:
            good = good and shape(v["error"], [("code", "integer"), ("message", "string")])
        if v.get("id") is None:
            if "result" in v:
                return "BAD", [v]
            late = self.status is not None and (self.status in (408, 429) or self.status >= 500)
            return ("OTHER", {}) if late else ("MINE", v) if good else ("WRONG", v)
        if type(v["id"]) is not type(self.id) or v["id"] != self.id:
            return "OTHER", {}
        if "result" in v and self.kind in ("call", "list", "init", "discover", "send", "get", "probe"):
            names = [c["remoteName"] for c in self.talk.given["capabilities"]]
            good = good and result_form(self.talk.letter, self.kind, v["result"], names)
        return ("MINE", v) if good else ("WRONG", v)

    def feed(self, s, later):
        k, t = s["kind"], s["t"]
        if k == "status":
            if self.status is not None:
                raise Fault("FORM", "a second status for " + s["http"])
            if s["status"] < 200:
                raise Unjudged("a status below 200")
            self.status = s["status"]
            self.headers = {n.lower(): v for n, v in s["headers"].items()}
            self.stream = media(self.headers.get("content-type", "")) == "text/event-stream" \
                or any(x["kind"] in ("event", "comment") for x in later)
            return [Fact(self, "status", t)]
        if k == "end":
            if self.whole:
                return []
            return [Fact(self, "end", t, how=s["how"])]
        if self.status is None:
            raise Fault("FORM", "a body or an event before the status")
        if k == "comment":
            return []
        content = s["content"]
        cut = bool(later) and later[0]["kind"] == "end" and later[0]["how"] != "CLOSED" \
            and (k == "body" or content is not None and content["form"] == "RAW")
        if k == "event":
            self.last_id = self.last_id if s["id"] is None or cut else s["id"]  # W27: the id of a whole event
            if s["retry"] is not None and (not cut or self.talk.env.other_course()):  # R10
                self.retry = s["retry"]
        if cut:
            return []  # W09, no answer
        self.whole = self.whole or k == "body"
        got, v = self.read(content)
        if k == "event" and got == "BAD" and (v is not None and not self.meant(v[0]) or not 200 <= self.status < 300):
            got, v = "OTHER", {}  # W08 goes first: with another status its row decides at the stream's end
        return [Fact(self, k, t, got, v)]


# ------------------------------------------------------------------------------------------- the rows' small functions
# a parameter of a challenge, or else a text in quotes, open or closed
CHALLENGE = re.compile(r"([!#$%&'*+.^_`|~\w-]+)[ \t]*=[ \t]*(?:\"((?:[^\"\\]|\\.)*)\"|([^\s\",]+))"
                       r"|\"(?:[^\"\\]|\\.)*(?:\"|$)", re.ASCII | re.S)


def challenge_error(text):
    """The parameter error of a challenge. What stands inside the quotes of another one is not looked at."""
    for m in CHALLENGE.finditer(text):
        if m[1] and m[1].lower() == "error":
            return m[3] if m[2] is None else re.sub(r"\\(.)", r"\1", m[2], flags=re.S)
    return None


def auth(f):
    return f.on == "status" and (f.status == 401 or f.status == 403 and challenge_error(
        f.headers.get("www-authenticate", "")) == "insufficient_scope")


def result(f):
    return f.msg["result"] if f.got == "MINE" and "result" in f.msg else None


def has_result(f):  # a result of null is one too
    return f.got == "MINE" and "result" in f.msg


def code(f):
    return f.msg["error"]["code"] if f.got == "MINE" and "error" in f.msg else None


def none(f):
    return f.got not in ("MINE", "WRONG")


def whole(f):  # W08: a stream that ends in good order is a whole body too, but for 2xx
    return f.on == "body" or f.on == "end" and f.how == "CLOSED" and f.status is not None \
        and (not f.stream or f.status >= 300)


def decides(f):  # an event that would decide the step or the call
    return f.on == "event" and f.got in ("MINE", "WRONG", "BAD")


def redirect(f):  # W14: from what its stream answers, or from its whole body
    return f.status is not None and 300 <= f.status < 400 and (whole(f) or decides(f))


def again(f):
    return f.on in ("body", "end") and none(f) and f.status is not None and (f.status in (408, 429) or f.status >= 500)


def other4(f):
    return whole(f) and none(f) and 400 <= f.status < 500 and f.status not in (408, 429)


def holds_none(f):
    return whole(f) and none(f) and 200 <= f.status < 400


def broke(f):
    return f.on == "noconnect" or f.on == "end" and none(f) and not whole(f) and not again(f)


def bad(f):
    return f.got in ("BAD", "WRONG")


def empty(f):
    return f.on == "event" and f.got == "EMPTY"


def kind_of(r):  # N, W25
    return None if r is None else r.get("resultType", "complete")


def final(f, wrong):
    r = result(f)
    done = r is not None and (f.ex.talk.letter == "O" or kind_of(r) == "complete")  # W25: resultType is N's alone
    return done and (r.get("isError") is True) == wrong


def get_refused(f):
    """401 and 403 count from the header lines, any other status from 300 on with its body, whole or cut off (W08)."""
    if not f.ex.resumed:
        return False
    if f.on == "status":
        return f.status in (401, 403) or f.status < 300 and not f.stream
    return f.on == "noconnect" or (f.on in ("body", "end") or decides(f)) and (f.status is None or f.status >= 300)


def refuses(f):  # O and a2a, the answer to the CANCEL: every 401 and 403 counts from the header lines (W08)
    return 400 <= (f.status or 0) < 500 and f.status not in (408, 429) \
        and (f.on == "status" if f.status in (401, 403) else whole(f))


def no_word(f):  # O, the answer to the CANCEL
    return f.on in ("body", "end", "noconnect") and not refuses(f) and (f.status is None or f.status >= 300)


def inside(v, name):  # a member that is an object; else one without members
    v = v.get(name) if isinstance(v, dict) else None
    return v if isinstance(v, dict) else {}


def one(name):  # a message by its method, out or in
    def test(o):
        body = o.get("body")
        return isinstance(body, dict) and body.get("method") == name
    test.names = name
    return test


def http_out(method, header=None, there=True):
    return lambda o: o.get("method") == method and (header is None or (header in o["headers"]) == there)


def wanted(name):  # N: a request inside input_required
    def test(o):
        return o.get("wanted") == name
    test.names = name
    return test


def task_of(f):
    r = result(f)
    return r["task"] if f.kind == "send" and isinstance(r, dict) and "task" in r else r


def both_or_neither(f):
    r = result(f)
    if r is None:
        return False
    if f.kind == "send":
        return ("task" in r) == ("message" in r)
    return f.kind == "get" and r["id"] != f.ex.talk.task_id


def ask_again(f):  # a2a: the far side's own trouble says nothing of the task
    return f.kind == "get" and code(f) == -32603


def cancelled_task(f, states):
    r = result(f)
    return r is not None and task_form(r) and r["id"] == f.ex.talk.task_id \
        and r["status"]["state"] in ["TASK_STATE_" + s for s in states]


UNKNOWN = -32001, -32602  # W33: the random id is not known, or has not that agent's form


def lost_step(f):
    """LOST by any rule, at a step of a validation. A stream that can be taken up again is not lost (W27)."""
    if f.ex.resumed and get_refused(f):
        return True
    return again(f) or broke(f) and not (f.on == "end" and f.ex.talk.letter == "O" and f.ex.resumable())


def common(f):
    if f.why == "ADDRESS_NOT_ALLOWED" or redirect(f):
        return "ADDRESS_REFUSED"
    if f.on == "status" and f.status in (401, 403) and f.kind != "card" or f.why == "CERTIFICATE":
        return "IDENTITY_MISMATCH"
    return "ENDPOINT_UNREACHABLE" if lost_step(f) else None


def last_row(f):
    if f.kind == "probe" and code(f) in UNKNOWN:
        return None
    return "SCHEMA_MISMATCH" if code(f) is not None or other4(f) or bad(f) or holds_none(f) else None


def when(word, test):
    return lambda f: word if test(f) else None


def lacks_tools(kind):
    return when("MANIFEST_MISMATCH", lambda f: f.kind == kind and result(f) is not None
                and "tools" not in result(f)["capabilities"])


def at_card(word, test):
    return when(word, lambda f: f.kind == "card" and result(f) is not None and test(result(f), f.ex.talk))


def entry(card):
    return next((i for i in card["supportedInterfaces"]
                 if i["protocolBinding"] == "JSONRPC" and i["protocolVersion"] == "1.0"), None)


def address(url):
    """W33: scheme and host in small letters, the default port filled in, the path as it is; an empty query or fragment
    is none. None: it cannot be read, so it is another address."""
    try:
        u = urlsplit(url)
        port = {"https": 443, "http": 80}.get(u.scheme) if u.port is None else u.port
    except ValueError:
        return None
    if re.search(r"[^!-~]", url):  # urlsplit drops some of these without a word
        return None
    return u.scheme, u.hostname, port, u.path, u.query, u.username, u.password, u.fragment


def skill_of(card, talk):
    names = [c["remoteName"] for c in talk.given["capabilities"]]
    return next((s for s in card["skills"] if len(names) == 1 and s["id"] == names[0]), None)


def schema_unfit(card, talk):  # W17: no list shows the schemas of a2a, so the manifest's own are looked at
    return any(schema_refused(c[k]) for c in talk.given["capabilities"] for k in ("inputSchema", "outputSchema"))


def bearer_meets(card, needs):
    schemes = card.get("securitySchemes", {})

    def is_bearer(name):  # W33: HTTP Bearer, OAuth 2 or OpenID Connect
        s = schemes.get(name)
        if not isinstance(s, dict):
            return False
        inner = s.get("httpAuthSecurityScheme")
        return isinstance(inner, dict) and str(inner.get("scheme", "")).lower() == "bearer" \
            or any(isinstance(s.get(k), dict) for k in ("oauth2SecurityScheme", "openIdConnectSecurityScheme"))
    return not needs or any(all(is_bearer(n) for n in need.get("schemes", {})) for need in needs)


def auth_lost(card, talk):
    skill = skill_of(card, talk) or {}
    return not (bearer_meets(card, card.get("securityRequirements"))
                and bearer_meets(card, skill.get("securityRequirements")))


def skill_wrong(card, talk):
    skill = skill_of(card, talk)
    return skill is None or REMOTE_NAME.fullmatch(skill["id"]) is None \
        or "application/json" not in [str(x).lower() for x in skill.get("inputModes") or card["defaultInputModes"]]


ROWS = {
    # mcp 2026-07-28
    "N.m00": one("server/discover"), "N.m01": one("tools/list"), "N.m02": one("tools/call"),
    "N.m03": lambda o: o.get("kind") == "close", "N.m04": one("notifications/progress"),
    "N.m05": one("notifications/message"),
    "N.x00": one("initialize"), "N.x01": one("notifications/cancelled"), "N.x02": one("subscriptions/listen"),
    "N.x03": one("prompts/list"), "N.x04": one("prompts/get"), "N.x05": one("resources/list"),
    "N.x06": one("resources/templates/list"), "N.x07": one("resources/read"), "N.x08": one("completion/complete"),
    "N.x09": wanted("roots/list"), "N.x10": wanted("sampling/createMessage"), "N.x11": wanted("elicitation/create"),
    "N.x12": lambda o: isinstance(o.get("body"), dict) and "id" in o["body"] and "method" in o["body"] and o.get("in"),
    "N.x13": one("notifications/tools/list_changed"), "N.x14": one("notifications/prompts/list_changed"),
    "N.x15": one("notifications/resources/list_changed"), "N.x16": one("notifications/resources/updated"),
    "N.x17": one("notifications/subscriptions/acknowledged"), "N.x18": lambda o: "resultType" in o,
    "N.x19": lambda o: "tool" in o and holds_key(o["tool"]["inputSchema"], "x-mcp-header"),
    "N.a00": auth, "N.a01": lambda f: final(f, False), "N.a02": lambda f: final(f, True),
    "N.a03": lambda f: kind_of(result(f)) == "input_required" and "inputRequests" in result(f),
    "N.a04": lambda f: kind_of(result(f)) == "input_required",
    "N.a05": lambda f: result(f) is not None and kind_of(result(f)) not in ("complete", "input_required"),
    "N.a06": lambda f: code(f) == -32042, "N.a07": lambda f: code(f) is not None, "N.a08": empty, "N.a09": again,
    "N.a10": other4, "N.a11": holds_none, "N.a12": bad, "N.a13": broke,
    "N.c00": lambda f: True,
    "N.v00": common,
    "N.v01": when("REVISION_REFUSED", lambda f: f.kind == "discover" and (
        code(f) in (-32022, -32601) or result(f) is not None and "2026-07-28" not in result(f)["supportedVersions"])),
    "N.v02": lacks_tools("discover"),
    "N.v03": when("SCHEMA_MISMATCH", lambda f: f.kind == "list" and bad(f)),
    "N.v04": lambda f: f.ex.talk.against_list(f), "N.v05": last_row,
    # mcp 2025-11-25
    "O.m00": one("initialize"), "O.m01": one("notifications/initialized"), "O.m02": one("tools/list"),
    "O.m03": one("tools/call"), "O.m04": http_out("GET", "last-event-id"), "O.m05": one("notifications/cancelled"),
    "O.m06": http_out("DELETE", "mcp-session-id"), "O.m07": lambda o: bool(o.get("in")) and one("ping")(o),
    "O.m08": one("notifications/progress"), "O.m09": one("notifications/message"),
    "O.m10": one("notifications/tools/list_changed"),
    "O.x00": lambda o: not o.get("in") and one("ping")(o), "O.x01": http_out("GET", "last-event-id", False),
    "O.x02": one("logging/setLevel"), "O.x03": one("prompts/list"), "O.x04": one("prompts/get"),
    "O.x05": one("resources/list"), "O.x06": one("resources/templates/list"), "O.x07": one("resources/read"),
    "O.x08": one("resources/subscribe"), "O.x09": one("resources/unsubscribe"), "O.x10": one("completion/complete"),
    "O.x11": one("tasks/get"), "O.x12": one("tasks/result"), "O.x13": one("tasks/list"), "O.x14": one("tasks/cancel"),
    "O.x15": one("roots/list"), "O.x16": one("sampling/createMessage"), "O.x17": one("elicitation/create"),
    "O.x18": one("notifications/prompts/list_changed"), "O.x19": one("notifications/resources/list_changed"),
    "O.x20": one("notifications/resources/updated"), "O.x21": one("notifications/elicitation/complete"),
    "O.x22": one("notifications/tasks/status"), "O.x23": one("notifications/roots/list_changed"),
    "O.x24": lambda o: "tool" in o and o["tool"].get("execution", {}).get("taskSupport") == "required",
    "O.a00": get_refused,
    "O.a01": lambda f: f.kind == "reply" and (f.on == "status" and not 200 <= f.status < 300
                                              or f.on in ("end", "noconnect") and f.status is None),
    "O.a02": auth, "O.a03": lambda f: final(f, False), "O.a04": lambda f: final(f, True),
    "O.a05": lambda f: code(f) == -32042, "O.a06": lambda f: code(f) is not None,
    "O.a07": lambda f: whole(f) and none(f) and f.status == 404 and f.ex.with_session, "O.a08": empty, "O.a09": again,
    "O.a10": other4, "O.a11": holds_none, "O.a12": bad, "O.a13": lambda f: broke(f) and f.ex.resumable(),
    "O.a14": broke,
    "O.c00": lambda f: f.on == "status" and 200 <= f.status < 300, "O.c01": no_word,
    "O.c02": refuses, "O.c03": lambda f: f.kind == "call",
    "O.v00": common,
    "O.v01": when("REVISION_REFUSED", lambda f: f.kind == "init" and (
        code(f) == -32602 or result(f) is not None and result(f)["protocolVersion"] != "2025-11-25")),
    "O.v02": lacks_tools("init"),
    "O.v03": when("SCHEMA_MISMATCH", lambda f: f.kind == "list" and bad(f)),
    "O.v04": lambda f: f.ex.talk.against_list(f), "O.v05": when("NOTHING", lambda f: f.kind == "delete"),
    "O.v06": last_row,
    # a2a 1.0
    "A.m00": lambda o: o.get("method") == "GET" and urlsplit(o["url"]).path == CARD, "A.m01": one("SendMessage"),
    "A.m02": one("GetTask"), "A.m03": one("CancelTask"),
    "A.x00": one("SendStreamingMessage"), "A.x01": one("SubscribeToTask"), "A.x02": one("ListTasks"),
    "A.x03": one("CreateTaskPushNotificationConfig"), "A.x04": one("GetTaskPushNotificationConfig"),
    "A.x05": one("ListTaskPushNotificationConfigs"), "A.x06": one("DeleteTaskPushNotificationConfig"),
    "A.x07": one("GetExtendedAgentCard"), "A.x08": lambda o: "a2a-extensions" in o.get("headers", {}),
    "A.x09": lambda o: "card" in o and not any(i["protocolBinding"] == "JSONRPC"
                                               for i in o["card"]["supportedInterfaces"]),
    "A.x10": lambda o: bool("card" in o and (entry(o["card"]) or {}).get("tenant"))
    or "tenant" in inside(o.get("body"), "params"),
    "A.x11": lambda o: one("SendMessage")(o) and "taskId" in inside(inside(o["body"], "params"), "message"),
    "A.a00": auth, "A.a01": both_or_neither, "A.a02": lambda f: result(f) is not None and task_form(task_of(f)),
    "A.a03": lambda f: f.kind == "send" and result(f) is not None and "message" in result(f),
    "A.a04": lambda f: f.kind == "get" and code(f) == -32001, "A.a05": lambda f: code(f) is not None
    and not ask_again(f),
    "A.a06": lambda f: ask_again(f) or f.kind == "get" and (again(f) or broke(f)), "A.a07": again, "A.a08": other4,
    "A.a09": holds_none, "A.a10": bad, "A.a11": lambda f: f.kind == "send" and broke(f),
    "A.c00": lambda f: cancelled_task(f, ["CANCELED"]),
    "A.c01": lambda f: cancelled_task(f, ["SUBMITTED", "WORKING", "INPUT_REQUIRED", "AUTH_REQUIRED"]),
    "A.c02": lambda f: cancelled_task(f, ["COMPLETED", "FAILED", "REJECTED"]),
    "A.c03": lambda f: code(f) in (-32004, -32601), "A.c04": lambda f: code(f) is not None,
    "A.c05": lambda f: again(f) or broke(f) or whole(f) and none(f) and 300 <= f.status < 400,
    "A.c06": lambda f: refuses(f) and (f.on == "status" or none(f)),
    "A.c07": lambda f: f.on in ("body", "end") or decides(f),
    "A.v00": common, "A.v01": when("SCHEMA_MISMATCH", lambda f: f.kind == "card" and bad(f)),
    "A.v02": at_card("REVISION_REFUSED", lambda c, k: entry(c) is None),
    "A.v03": at_card("ADDRESS_REFUSED", lambda c, k: bool(entry(c).get("tenant"))
                     or address(entry(c)["url"]) != address(k.given["url"])),
    "A.v04": at_card("LOSSY_TRANSLATION ERROR", lambda c, k: any(e.get("required") is True for e in
                                                                 c["capabilities"].get("extensions", []))),
    "A.v05": at_card("LOSSY_TRANSLATION AUTH", auth_lost), "A.v06": at_card("SCHEMA_MISMATCH", schema_unfit),
    "A.v07": at_card("MANIFEST_MISMATCH", skill_wrong),
    "A.v08": when("REVISION_REFUSED", lambda f: f.kind == "probe" and code(f) == -32009),
    "A.v09": when("SCHEMA_MISMATCH", lambda f: f.kind == "probe" and (code(f) not in (None, *UNKNOWN)
                                                                      or has_result(f))),
    "A.v10": last_row,
}
for _n, _name in enumerate(("SUBMITTED", "WORKING", "INPUT_REQUIRED", "AUTH_REQUIRED", "COMPLETED", "FAILED",
                            "REJECTED", "CANCELED", "UNSPECIFIED")):
    ROWS["A.s%02d" % _n] = (lambda want: lambda state: state == want)("TASK_STATE_" + _name)
ROWS["A.s09"] = lambda state: True

KINDS = {"N.m00": "discover", "N.m01": "list", "N.m02": "call", "N.m03": "close", "O.m00": "init", "O.m01": "inited",
         "O.m02": "list", "O.m03": "call", "O.m04": "resume", "O.m05": "cancel", "O.m06": "delete", "A.m00": "card",
         "A.m01": "send", "A.m02": "get", "A.m03": "cancel"}


class Tables:
    def __init__(self, folder, pins=True):
        self.rows, self.docs, wrong = {}, {}, []
        for pair, letter in PAIRS.items():
            raw = (Path(folder) / (pair + ".json")).read_bytes()
            if pins and hashlib.sha256(raw).hexdigest() != PINS[letter]:
                raise ValueError("%s.json has other bytes than those that the functions were written from" % pair)
            doc = self.docs[letter] = json.loads(raw.decode("ascii"), object_pairs_hook=once)
            for short, name in LISTS.items():
                for n, row in enumerate(doc.get(name, [])):
                    self.rows["%s.%s%02d" % (letter, short, n)] = row
        wrong += ["the row %s has no function" % i for i in sorted(set(self.rows) - set(ROWS))]
        wrong += ["the function %s has no row" % i for i in sorted(set(ROWS) - set(self.rows))]
        for i, row in self.rows.items():
            if i[2] in "as" and row["means"] not in MEANS:
                wrong.append("%s: unknown meaning %s" % (i, row["means"]))
            name = getattr(ROWS.get(i), "names", None)
            if name is not None and name != row.get("name"):
                wrong.append("%s: the row is %s, the function %s" % (i, row.get("name"), name))
        if wrong:
            raise ValueError("; ".join(wrong))

    def first(self, letter, short, *what):
        """The first row of a list that fits, with what its function said."""
        for i, row in self.rows.items():
            if i[0] == letter and i[2] == short:
                said = ROWS[i](*what)
                if said:
                    return i, row, said
        return None, None, None


# ------------------------------------------------------------------------------------------------ a conversation
class Talk:
    """What a call and a validation have in common: requests, headers, the session, streams, the server's requests."""

    def __init__(self, env, call):
        self.env, self.call, self.letter, self.given = env, call, env.letter, env.given
        self.d, self.owed, self.open = NEVER, {}, {}
        # number -> its id, method, time, attempt and the request on whose stream it came
        self.asked_of_us, self.count = {}, 0
        self.session = self.over = self.restarted = self.revoked = self.withdrawn = self.deleted = None
        self.down = False  # P39: a duty was not met, and a restart shows that the gateway may have been down by then
        self.waiting = None  # O: the request whose stream has to be taken up again

    def owe(self, key, due, rule, text):
        self.owed[key] = (due, rule, text)

    def clock(self, t):
        for due, rule, text in sorted(self.owed.values()):
            if due < min(t, self.d):
                if not self.env.may_be_down:
                    raise Fault(rule, text + " (wanted by %d)" % due)
                self.down = True
                return self.owed.clear()

    # -- out
    def fail(self, good, rule, text):
        if not good:
            raise Fault(rule, text)

    def out(self, s):
        o = dict(s, headers={k.lower(): v for k, v in s["headers"].items()})
        body = o["body"]
        self.gate_all("delete" if o["method"] == "DELETE" else "", s["t"])
        if self.letter == "O" and o["method"] == "POST" and isinstance(body, dict) and "method" not in body:
            row, kind = None, "reply"
        else:
            for short in "xm":
                row = next((i for i, r in self.env.tables.rows.items() if i[0] == self.letter and i[2] == short
                            and r["direction"] != "IN" and ROWS[i](o)), None)
                if row:
                    break
            self.fail(row is not None, "W06", "a message goes out that the table does not name")
            self.fail(row[2] == "m", "W06", "%s goes out: %s" % (row, self.env.tables.rows[row]["name"]))
            self.env.used.add(row)
            kind = KINDS[row]
            self.fail(not isinstance(body, dict) or isinstance(body.get("params", {}), dict), "W04",
                      "params is no object")
        kind = "probe" if kind == "get" and self.call is None else kind
        self.envelope(o, kind)
        self.body(o, kind)
        ex = self.send(o, kind)
        self.open[s["http"]] = ex
        return ex

    def gate_all(self, kind, t):
        self.fail(self.revoked is None, "P82", "something goes out after REVOKED")
        self.fail(self.restarted is None, "W29" if kind == "delete" else "P39", "goes out after the restart")
        self.fail(t < self.d, "W29" if kind == "delete" else "P38", "goes out at the deadline or later")

    def gate_resume(self, t):
        ex = self.waiting
        self.fail(ex is not None, "W27", "a GET though no stream has to be taken up")
        self.fail(t >= ex.broke + max(1000, ex.retry), "W27", "the GET goes out too early")

    def gate_delete(self):
        self.fail(self.session is not None, "W29", "a DELETE without a session")
        self.fail(self.over is None, "W29", "a DELETE for a session that is over")
        self.fail(self.deleted is None, "W29", "a second DELETE")

    def may_try_reply(self, t):
        """Whether a try without a connection at t may be that of a reply: W30 lets it go out, owed or not."""
        return self.lets("reply", t)

    def reply_try(self):
        """One reply that is owed is not asked for again (W30); of several it can be each one's (R10)."""
        due = sorted((v[0], int(k[6:])) for k, v in self.owed.items() if k.startswith("reply"))
        while len(due) > 1 and self.env.other_course():
            due.pop(0)
        if due:
            self.owed.pop("reply %d" % due[0][1])

    def get_due(self, t):
        return self.waiting is not None and t >= self.waiting.broke + max(1000, self.waiting.retry)

    def attempt_now(self):
        return None

    def gate_reply(self, t):
        """W30: up to 1,000 ms after the request, also after an answer or the end, but not after the DELETE."""
        self.fail(self.deleted is None, "W30", "a reply after the DELETE")
        self.fail(any(a <= t <= a + SOON for _, _, a, _, _ in self.asked_of_us.values()), "W30",
                  "a reply to no request of the server, or more than 1,000 ms after it")

    def lets(self, kind, t):
        """Whether a sending of this kind at t would be right as things stand."""
        try:
            self.gate_all(kind, t)
            self.gate(kind, t)
            return True
        except Fault:
            return False

    def latest(self, kind, t):
        """The last moment up to t, before anything new happens, at which one may go out. None: at no moment."""
        times = {min(t, self.d - 1)} | {due for due, _, _ in self.owed.values() if due < min(t, self.d)}
        return max((x for x in times if self.lets(kind, x)), default=None)

    def tried_at(self, s):
        """W02: a connection is made to a host and a port; the path belongs to the request, and none went out."""
        there, mine = address(s["url"]), address(self.given["url"])
        self.fail(there is not None and mine is not None and there[:3] == mine[:3] and there[0] == "https", "W02",
                  "a connection is tried to " + s["url"])

    def envelope(self, o, kind):
        h, u = o["headers"], urlsplit(self.given["url"])
        names = {x.lower() for x in self.env.tables.docs[self.letter]["transport"]["headers"]}
        for name in h:
            self.fail(name in names, "W04", "the header %s is not in the table" % name)
        self.fail(kind == "resume" or "last-event-id" not in h, "W27", "Last-Event-ID in another request than the GET")
        self.fail(o["body"] is not None or "content-type" not in h, "W02", "Content-Type without a body")
        url = "%s://%s%s" % (u.scheme, u.netloc, CARD) if kind == "card" else self.given["url"]
        self.fail(o["url"] == url and u.scheme == "https", "W33" if kind == "card" else "W02",
                  "the address " + o["url"])
        if kind == "card":
            self.fail("authorization" not in h, "W33", "the card is read with the credential")
            self.fail(h.get("a2a-version") == "1.0", "W33", "the card is read without A2A-Version: 1.0")
        else:
            want = "Bearer CREDENTIAL" if self.given["credential"] else None
            self.fail(h.get("authorization") == want, "W03", "Authorization is %s" % h.get("authorization"))
        rest = canon(o["body"]) + o["url"] + "".join(v for k, v in h.items() if k != "authorization")
        self.fail("CREDENTIAL" not in rest, "W03", "the credential stands beside Authorization")
        method = "GET" if kind in ("card", "resume") else "DELETE" if kind == "delete" else "POST"
        self.fail(o["method"] == method, "W06", "HTTP %s for %s" % (o["method"], kind))
        self.fail(method == "POST" or o["body"] is None, "W06", "a %s with a body" % method)
        if method == "POST":
            text = h.get("content-type", "")
            self.fail(text.lower() == "application/json", "W02", "Content-Type is %s" % text)
        if self.letter == "A":
            self.fail(h.get("a2a-version") == "1.0", "W32", "A2A-Version")
            return
        accept = [media(x) for x in h.get("accept", "").split(",")]
        need = ("application/json", "text/event-stream") if method == "POST" else \
            ("text/event-stream",) if method == "GET" else ()
        self.fail(all(x in accept for x in need), "W02", "Accept names " + (h.get("accept") or "nothing"))
        revision = self.env.tables.docs[self.letter]["revision"]
        said = h.get("mcp-protocol-version", revision if kind == "init" else None)
        self.fail(said == revision, "W01", "MCP-Protocol-Version is %s" % said)
        if self.letter == "N":
            named = o["body"].get("params", {}).get("name") if kind == "call" else None
            self.fail(h.get("mcp-method") == o["body"]["method"], "W22", "Mcp-Method is %s" % h.get("mcp-method"))
            self.fail(h.get("mcp-name") == named, "W22", "Mcp-Name is %s" % h.get("mcp-name"))
        else:
            sid = None if kind == "init" else self.session
            self.fail(h.get("mcp-session-id") == sid, "W28", "MCP-Session-Id is %s" % h.get("mcp-session-id"))

    def body(self, o, kind):
        b = o["body"]
        if o["method"] != "POST" or kind == "reply":
            return
        self.fail(set(b) <= {"jsonrpc", "id", "method", "params"} and b.get("jsonrpc") == "2.0", "W04",
                  "a member that JSON-RPC does not name")
        if kind == "inited" or kind == "cancel" and self.letter == "O":
            self.fail("id" not in b, "W06", "a notification with an id")
        else:
            rid = b.get("id")
            self.fail(type(rid) in (int, str), "W07", "the request's id")
            self.fail(rid not in self.env.ids, "W04", "the id %s is used twice" % rid)
            self.env.ids.add(rid)
        p = dict(b.get("params", {}))
        if self.letter == "N":
            meta = p.pop("_meta", None)
            self.fail(isinstance(meta, dict), "W22", "_meta is missing")
            self.fail(set(meta) == {META + x for x in ("protocolVersion", "clientInfo", "clientCapabilities")}, "W22",
                      "the members of _meta are not the three")
            self.fail(meta[META + "protocolVersion"] == "2026-07-28", "W01", "protocolVersion in _meta")
            self.fail(meta[META + "clientCapabilities"] == {}, "W05", "an ability is declared")
            self.program(meta[META + "clientInfo"], "W22")
        rule, want = self.params(kind, p)
        if want is not None:
            if kind == "call" and want["arguments"] == {} and "arguments" not in p:
                want = {"name": want["name"]}
            self.fail(same(p, want), rule, "the params of %s are not %s" % (b["method"], canon(want)[:160]))

    def program(self, info, rule):
        self.fail(shape(info, [("name", "string"), ("version", "string")]) and len(info) == 2, rule,
                  "clientInfo names more or less than the program")

    def params(self, kind, p):
        if kind in ("discover", "inited"):
            return "W04", {}
        if kind == "init":
            self.fail(p.get("protocolVersion") == "2025-11-25", "W01", "initialize names another revision")
            self.fail(p.get("capabilities") == {}, "W05", "an ability is declared")
            self.program(p.get("clientInfo"), "W26")
            self.fail(len(p) == 3, "W26", "initialize has another member")
            return "W26", None
        return self.own_params(kind, p)

    def take_up(self, o):
        ex = self.waiting
        self.fail(o["headers"]["last-event-id"] == ex.last_id, "W27", "Last-Event-ID is not the last id")
        ex.resumed, ex.broke, self.waiting = True, None, None
        ex.with_session, ex.sid = self.session is not None, self.session
        ex.fresh()
        self.owed.pop("resume", None)
        return ex

    def reply(self, o):
        b = o["body"]
        mine = [k for k, x in self.asked_of_us.items() if x[0] == canon(b.get("id"))]
        self.fail(mine, "W30", "a reply to no request of the server")
        mine = [k for k in mine if o["t"] <= self.asked_of_us[k][2] + SOON]
        self.fail(mine, "W30", "a reply more than 1,000 ms after the request")
        # several with one id: the oldest one that asked for what this reply says; those that are owed go first
        k = min(mine, key=lambda n: ((self.asked_of_us[n][1] == "ping") != ("result" in b),
                                     "reply %d" % n not in self.owed, n))
        _, asked, _, attempt, _ = self.asked_of_us.pop(k)
        self.fail(o["attempt"] in (attempt, self.attempt_now()), "P72", "the attempt of a reply")
        self.owed.pop("reply %d" % k, None)
        if asked == "ping":
            good = same(b, {"jsonrpc": "2.0", "id": b["id"], "result": {}})
        else:
            good = set(b) == {"jsonrpc", "id", "error"} and b["jsonrpc"] == "2.0" and b["error"].get("code") == -32601 \
                and isinstance(b["error"].get("message"), str)
            self.fail(not good or set(b["error"]) <= {"code", "message", "data"}, "W04",
                      "a member that JSON-RPC does not name")
        self.fail(good, "W30", "the reply to %s" % asked)
        return Exchange(self, "reply", None, o["t"], o["http"], self.session is not None)

    def end_session(self, o):
        self.deleted = o["t"]
        self.owed.pop("delete", None)
        return Exchange(self, "delete", None, o["t"], o["http"], True)

    def owe_replies_only(self):
        """W30: a new attempt or a rest ends what else was due. A reply falls away with its own stream (let_go)."""
        self.owed = {k: v for k, v in self.owed.items() if k.startswith("reply")}

    # -- in
    def answer(self, s, later):
        ex = self.open[s["http"]]
        if ex.http != s["http"]:
            return
        if ex.over:
            for f in ex.feed(s, later) if s["kind"] == "event" else ():
                if f.got == "OTHER" and "method" in f.msg:
                    self.incoming(ex, f.msg, f.t, False)  # W30: it may be replied to, and need not be
                elif self.call is not None:
                    self.after_answer(f)
            return
        for f in ex.feed(s, later):
            if ex.over:
                return
            if f.on == "status":
                if ex.kind == "init" and "mcp-session-id" in ex.headers:
                    self.session = ex.headers["mcp-session-id"]
                if f.status == 404 and ex.with_session and ex.sid == self.session and self.over is None:
                    self.over = f.t
                    self.owed.pop("delete", None)
                    self.owed.pop("cancel", None)
            if ex.kind != "delete" and f.on in ("status", "body", "end") and f.status is not None \
                    and (f.status in (408, 429) or f.status >= 500) and "retry-after" in f.headers:
                self.retry_after(f)
            if f.got == "OTHER" and "method" in f.msg:
                self.incoming(ex, f.msg, f.t, True)
            if ex.kind == "reply":
                i, _, _ = self.env.tables.first("O", "a", f)
                if i == "O.a01" and self.call is not None:
                    self.env.used.add(i)
                if f.on in ("body", "end"):
                    self.let_go(ex)
            elif ex.kind == "delete":
                self.env.used.update({"O.v05"} if self.call is None else ())
            else:
                self.fact(f)
        if ex.over:
            self.let_go(ex)

    def let_go(self, ex):
        """W30: with the answer of a stream, or its loss, no reply to what came on it is owed any more. The stream of
        our own reply waits for no answer, so its end, good or broken, is its loss; a whole body is such an end too."""
        for k in [k for k, x in self.asked_of_us.items() if x[4] is ex]:
            self.owed.pop("reply %d" % k, None)

    def incoming(self, ex, m, t, owed):
        for i, row in self.env.tables.rows.items():
            if i[0] == self.letter and i[2] in "mx" and row["direction"] != "OUT" and ROWS[i]({"body": m, "in": True}):
                self.env.used.add(i)
                break
        if self.letter == "O" and "id" in m:
            self.count += 1
            self.asked_of_us[self.count] = canon(m["id"]), m["method"], t, self.attempt_now(), ex
            if owed and not self.closed():
                self.owe("reply %d" % self.count, t + SOON, "W30", "no reply to %s" % m["method"])

    def closed(self):
        return False

    def retry_after(self, f):
        """A validation does not wait (W08)."""

    def broken_stream(self, f):
        f.ex.broke, self.waiting = f.t, f.ex
        self.owe("resume", f.t + max(1000, f.ex.retry) + SOON, "W27", "the stream is not taken up again")


class Call(Talk):
    def __init__(self, env, spec):
        super().__init__(env, spec["call"])
        self.spec, self.d = spec, spec["deadline"]
        self.cap = next((c for c in self.given["capabilities"] if c["remoteName"] == spec["remoteName"]), None)
        self.phase, self.before, self.cands, self.rest = None, None, [], None
        self.asked = self.sent = self.lost = self.unsent = self.word = self.gave_up = self.final_t = self.rest_t = None
        self.restarts = []
        self.kept = False  # a final answer was passed over, so the rest was stored by then (P35)
        self.word_late = False  # the word came when the end could have been stored already
        self.word_t = self.task_id = self.message_id = self.w41 = self.w40 = self.closed_by = None
        self.stop_from = self.inited_out = None
        self.inited_ok = self.init_ok = self.get_out = self.wait = self.wait_late = self.last_answer = None
        self.attempts, self.tries, self.answered_http = 0, 0, False
        self.live = self.newest = self.alive = self.barred = None
        self.slots = []  # a2a: from when to when CancelTask may go out, one for each reading of the tries (R9)

    def closed(self):
        return self.phase == "DONE"

    def attempt_now(self):
        return self.attempts or None

    def retry_after(self, f):
        said = f.headers["retry-after"].strip()
        if re.fullmatch("[0-9]+", said):
            wait = 1000 * int(said)
        else:
            try:
                when = parsedate_to_datetime(said)
                if "date" in f.headers:
                    wait = 1000 * int((when - parsedate_to_datetime(f.headers["date"])).total_seconds())
                else:
                    wait = 0 if when.year < 2026 else self.d if when.year >= 2100 else None
            except (TypeError, ValueError, OverflowError):
                wait = None
            if wait is None:
                raise Unjudged("a Retry-After that is no number, and no step shows how long it is")
        if f.on == "status":  # the first moment that can be meant; the last one is counted from the end of the answer
            self.wait = max(self.wait or 0, f.t + wait)
        self.wait_late = max(self.wait_late or 0, f.t + wait)

    # -- the end
    def rests(self, t):
        """P29: a rest is stored within 1,000 ms; an end whose cause came before that can take its place."""
        waits = self.rest is not None and t <= self.rest_t + STORE and self.restarted is None and not self.kept
        return {self.rest} | ({None} if waits else set())

    def finish(self, state, reason, execution, since, until, rule, output=None, t=None):
        t = since[1] if t is None else t
        self.before = self.before or self.phase
        self.cands.append({"state": state, "reason": reason, "remoteExecution": execution, "output": output,
                           "endsFrom": since, "endsUntil": {until}, "rule": rule, "rests": self.rests(since[0])})
        self.phase, self.final_t = "DONE", t
        self.owed.clear()
        self.waiting = None
        if self.letter == "O" and self.session is not None and self.over is None and self.deleted is None \
                and self.revoked is None and self.restarted is None:
            # the end can be stored as late as until, and the DELETE goes out after it (W29, W42)
            self.owe("delete", max(t, until) + SOON, "W29", "the end of the session is not asked for")

    def also(self, state, reason, execution, since, until, rule, rests=None):
        self.cands.append({"state": state, "reason": reason, "remoteExecution": execution, "output": None,
                           "endsFrom": since, "endsUntil": {until}, "rule": rule,
                           "rests": self.rests(since[0]) if rests is None else rests})

    def also_before(self, t):
        """What may have been stored already when something else came at t."""
        had = len(self.cands)
        self.stored_before(t)
        for c in self.cands[had:]:
            c["shut"] = True

    def stored_before(self, t):
        if self.phase == "RUN" and self.lost is not None:
            self.also("OUTCOME_UNKNOWN", "CONNECTION_LOST", "POSSIBLE", (self.alive, self.alive), t, "P74")
        if self.phase == "PRE" and self.gave_up is not None and not self.no_delete(t):
            self.also("FAILED", "ENDPOINT_UNREACHABLE", "NOT_SENT", (self.gave_up, self.gave_up),
                      min(self.gave_up + STORE, NEVER if self.restarted is None else t), "P23")

    def no_delete(self, t):
        """W29, W42: it gave up, and the DELETE was due before t: it goes out at most 1,000 ms after that end."""
        return self.session is not None and self.over is None and self.gave_up + STORE + SOON < min(t, self.d)

    def give_up(self):
        since = self.gave_up, self.gave_up
        self.finish("FAILED", "ENDPOINT_UNREACHABLE", "NOT_SENT", since, since[1] + STORE, "P23")

    def clock(self, t):
        if self.down:
            return
        due = self.owed.get("cancel", (NEVER,))[0]
        if self.phase == "RUN" and self.lost is not None and due < min(t, self.d):  # R6
            self.closed_by = due
            self.finish("OUTCOME_UNKNOWN", "CONNECTION_LOST", "POSSIBLE", self.lost_since(), due, "W31", t=due)
        super().clock(t)
        if self.down or t < self.d or self.phase in (None, "DONE"):
            return
        d = self.d
        if self.phase == "PRE" and self.gave_up is not None and self.gave_up + STORE < d:  # W26: nothing was sent again
            self.fail(not self.no_delete(d), "W29", "the end of the session is not asked for")
            self.give_up()
            return self.owed.clear()
        self.also_before(d)
        if self.phase == "PRE":
            self.finish("TIMED_OUT", "DEADLINE_EXCEEDED", "NOT_SENT", (d, d), d + STORE, "P24")
        elif self.phase == "REST":
            self.finish("TIMED_OUT", "DEADLINE_EXCEEDED", "ANSWERED", (d, d), d + STORE, "P35")
        elif self.lost is not None and self.withdrawn is None:
            self.cands.clear()
            self.finish("OUTCOME_UNKNOWN", "CONNECTION_LOST", "POSSIBLE", self.lost_since(), d + STORE, "P74", t=d)
        else:
            why = "ENDPOINT_WITHDRAWN" if self.withdrawn is not None else \
                "CANCEL_NOT_CONFIRMED" if self.asked is not None else "DEADLINE_EXCEEDED"
            self.finish("OUTCOME_UNKNOWN", why, "POSSIBLE", (d, d), d + STORE, "P74")
        self.owed.clear()

    def lost_since(self):
        """From the loss, or from the last thing that shows the call still open: a try to connect, the CANCEL."""
        return self.alive, self.alive

    # -- what our side does
    def ask(self, s):
        t = s["t"]
        if s["what"] == "INVOKE":
            self.fail(self.phase is None, "FORM", "a second INVOKE of one call")
            self.fail(self.env.word is None, "P37", "a call after the registry's word " + str(self.env.word))
            self.fail(self.cap is not None, "P20", "a capability that the manifest does not hold")
            self.manifest()
            self.fail(self.d > t, "P55", "a deadline that does not lie ahead")
            self.fail(self.d - t <= LONGEST, "P55", "a deadline more than 300,000 ms ahead")
            self.fail(self.arguments_fit(), "P20", "arguments that do not fit the input schema")
            self.phase = "PRE"
            self.owe("first", t + SOON, "W42", "nothing goes out for the call")
            return
        self.fail(s["what"] == "CANCEL" and self.phase is not None, "FORM", "a cancel of no call")
        if t >= self.d or self.asked is not None or self.down:
            return
        if self.phase == "DONE" and t > max(max(c["endsUntil"]) for c in self.cands):
            return  # the call has ended: this cancel changes nothing (P43)
        self.asked = t
        for c in self.cands:  # an end that was stored before another step of ours or of the registry knows no later ask
            c["unasked"] = c.get("shut", False)
        if self.phase == "PRE":
            self.also_before(t)
            self.finish("CANCELLED", "CANCELLED_BY_CALLER", "NOT_SENT", (t, t), t + STORE, "P40")
        elif self.phase in ("RUN", "REST"):
            self.want_cancel(t)
            if self.phase == "REST":
                self.want_get(t)
        elif self.before == "PRE" and self.withdrawn is not None and self.restarted is None and self.deleted is None \
                and any(c["reason"] == "ENDPOINT_WITHDRAWN" for c in self.cands):
            self.also("CANCELLED", "CANCELLED_BY_CALLER", "NOT_SENT", (t, t), self.withdrawn + STORE, "P82")

    def manifest(self):
        """A call needs an ACTIVE version (P37), so its manifest has passed a validation: what W16, W17 and W34 keep out
        of every manifest is not in this one."""
        caps, a2a = self.given["capabilities"], self.letter == "A"
        self.fail(not a2a or len(caps) == 1, "W34", "a manifest of a2a with more than one capability")
        for c in caps:
            self.fail(REMOTE_NAME.fullmatch(c["remoteName"]), "W34" if a2a else "W16",
                      "a name that remoteName does not take")
            self.fail(a2a or not holds_key(c["inputSchema"], "x-mcp-header"), "W16", "a tool with x-mcp-header")
            self.fail(not schema_refused(c["inputSchema"]) and not schema_refused(c["outputSchema"]), "W17",
                      "a schema that no manifest can hold")
        if any(c["remoteName"] == self.cap["remoteName"] and not same(c, self.cap) for c in caps):
            raise Unjudged("two capabilities with this remoteName, and no step says which one is called")

    def arguments_fit(self):
        try:
            return fits(self.spec["arguments"], self.cap["inputSchema"], self.cap["inputSchema"])
        except Unjudged:  # only this question stays open
            return True

    def in_progress(self):
        """W31: the newest request is out, or was lost by a break or its stream's end; the session lives."""
        return self.over is None and (self.live is not None or self.lost is not None and not self.answered_http)

    def want_cancel(self, t):
        if self.asked is None or self.sent is not None or self.withdrawn is not None or self.restarted is not None:
            return
        if self.letter == "A":
            if self.task_id is not None and self.phase in ("RUN", "REST"):
                since, until = self.slots.pop() if self.slots else (t, 0)
                self.slots.append((since, max(until, t + SOON)))
                self.owe("cancel", self.slots[-1][1], "W32", "no CancelTask after the cancel")
        elif self.letter == "N" and self.phase == "RUN" and self.live is not None:
            self.owe("cancel", t + SOON, "W23", "no CANCEL after the cancel")
        elif self.letter == "O" and self.phase == "RUN" and self.in_progress() and self.unsent is None:
            self.owe("cancel", t + SOON, "W31", "no CANCEL after the cancel")

    def registry(self, s):
        t = s["t"]
        if t >= self.d or self.phase is None or self.down:
            return
        first = self.withdrawn is None
        self.withdrawn = t if first else self.withdrawn
        if s["word"] == "REVOKED":
            self.revoked = t if self.revoked is None else self.revoked
            self.owed.clear()
        self.owed.pop("cancel", None)
        if self.phase == "PRE":
            self.also_before(t)
            self.finish("FAILED", "ENDPOINT_WITHDRAWN", "NOT_SENT", (t, t), t + STORE, "P82")
        elif self.phase == "RUN" and (self.revoked is not None or self.lost is not None):
            self.also_before(t)
            self.finish("OUTCOME_UNKNOWN", "ENDPOINT_WITHDRAWN", "POSSIBLE", (t, t), t + STORE, "P82")
        elif self.phase == "DONE" and first and self.letter == "N" and self.sent is not None \
                and self.restarted is None and t <= self.sent + STORE:  # P74: the first reason that holds
            for c in self.cands:
                c["endsUntil"], c["shut"] = {min(u, t) for u in c["endsUntil"]}, True
            self.also("OUTCOME_UNKNOWN", "ENDPOINT_WITHDRAWN", "POSSIBLE", (t, t), self.sent + STORE, "P82")
        elif self.phase == "DONE" and self.revoked is not None:
            for c in self.cands:
                c["endsUntil"] = {min(u, t + STORE) for u in c["endsUntil"]}

    def restart(self, s):
        t = s["t"]
        if self.phase is None:
            return
        first, down, self.restarted, self.down = self.restarted is None, self.down, t, False
        self.restarts.append(t)
        if not first:  # P39: the 1,000 ms count from the restart after which the end is stored
            for c in self.cands:
                if (c["reason"] == "GATEWAY_RESTARTED" or c["state"] == "TIMED_OUT" and self.before == "REST") \
                        and not c.get("shut") and self.env.ran <= max(c["endsUntil"]):
                    c["endsUntil"] = {max(c["endsFrom"][1], t) + STORE}
            return
        self.owed.clear()
        state = ("FAILED", "GATEWAY_RESTARTED", "NOT_SENT") if "PRE" in (self.phase, self.before) \
            else ("OUTCOME_UNKNOWN", "GATEWAY_RESTARTED", "POSSIBLE")
        if self.phase in ("PRE", "RUN"):
            self.also_before(t) if not down else None
            self.finish(*state, (t, t), t + STORE, "P39")
        elif self.phase == "REST":  # the call stays at rest, or its rest was not stored and is lost
            if down and t >= self.d:
                self.finish("TIMED_OUT", "DEADLINE_EXCEEDED", "ANSWERED", (t, t), t + STORE, "P35")
            self.unstored(state, t)
        elif self.phase == "DONE" and self.deleted is None:  # what was not stored before the restart is lost
            open_ = [c for c in self.cands if self.env.ran <= max(c["endsUntil"])]
            for c in list(self.cands):
                if c["state"] == "TIMED_OUT" and self.before == "REST" and len(c["rests"]) > 1:
                    self.cands.append(dict(c, rests={None}, endsUntil={min(u, t) for u in c["endsUntil"]}, shut=True))
                    c["rests"] = {self.rest}
                if c["state"] != "TIMED_OUT" or self.before != "REST" or None in c["rests"]:
                    c["endsUntil"], c["shut"] = {min(u, t) for u in c["endsUntil"]}, True
                elif c in open_:
                    c["endsUntil"] = {max(c["endsFrom"][1], t) + STORE}
            if self.before != "REST":
                if open_:
                    self.also(*state, (t, t), t + STORE, "P39")
                return
            if any(c["state"] != "TIMED_OUT" for c in open_):  # the confirmation was not stored: still at rest
                self.also("TIMED_OUT", "DEADLINE_EXCEEDED", "ANSWERED", (self.d, self.d), max(self.d, t) + STORE, "P35")
            self.unstored(state, t)

    def unstored(self, state, t):
        """P29, P39: the gateway may have gone down before it stored the rest."""
        if self.env.ran <= self.rest_t + STORE and not self.kept:
            self.also(*state, (t, t), t + STORE, "P39", rests={None})
            # then the gateway was down 1,000 ms after the request for input, and a later cancel was not stored
            self.cands[-1]["unasked"] = self.asked is not None and self.asked > self.rest_t + STORE

    def close(self, s):
        ex = self.open[s["http"]]
        self.fail(self.letter == "N", "W06", "the gateway closes a stream, and the pair's CANCEL is another")
        self.gate_all("close", s["t"])
        self.gate("close", s["t"])
        self.fail(ex is self.live, "W24", "the closing of another stream")
        self.env.used.update(("N.m03", "N.c00"))
        self.sent, ex.over = s["t"], True
        why = "ENDPOINT_WITHDRAWN" if self.withdrawn is not None else "CANCEL_NOT_CONFIRMED"
        self.finish("OUTCOME_UNKNOWN", why, "POSSIBLE", (s["t"], s["t"]), s["t"] + STORE, "W23")

    def own_params(self, kind, p):
        name, args = self.spec["remoteName"], self.spec["arguments"]
        if kind == "call":
            return ("W22" if self.letter == "N" else "W04"), {"name": name, "arguments": args}
        if kind == "cancel":
            self.fail(self.letter != "A" or self.task_id is not None, "W39", "CancelTask without the task's id")
            return ("W39", {"id": self.task_id}) if self.letter == "A" else \
                ("W31", {"requestId": self.live.id if self.live else self.newest.id if self.attempts else None})
        if kind == "get":
            self.gate_get(None)
            return "W32", {"id": self.task_id, "historyLength": 0}
        if kind == "send":
            m = p.get("message")
            self.fail(isinstance(m, dict) and isinstance(m.get("messageId"), str), "W35", "the messageId")
            mid = m["messageId"]
            self.fail(self.message_id in (None, mid), "W35", "another messageId in a further attempt")
            self.fail(self.env.messages.setdefault(mid, self.call) == self.call, "W35", "a messageId of another call")
            self.message_id = mid
            self.fail(same(p.get("configuration"), {"returnImmediately": True, "historyLength": 0}), "W32",
                      "the configuration of SendMessage")
            return "W35", {"configuration": p["configuration"], "message": {
                "role": "ROLE_USER", "messageId": mid, "parts": [{"data": args, "mediaType": "application/json"}]}}
        raise Fault("W06", "%s goes out for a call" % kind)

    def gate(self, kind, t):
        """What has to hold for a sending of this kind at t. It changes nothing."""
        self.fail(self.phase is not None, "FORM", "a request before the call was asked for")
        if kind == "reply":
            return self.gate_reply(t)
        if kind == "delete":
            self.fail(self.phase == "DONE" or self.phase == "RUN" and self.lost is not None
                      or self.phase == "PRE" and self.gave_up is not None, "W29",
                      "the session is ended before the call")
            return self.gate_delete()
        if kind == "close":
            self.fail(self.letter == "N", "W06", "a close in another pair")
            self.fail(self.asked is not None, "P40", "a CANCEL that nobody asked for")
            self.fail(self.phase != "REST", "W23", "a CANCEL at rest")
            self.fail(self.phase == "RUN", "P43", "a CANCEL after the end")
            return self.fail(self.live is not None, "W24", "a CANCEL after the loss")
        if kind == "cancel" and self.may_stop(t):
            return
        if self.phase == "DONE":
            if kind == "cancel" and self.closed_by is not None:
                raise Fault("W31", "a CANCEL more than 1,000 ms after it could go out")
            raise Fault("P40" if self.asked is not None and self.before == "PRE" else "P31",
                        "%s goes out after the end" % kind)
        known = {"init": self.gate_init, "inited": self.gate_inited, "call": self.gate_attempt,
                 "send": self.gate_attempt, "resume": self.gate_resume, "get": self.gate_get,
                 "cancel": self.gate_cancel}
        self.fail(kind in known, "W06", "%s goes out for a call" % kind)
        known[kind](t)

    def may_stop(self, t):
        """P82, W31: lost and DISABLED, the call may stay open for 1,000 ms, and a CANCEL may still go out."""
        return self.letter == "O" and self.phase == "DONE" and self.before == "RUN" and self.lost is not None \
            and self.asked is not None and self.sent is None and self.withdrawn is not None and self.revoked is None \
            and self.restarted is None and self.deleted is None and self.in_progress() and self.unsent is None \
            and t is not None and t < self.d and t <= max(max(c["endsUntil"]) for c in self.cands)

    def gate_init(self, t):
        self.fail(self.phase == "PRE" and not self.init_ok, "W26", "a second initialize")
        self.fail(not any(e.kind == "init" and not e.over for e in self.open.values()), "W26", "two at once")
        self.fail(self.wait is None or t >= self.wait, "W08", "initialize before Retry-After")

    def gate_inited(self, t):
        self.fail(self.init_ok and self.phase == "PRE" and not self.inited_out, "W26", "notifications/initialized")

    def gate_attempt(self, t):
        self.fail(self.phase != "REST", "P75", "a further attempt after an answer")
        self.fail(self.asked is None, "P40", "an attempt after the cancel was asked for")
        self.fail(self.withdrawn is None, "P82", "an attempt after the version was withdrawn")
        if self.letter == "O":
            self.fail(self.inited_ok, "W26", "tools/call before the handshake is done")
        if self.attempts:
            self.fail(self.over is None, "W28", "a further attempt after the session is over")
            self.fail(self.lost is not None, "P75", "a further attempt, and the last one is not lost")
            self.fail(self.barred is None, "W02", "a further attempt after a wrong address or certificate")
            self.fail(self.unsent is None, "P75", "a further attempt after a break before the first byte")
            self.fail(self.wait is None or t >= self.wait, "W08", "a further attempt before Retry-After")
            self.fail(self.attempts + self.tries < 4, "P33", "a fifth attempt, with the tries that got no connection")

    def gate_cancel(self, t):
        self.fail(self.asked is not None, "P40", "a CANCEL that nobody asked for")
        self.fail(self.sent is None, "P40", "a second CANCEL")
        if self.letter == "A":
            self.fail(self.task_id is not None, "W39", "CancelTask without the task's id")
            return self.fail(any(a <= t <= b for a, b in self.slots) or t >= max([a for a, _ in self.slots] or [0]),
                             "W37", "CancelTask within 1,000 ms after its try without a connection")
        self.fail(self.phase == "RUN", "W31", "a CANCEL at rest")
        self.fail(self.stop_from is None or t >= self.stop_from, "W31",
                  "the CANCEL within 1,000 ms after its try without a connection")
        self.fail(self.closed_by is None, "W31", "a CANCEL more than 1,000 ms after it could go out")
        self.fail(self.lost is None or t <= self.owed.get("cancel", (NEVER,))[0], "W31", "a CANCEL that comes too late")
        self.fail(self.in_progress(), "W31", "a CANCEL for a request that is no longer in progress")

    def gate_get(self, t):
        self.fail(self.task_id is not None, "W32", "GetTask without the task's id")
        if t is None:
            return
        self.fail(self.get_out is None, "W32", "two GetTask at once")
        self.fail(t >= self.last_answer + PACE, "W32", "GetTask within 1,000 ms after the last answer")
        self.fail(self.wait is None or t >= self.wait, "W08", "GetTask before Retry-After")
        self.fail(self.w41 is None, "W41", "GetTask after TaskNotFoundError")
        self.fail(self.w40 is None, "W40", "GetTask after a TERMINAL state")
        self.fail(self.phase == "RUN" or self.asked is not None, "W36", "GetTask at rest without a cancel")

    def send(self, o, kind):
        t, attempt = o["t"], o["attempt"]
        self.gate(kind, t)
        if kind == "delete":
            if self.phase == "RUN":  # so the call has ended with the loss
                self.finish("OUTCOME_UNKNOWN", "CONNECTION_LOST", "POSSIBLE", self.lost_since(),
                            self.closed_by or self.d + STORE, "P74", t=self.lost)
            elif self.phase == "PRE":
                self.give_up()
            self.fail(attempt is None, "FORM", "the DELETE has an attempt")
            self.ended_by(t, "delete" in self.owed)
            return self.end_session(o)
        self.fail(kind == "reply" or attempt == (
            None if kind in ("init", "inited") or self.attempts == 0 and kind == "resume"
            else self.attempts + (kind in ("call", "send"))), "P72", "the attempt of %s" % kind)
        rid = o["body"].get("id") if isinstance(o["body"], dict) else None
        if kind == "init":  # W28: a new session, and an older one is left to the far side
            self.session = None
        ex = Exchange(self, kind, rid, t, o["http"], self.session is not None)
        if kind == "init":
            self.gave_up = self.over = None
            self.owed.clear()
            self.asked_of_us.clear()
        elif kind == "inited":
            self.owed.pop("inited", None)
            self.inited_out, self.gave_up = t, None
        elif kind in ("call", "send"):
            self.attempts += 1
            self.phase, self.lost, self.answered_http = "RUN", None, False  # a Retry-After lives on (W08)
            self.live = self.newest = ex
            self.owe_replies_only()
        elif kind == "resume":
            ex = self.take_up(o)
            ex.http = o["http"]
        elif kind == "reply":
            return self.reply(o)
        elif kind == "get":
            self.get_out = ex
            self.owed.pop("get", None)
        elif kind == "cancel":
            if self.phase == "DONE":  # may_stop: the call was still open
                self.cands = [dict(c, endsFrom=(t, t)) for c in self.cands if not c.get("shut")]
            self.sent = t
            self.alive = t if self.lost is not None else self.alive
            self.owed.pop("cancel", None)
        return ex

    def ended_by(self, t, asked):
        """W29: the DELETE goes out after the call's end, so the end was stored by then; and if it was asked for, at
        most 1,000 ms after the end (W42), so the end was not stored earlier than that."""
        for c in self.cands:
            if c["endsFrom"][0] <= t:
                c["endsUntil"] = {min(u, t) for u in c["endsUntil"]}
                if asked:
                    c["endsFrom"] = tuple(max(x, t - SOON) for x in c["endsFrom"])

    def want_get(self, t):
        if self.letter != "A" or self.task_id is None or self.get_out is not None or self.w41 is not None \
                or self.w40 is not None or self.restarted is not None or self.revoked is not None:
            return
        if self.phase == "RUN" or self.phase == "REST" and self.asked is not None:
            first = max(t, self.last_answer + PACE, self.wait_late or 0)
            self.owed.pop("get", None)
            if first < self.d:
                self.owe("get", first + SOON, "W40" if self.asked is not None else "W36", "GetTask is not asked again")

    def noconnect(self, s):
        self.tried_at(s)
        t, why = s["t"], s["why"]
        reply_can = self.may_try_reply(t)
        if self.phase == "PRE" and self.gave_up is not None and s["attempt"] is None and self.lets("delete", t) \
                and self.env.other_course():  # R10: the try is that of the DELETE
            self.give_up()
        if self.phase == "DONE" and reply_can:
            if s["attempt"] is None and "delete" in self.owed:
                raise Unjudged("a try that can be that of a reply or of the DELETE")
            if s["attempt"] is not None or "delete" not in self.owed:
                self.number(s, self.attempt_now(), *(x[3] for x in self.asked_of_us.values()))
                self.reply_try()
                self.env.used.add("O.a01")
                return
        if self.phase == "DONE" and self.owed.pop("delete", None) is not None:
            self.number(s, None)
            self.deleted = t
            self.ended_by(t, True)
            return
        self.fail(self.phase in ("PRE", "RUN", "REST"), "P38", "a connection is tried when nothing may go out")
        running, stop = self.phase == "RUN", "cancel" in self.owed
        due = self.get_due(t)
        if due and stop:
            raise Unjudged("a try that can be that of the GET or of the CANCEL")
        # the attempt that it names decides between a reply and a further attempt or the call
        reply = reply_can and s["attempt"] in (self.attempt_now(), *(x[3] for x in self.asked_of_us.values()))
        other = due or stop and self.lets("cancel", t) or self.lets("init", t) or self.lets("inited", t)
        if reply and other and not self.env.other_course():  # R10
            reply = False
        if reply:
            self.reply_try()
        if self.waiting is not None and not stop and not reply:
            self.number(s, self.attempts if running else None)
            ex = self.waiting
            self.gate_resume(t)
            ex.resumed, self.waiting = True, None
            ex.fresh()
            self.owed.pop("resume", None)
            self.fact(Fact(ex, "noconnect", t, why=why))
        elif self.phase == "PRE":
            self.number(s, *([1] if self.letter != "O" or self.inited_ok else []) + (
                [None] if self.letter == "O" and (reply or not self.inited_ok) else []))
            if reply and why == "NO_CONNECTION" and not {"inited", "call"} & set(self.owed):
                self.env.used.add("O.a01")
                return  # W30: NOTHING, the handshake goes on
            if self.letter == "O" and not self.init_ok and not reply:
                self.fail(self.wait is None or t >= self.wait, "W08", "initialize before Retry-After")
            self.pre_fail({"ADDRESS_NOT_ALLOWED": "ADDRESS_REFUSED", "CERTIFICATE": "IDENTITY_MISMATCH"}.get(
                why, "ENDPOINT_UNREACHABLE"), (t, t), "W02", tried=why == "NO_CONNECTION")
        elif self.lost is not None and not stop and not reply:  # W02: a further attempt that got no connection
            self.number(s, self.attempts + 1)
            self.gate_attempt(t)
            self.tries += 1
            self.alive = t
        elif self.letter == "N":
            raise Unjudged("a connection that no request needs")
        elif self.letter == "A":
            self.number(s, self.attempts)
            self.tried(t)
        elif reply:  # O: it did not go out, and need not be tried again (W30)
            self.env.used.add("O.a01")
        else:  # O: a CANCEL. It did not go out: it is tried again (W31)
            self.number(s, self.attempts)
            self.alive = t if self.lost is not None else self.alive
            self.fail(stop, "W06", "a connection that no request needs")
            self.fail(self.stop_from is None or t >= self.stop_from, "W31", "the CANCEL is tried too soon")
            self.stop_from = t + PACE
            self.owe("cancel", t + PACE + SOON, "W31", "the CANCEL is not tried again")
        if running and why != "NO_CONNECTION":  # W02: whatever connection of the call it was
            self.barred = t

    def number(self, s, *good):
        self.fail(s["attempt"] in good, "FORM", "the attempt of a noconnect is %s" % s["attempt"])

    def tried(self, t):
        """W37: a GetTask or a CancelTask without a good connection. Nothing went out; it is asked again (R9)."""
        get, stop = self.lets("get", t), self.lets("cancel", t)
        if not get and not stop:
            self.gate_all("", t)
            self.gate("cancel" if self.asked is not None and self.sent is None and self.task_id is not None
                      else "get", t)
        if get != stop:
            self.env.used.add("A.a06" if get else "A.c05")
        if stop:
            self.slots = [x for x in self.slots if get and x[1] > t] + [(t + PACE, t + PACE + SOON)]
            if "cancel" in self.owed:
                self.owe("cancel", t + PACE + SOON, "W37", "CancelTask is not asked again")
        self.last_answer = t
        self.want_get(t)

    def pre_fail(self, word, since, rule, tried=False):
        if tried:  # how often it tries is its own choice (P23); it may also give up here
            self.gave_up = since[1]
            self.owed.clear()
        else:
            self.finish("FAILED", word, "NOT_SENT", since, since[1] + STORE, rule)

    # -- what the far side says
    def fact(self, f):
        if self.revoked is not None or self.restarted is not None or self.down:
            return
        kind = f.kind
        if self.phase == "DONE":
            if kind == "cancel" and self.deleted is None and f.t < self.d \
                    and f.t <= max(max(c["endsUntil"]) for c in self.cands):
                self.cancel_said(f)
            return
        if kind in ("init", "inited"):
            return self.handshake(f)
        if kind == "cancel":
            return self.cancel_said(f)
        if self.phase == "REST" and kind != "get":
            return
        i, row, _ = self.env.tables.first(self.letter, "a", f)
        if i is None:
            return
        self.env.used.add(i)
        r, means, rule = result(f), row["means"], "%s, %s" % (row["rule"], i)
        if self.letter == "N":
            self.marks(f, r, i)
        if means == "by states":
            task = task_of(f)
            self.task_id = task["id"] if self.task_id is None else self.task_id
            i, row, _ = self.env.tables.first("A", "s", task["status"]["state"])
            self.env.used.add(i)
            means, rule = row["means"], "W36, " + i
            self.w40 = f.t if row["class"] == "TERMINAL" else self.w40
        if self.sent is not None and self.letter == "O" and means not in ("LOST", "NOTHING", "PROGRESS"):
            self.env.used.add("O.c03")
        self.take(means, f, rule)

    def take(self, means, f, rule):
        t, since = f.t, (f.t, f.t)
        if f.kind == "get" and means != "PROGRESS" or f.kind == "send" or means == "PROGRESS" and self.letter == "A":
            f.ex.over = not empty(f)
            self.last_answer = t if f.ex.over else self.last_answer
            self.get_out = None if f.kind == "get" else self.get_out
        if means == "CANCEL_CONFIRMED":
            return self.confirmed(f, rule)
        if self.phase == "REST" and not self.overtakes(means, t):  # nothing else counts (P35)
            if "A.a04" in rule:
                self.w41 = t
            return self.want_get(t)
        if means == "PROGRESS" or means == "NOTHING":
            if self.letter == "O" and "O.a13" in rule:
                self.broken_stream(f)
            elif "A.a04" in rule:
                self.w41 = t
                self.owed.pop("get", None)
            elif self.letter == "A" and not empty(f):
                self.want_get(t)
                self.want_cancel(t) if "cancel" not in self.owed else None
        elif means == "LOST":
            f.ex.over, self.lost, self.live, self.alive, self.last_answer = True, t, None, t, t
            self.unsent = t if f.how == "BROKEN_BEFORE_FIRST_BYTE" else None
            self.answered_http = again(f) and not f.ex.resumed
            due = self.owed.get("cancel")
            self.owed.clear()
            if due is not None and self.letter == "O" and self.in_progress() and self.unsent is None:
                self.owed["cancel"] = due
            if self.withdrawn is not None:
                self.finish("OUTCOME_UNKNOWN", "ENDPOINT_WITHDRAWN", "POSSIBLE", since, t + STORE, "P82")
        elif means in ("INPUT_REQUEST", "AUTH_REQUEST"):
            if means == "INPUT_REQUEST" and self.letter == "A" and lossy_task(task_of(f)) \
                    or means == "AUTH_REQUEST" and "W36" in rule and lossy_task(task_of(f)):
                return self.answered("FAILED", "LOSSY_TRANSLATION", since, "P50")
            f.ex.over, self.live = True, None
            self.phase, self.rest_t = "REST", t
            self.rest = "INPUT_REQUIRED" if means == "INPUT_REQUEST" else "AUTH_REQUIRED"
            self.owe_replies_only()
            self.want_cancel(t)
            self.want_get(t) if self.asked is not None else None
        elif means == "RESULT":
            state, reason, output, own = self.outcome_of(f)
            self.answered(state, reason, since, own or rule, output)
        else:
            reason = {"ERROR": "REMOTE_ERROR", "PROTOCOL_ERROR": "REMOTE_PROTOCOL_ERROR"}.get(
                means, "LOSSY_TRANSLATION")
            self.answered("FAILED", reason, since, rule)

    def overtakes(self, means, t):
        """P29: a final answer within 1,000 ms after the request for input, the rest not stored yet (R10)."""
        if means in ("PROGRESS", "NOTHING", "LOST", "INPUT_REQUEST", "AUTH_REQUEST") or t > self.rest_t + STORE \
                or self.kept:
            return False
        if not self.env.other_course():
            self.kept = True
            return False
        self.phase, self.rest, self.rest_t = "RUN", None, None
        return True

    def after_answer(self, f):
        """An event of a stream that has had its answer. Only after a request for input can one more count (P29)."""
        if self.phase == "REST" and self.rest == "INPUT_REQUIRED" and f.kind == "call" \
                and self.revoked is None and self.restarted is None:  # a 401 is AUTH_REQUEST whatever follows it (W08)
            i, row, _ = self.env.tables.first(self.letter, "a", f)
            if i is not None and self.overtakes(row["means"], f.t):
                self.env.used.add(i)
                self.take(row["means"], f, "%s, %s" % (row["rule"], i))

    def answered(self, state, reason, since, rule, output=None):
        self.finish(state, reason, "ANSWERED", since, since[1] + STORE, rule, output)  # P29

    def confirmed(self, f, rule):
        if self.asked is None:
            if self.phase == "RUN":
                self.answered("FAILED", "REMOTE_CANCELLED", (f.t, f.t), rule)
            return
        self.word = "ACKNOWLEDGED"
        self.word_t = f.t
        self.answered("CANCELLED", "CANCELLED_BY_CALLER", (f.t, f.t), rule)

    def marks(self, f, r, i):
        if i == "N.a03":
            asked = r["inputRequests"]
            for x in asked.values() if isinstance(asked, dict) else asked if isinstance(asked, list) else ():
                name = x.get("method") if isinstance(x, dict) else None
                self.env.used.update(n for n in ("N.x09", "N.x10", "N.x11") if ROWS[n]({"wanted": name}))
        elif i == "N.a05":
            self.env.used.add("N.x18")

    def outcome_of(self, f):
        """P29's order: a part that cannot be translated, the size, the output schema. Then W20's object."""
        r, schema = result(f), self.cap["outputSchema"]
        if self.letter == "A":
            task = task_of(f)
            if lossy_task(task):
                return "FAILED", "LOSSY_TRANSLATION", None, "P50"
            said = task["status"].get("message")
            output = {"artifacts": [clean(a) for a in task.get("artifacts", [])],
                      "message": None if said is None else clean(said)}
            judged, there = output, True
        else:
            known = self.env.tables.docs[self.letter]["output"]["parts"]
            if any(x["type"] not in known for x in r["content"]):
                return "FAILED", "LOSSY_TRANSLATION", None, "W20"
            output = {"content": [clean_item(x) for x in r["content"]]}
            there = "structuredContent" in r
            if there:
                output["structuredContent"] = r["structuredContent"]
            judged = r.get("structuredContent")
        if len(json.dumps(output, ensure_ascii=False, separators=(",", ":")).encode("utf-8", "replace")) > MAX_OUTPUT:
            return "FAILED", "OUTPUT_TOO_LARGE", None, "P54"
        if schema is not True and not (there and fits(judged, schema, schema)):
            return "FAILED", "OUTPUT_INVALID", None, "W20"
        return "SUCCEEDED", None, output, None

    def cancel_said(self, f):
        i, row, _ = self.env.tables.first(self.letter, "c", f)
        if i is None:
            return
        self.env.used.add(i)
        f.ex.over = True
        self.word_late = self.phase == "DONE" or self.lost is not None
        if self.phase == "DONE":  # P42: a confirmation comes too late, and changes nothing
            if row["remoteCancel"] in ("REFUSED", "NOT_SUPPORTED"):
                self.word, self.word_t = row["remoteCancel"], f.t
            return
        self.last_answer = f.t
        if row["means"] == "CANCEL_CONFIRMED":
            return self.confirmed(f, "%s, %s" % (row["rule"], i))
        if row["remoteCancel"] != "REQUESTED":
            self.word, self.word_t = row["remoteCancel"], f.t
        if self.letter == "A":
            if i in ("A.c01", "A.c02"):
                self.w41 = None
            self.want_get(f.t)

    def handshake(self, f):
        """W26: initialize and notifications/initialized at a call. Another word than in a validation."""
        r, c = result(f), code(f)
        word = common(f)
        if word is None:
            if f.kind == "init" and (c == -32602 or r is not None and r["protocolVersion"] != "2025-11-25"):
                word = "REVISION_REFUSED"
            elif c is not None or bad(f) or other4(f) or f.kind == "init" and holds_none(f) \
                    or r is not None and "tools" not in r["capabilities"]:
                word = "ENDPOINT_UNREACHABLE"
        if word is not None:
            f.ex.over = True
            self.pre_fail(word, (f.t, f.t), "W26", tried=f.kind == "init" and lost_step(f)
                          and word == "ENDPOINT_UNREACHABLE")
        elif broke(f):
            self.broken_stream(f)
        elif f.kind == "init" and r is not None:
            f.ex.over, self.init_ok = True, True
            self.owe("inited", f.t + SOON, "W26", "no notifications/initialized")
        elif f.kind == "inited" and f.on == "status" and 200 <= f.status < 300:
            f.ex.over, self.inited_ok = True, True
            self.owe("call", f.t + SOON, "W42", "no tools/call after the handshake")

    # -- the comparison
    def cancel_words(self, c):
        """{what the end can say of the cancel: (the first, the last moment at which it can say so)} (P38, P73)"""
        always = 0, NEVER
        if c["remoteExecution"] == "NOT_SENT" or self.asked is None or c.get("unasked"):
            return {"NOT_REQUESTED": always}
        if c["state"] == "CANCELLED":
            return {"ACKNOWLEDGED": always}
        if self.word in ("REFUSED", "NOT_SUPPORTED"):
            before = {"NO_ANSWER": (self.asked, self.word_t)} if self.word_late else {}
            return dict({self.word: (self.word_t, NEVER)}, **before)
        if self.sent is not None:
            return {"NO_ANSWER": (self.asked, NEVER)}
        none = 0, self.d - 1  # P38: the request was not stored, and the end was, before the deadline
        over = next((x for x in self.restarts if x >= self.asked), None)  # or it was lost with a restart (P08)
        if over is not None and not c.get("shut") and (c["reason"] == "GATEWAY_RESTARTED" or c["state"] == "TIMED_OUT"):
            none = (0 if over < self.d or c["endsFrom"][0] < self.d else over), NEVER
        return {"NO_ANSWER": (self.asked, NEVER), "NOT_REQUESTED": none}

    def readings(self):
        """Each end that is possible, with each word on the cancel that it can tell and the moments of that word."""
        for c in self.cands:
            for word, (first, last) in self.cancel_words(c).items():
                since = tuple(max(x, first) for x in c["endsFrom"])
                until = {min(x, last) for x in c["endsUntil"]}
                if since[0] <= max(until) or (first, last) == (0, NEVER):
                    yield dict(c, remoteCancel=word, endsFrom=since, endsUntil=until,
                               attempts=0 if c["remoteExecution"] == "NOT_SENT" else self.attempts)

    def compare(self, e):
        best = None
        for c in self.readings():
            wrong = [k for k in ("state", "reason", "remoteExecution") if e[k] != c[k]]
            wrong += ["restedAs"] if e["restedAs"] not in c["rests"] else []
            wrong += [k for k in ("remoteCancel", "attempts") if e[k] != c[k]]
            wrong += ["output"] if not same(e["output"], c["output"]) else []
            wrong += ["endsFrom"] if not c["endsFrom"][0] <= e["endsFrom"] <= c["endsFrom"][1] else []
            wrong += ["endsUntil"] if e["endsUntil"] not in c["endsUntil"] else []
            if best is None or len(wrong) < len(best[0]):
                best = wrong, dict(c, restedAs=c["rests"])
        if best[0]:
            answer = best[1]["remoteExecution"] == "ANSWERED" and best[1]["state"] != "TIMED_OUT"
            rule = {"remoteCancel": "P73", "attempts": "P72", "endsFrom": "P38", "endsUntil": "P29" if answer else
                    "P38" if self.closed_by is None else "W31"}.get(best[0][0])
            raise Fault(rule or best[1]["rule"], "; ".join("%s: the trace says %s, the checker reads %s" % (
                k, short(e[k]), short(best[1][k])) for k in best[0]) + " [%s]" % best[1]["rule"])


def lossy_task(task):
    said = task["status"].get("message")
    lists = [a["parts"] for a in task.get("artifacts", [])] + ([] if said is None else [said["parts"]])
    return any(not any(k in p for k in FOUR) for parts in lists for p in parts)


GONE = ("metadata", "extensions", "artifactId", "messageId", "contextId", "taskId", "referenceTaskIds")


def clean(x):
    x = {k: v for k, v in x.items() if k not in GONE}
    x["parts"] = [{k: v for k, v in p.items() if k not in GONE} for p in x["parts"]]
    return x


def clean_item(x):
    x = {k: v for k, v in x.items() if k != "_meta"}
    if x["type"] == "resource":
        x["resource"] = {k: v for k, v in x["resource"].items() if k != "_meta"}
    return x


def short(v):
    v = sorted(v, key=str) if isinstance(v, set) else v
    return json.dumps(v)[:200]


class Check(Talk):
    """A validation or a health check: the steps of the table in order, up to the first finding."""

    ORDER = {"N": ("discover", "list"), "O": ("init", "inited", "list"), "A": ("card", "probe")}

    def __init__(self, env):
        super().__init__(env, None)
        self.want, self.finding, self.rule, self.done_t = None, None, None, None
        self.tools, self.cursor, self.reread, self.busy = [], None, False, None

    def closed(self):
        return self.done_t is not None

    def ask(self, s):
        self.fail(s["what"] == {"VALIDATION": "VALIDATE", "HEALTH": "HEALTH"}[self.env.trace["kind"]] and
                  self.want is None, "FORM", "the wrong or a second ask")
        self.want = self.ORDER[self.letter][0]
        self.want_shake(s["t"])

    def want_shake(self, t):
        if self.want in ("init", "inited"):
            self.owe("shake", t + SOON, "W26", "the handshake does not go on")

    def registry(self, s):
        raise Unjudged("the registry's word in a validation")

    def restart(self, s):
        self.restarted = s["t"]
        self.owed.clear()

    def close(self, s):
        raise Fault("W06", "a close in a validation")

    def noconnect(self, s):
        self.tried_at(s)
        self.fail(s["attempt"] is None, "FORM", "an attempt in a validation")
        reply_can = self.may_try_reply(s["t"])
        if self.done_t is not None and reply_can:
            if "delete" in self.owed:
                raise Unjudged("a try that can be that of a reply or of the DELETE")
            return self.reply_try()
        if self.owed.pop("delete", None) is not None:
            self.deleted = s["t"]
            return None
        if reply_can and (not self.get_due(s["t"]) or self.env.other_course()):  # R10
            if self.busy is None and s["why"] == "NO_CONNECTION":
                raise Unjudged("a try that can be that of a reply or of the next step")
            self.reply_try()
            if s["why"] == "NO_CONNECTION":
                return None
            ex = self.busy or Exchange(self, self.want, None, s["t"], None)
            return self.fact(Fact(ex, "noconnect", s["t"], why=s["why"]))
        self.gate("resume" if self.waiting is not None else self.want, s["t"])
        ex = self.waiting or Exchange(self, self.want, None, s["t"], None)
        ex.resumed, self.waiting = self.waiting is not None, None
        ex.fresh()
        self.owed.clear()
        return self.fact(Fact(ex, "noconnect", s["t"], why=s["why"]))

    def own_params(self, kind, p):
        if kind == "list":
            return "W15", {} if self.cursor is None else {"cursor": self.cursor}
        if kind == "probe":
            self.fail(isinstance(p.get("id"), str) and p["id"] != "", "W33", "GetTask without an id")
            return "W33", dict({"id": p["id"]}, **({"historyLength": 0} if "historyLength" in p else {}))
        raise Fault("W06", "%s goes out in a validation" % kind)

    def gate(self, kind, t):
        """What has to hold for a sending of this kind at t. It changes nothing."""
        self.fail(self.want is not None, "FORM", "a request before the validation was asked for")
        if kind == "delete":
            self.fail(self.done_t is not None, "W29", "the session is ended before the last step")
            return self.gate_delete()
        if kind == "reply":
            return self.gate_reply(t)
        self.fail(self.done_t is None, "W13", "%s goes out after the last step" % kind)
        if kind == "resume":
            return self.gate_resume(t)
        self.fail(kind == self.want and self.busy is None, "W13",
                  "%s goes out, wanted is %s" % (kind, self.want))

    def send(self, o, kind):
        self.gate(kind, o["t"])
        self.fail(o["attempt"] is None, "FORM", "an attempt in a validation")
        if kind == "delete":
            return self.end_session(o)
        if kind == "reply":
            return self.reply(o)
        if kind == "resume":
            ex = self.take_up(o)
            ex.http = o["http"]
            return ex
        self.owed.pop("shake", None)
        rid = o["body"].get("id") if isinstance(o["body"], dict) else None
        self.busy = Exchange(self, kind, rid, o["t"], o["http"], self.session is not None, self.cursor)
        return self.busy

    def finish(self, t):
        self.done_t, self.want = t, "-"
        self.owed.clear()
        if self.letter == "O" and self.session is not None and self.over is None:
            self.owe("delete", t + SOON, "W29", "the end of the session is not asked for")

    def fact(self, f):
        if self.done_t is not None or self.restarted is not None:
            return
        if f.kind == "list" and f.ex.cursor is not None and code(f) == -32602 and not self.reread \
                and common(f) is None:  # W15; the first three rows of W14 go before it
            f.ex.over, self.busy, self.reread, self.cursor, self.tools = True, None, True, None, []
            return
        i, row, said = self.env.tables.first(self.letter, "v", f)
        if i is not None:
            words = {said} if isinstance(said, str) else set(said)
            if i == "A.v04" and ROWS["A.v05"](f):  # W13: both steps are made
                words = {"LOSSY_TRANSLATION AUTH ERROR"}
                self.env.used.add("A.v05")
            for w in words:
                if w.split()[0] not in row["means"]:
                    raise ValueError("%s: the function says %s and the row does not" % (i, w))
            self.env.used.add(i)
            self.card_marks(f)
            f.ex.over, self.busy, self.finding, self.rule = True, None, words, "%s, %s" % (row["rule"], i)
            return self.finish(f.t)
        if f.on == "end" and broke(f):
            return self.broken_stream(f)
        if f.kind == "inited" and f.on == "status" and 200 <= f.status < 300 or f.got == "MINE":
            f.ex.over, self.busy = True, None
            self.advance(f)

    def card_marks(self, f):
        if f.kind == "card" and result(f) is not None:
            self.env.used.update(i for i in ("A.x09", "A.x10") if ROWS[i]({"card": result(f)}))

    def advance(self, f):
        r = result(f)
        if f.kind == "list" and "nextCursor" in r:
            self.cursor = r["nextCursor"]
            self.tools += r["tools"]
            return
        order = self.ORDER[self.letter]
        if f.kind == order[-1]:
            return self.finish(f.t)
        self.want = order[order.index(f.kind) + 1]
        self.want_shake(f.t)

    def against_list(self, f):
        """W15 to W19, once the last page is there. Of several findings the first in W14's order (W13)."""
        r = result(f)
        if f.kind != "list" or r is None or "nextCursor" in r:
            return None
        found, tools = set(), self.tools + r["tools"]
        for cap in self.given["capabilities"]:
            mine = [x for x in tools if x["name"] == cap["remoteName"]]
            if len(mine) != 1 or REMOTE_NAME.fullmatch(cap["remoteName"]) is None:
                found.add("MANIFEST_MISMATCH")
            for tool in mine:  # W13: every finding of every such entry
                self.against_tool(tool, cap, found)
        order = "SCHEMA_MISMATCH", "MANIFEST_MISMATCH", "LOSSY_TRANSLATION TASK"
        return next(({x} for x in order if x in found), None)

    def against_tool(self, tool, cap, found):
        schemas = tool["inputSchema"], tool.get("outputSchema", True)
        if self.letter == "O" and ROWS["O.x24"]({"tool": tool}):
            self.env.used.add("O.x24")
            found.add("LOSSY_TRANSLATION TASK")
        if holds_key(tool["inputSchema"], "x-mcp-header"):
            self.env.used.update({"N.x19"} if self.letter == "N" else ())
            found.add("MANIFEST_MISMATCH")
        if any(schema_refused(s) for s in schemas):
            found.add("SCHEMA_MISMATCH")
        if not same(schemas[0], cap["inputSchema"]) or not same(schemas[1], cap["outputSchema"]) \
                or tool.get("annotations", {}).get("readOnlyHint") is False:
            found.add("MANIFEST_MISMATCH")

    def compare(self, e):
        health = self.env.trace["kind"] == "HEALTH"
        want = []
        if self.finding is not None:
            want = [("INCOMPATIBLE", w.split()[0], sorted(w.split()[1:])) for w in sorted(self.finding)]
        elif self.done_t is not None:
            want = [("VERIFIED", None, [])]
        if health:
            if self.restarted is not None:
                raise Unjudged("a restart in a health check")
            good = self.given["health"] == "GOOD"
            want = [("HEALTH_LOST", "HEALTH_LOST", []) if x[0] == "INCOMPATIBLE" else
                    ("HEALTH_KEPT" if good else "HEALTH_RESTORED", None, []) for x in want]
        elif self.restarted is not None:
            want.append(("INCOMPATIBLE", "GATEWAY_RESTARTED", []))
        self.fail(want, "W13", "the trace ends and %s is not answered" % self.want)
        said = (e["result"], e["reason"], sorted(e["lostSemantics"]))
        if said not in want:
            rule = "W21" if health else "P79" if self.restarted is not None else self.rule or "W13"
            raise Fault(rule, "the trace says %s, the checker reads %s" % (short(said), short(want)))


# ------------------------------------------------------------------------------------------------------- one trace
class Env:
    def __init__(self, trace, tables, course=()):
        self.trace, self.tables, self.letter, self.given = trace, tables, PAIRS[trace["pair"]], trace["given"]
        self.used, self.ids, self.messages = set(), set(), {}
        self.word = None  # the registry's word: the form shows no release, so it holds to the end (P37)
        self.course, self.met = course, 0  # R10: which of the places where two courses are open takes the other one
        self.may_be_down = False  # a restart follows, and before it no sending or try shows that the gateway runs
        self.ran = -1  # the last moment at which a sending or a try shows that the gateway ran
        self.allowed = {c["row"]: -1 for c in trace["expect"]["mustNotGoOut"]}

    def other_course(self):
        self.met += 1
        return self.met - 1 in self.course

    def look(self, talks, since, until):
        """Between two steps nothing changes but the time: up to when does a gate let each claimed message through?"""
        for i in self.allowed:
            for k in talks if i in KINDS else ():
                last = k.latest("probe" if KINDS[i] == "get" and k.call is None else KINDS[i], until)
                if last is not None and last >= since:
                    self.allowed[i] = max(self.allowed[i], last)

    def run(self):
        t = self.trace
        talks = [Call(self, c) for c in t["calls"]] if t["kind"] == "CALL" else [Check(self)]
        by_call, owner, steps, since = {k.call: k for k in talks}, {}, t["steps"], 0
        for n, s in enumerate(steps):
            self.look(talks, since, s["t"])
            since = s["t"]
            self.may_be_down = next((x["kind"] == "restart" for x in steps[n:] if x["kind"] in SHOWS), False)
            for k in talks:
                k.clock(s["t"])
            kind = s["kind"]
            self.ran = s["t"] if kind in ("out", "noconnect", "close") else self.ran
            self.word = s["word"] if kind == "registry" else self.word
            if kind in ("registry", "restart"):
                for k in talks:
                    getattr(k, kind)(s)
            elif kind in ("ask", "out", "noconnect"):
                k = by_call[s["call"]]
                getattr(k, kind)(s)
                if kind == "out":
                    owner[s["http"]] = k
            elif kind == "close":
                owner[s["http"]].close(s)
            else:
                later = [x for x in steps[n + 1:] if x.get("http") == s["http"]]
                k = owner[s["http"]]
                k.answer(s, later)
        self.look(talks, since, NEVER)
        self.may_be_down = False
        for k in talks:
            k.clock(NEVER)
        for e in t["expect"]["calls"]:
            if by_call[e["call"]].phase is None:
                raise Fault("FORM", "a call that nobody asked for")
            by_call[e["call"]].compare(e)
        if t["kind"] != "CALL":
            talks[0].compare(t["expect"]["check"])
        self.claims()

    def claims(self):
        for c in self.trace["expect"]["mustNotGoOut"]:
            i, row = c["row"], self.tables.rows.get(c["row"])
            if row is None or i[0] != self.letter or row["direction"] == "IN":
                raise Fault("FORM", "%s in mustNotGoOut" % i)
            for s in self.trace["steps"]:
                if s["kind"] in ("out", "close") and s["t"] >= c["from"]:
                    o = dict(s, headers={k.lower(): v for k, v in s.get("headers", {}).items()})
                    if ROWS[i](o):
                        raise Fault(row.get("rule", "W06"), "%s goes out at %d and must not from %d on"
                                    % (i, s["t"], c["from"]))
            if c["from"] <= self.allowed[i]:
                raise Fault(row["rule"], "%s is said not to go out from %d on; the rules allow it up to %d"
                            % (i, c["from"], min(self.allowed[i], 9999999)))
            self.used.add(i) if i[2] == "x" else None


def judge(trace, tables):
    """(word, rule, text, rows used). Each course is judged by itself (R10); the first one that is right counts, then
    one that cannot be judged, then the first."""
    said, todo = [], [()]
    while todo and len(said) < 64:
        course = todo.pop(0)
        answer, met = judge_one(trace, tables, course)
        if answer[0] == "OK":
            return answer
        said.append(answer)
        todo += [course + (n,) for n in range(course[-1] + 1 if course else 0, met)]
    if todo:
        return "UNJUDGED", None, "more than 64 courses are open", said[0][3]
    return next((x for x in said if x[0] == "UNJUDGED"), said[0])


def judge_one(trace, tables, course):
    env = Env(trace, tables, course)
    return judge_env(env), env.met


def judge_env(env):
    try:
        env.run()
        return "OK", None, None, env.used
    except Fault as e:
        return "FAULT", e.rule, e.text, env.used
    except Unjudged as e:
        return "UNJUDGED", None, str(e), env.used
    except RecursionError:
        return "UNJUDGED", None, "a depth that the checker cannot follow", env.used
    except (KeyError, TypeError, AttributeError, ValueError, IndexError) as e:
        return "FAULT", "FORM", "the checker cannot read it: %s %s" % (type(e).__name__, e), env.used


def unread(trace):
    """What the schema of the form cannot say: a step out of its place, two headers of one name in a message, ends in
    another order than the calls. The first such thing, or None."""
    calls, steps, expect = [c["call"] for c in trace["calls"]], trace["steps"], trace["expect"]
    if (trace["kind"] == "CALL") != bool(calls) or bool(calls) != (expect["check"] is None):
        return "a call and a validation in one"
    if [e["call"] for e in expect["calls"]] != calls or len(set(calls)) != len(calls):
        return "not one end for each call, in the order of the calls"
    if (trace["kind"] == "HEALTH") != (trace["given"]["health"] is not None):
        return "the health before belongs to a health check alone"
    if [s["t"] for s in steps] != sorted(s["t"] for s in steps):
        return "the times are not in order"
    last, answered = {}, set()
    for s in steps:
        name, kind, heads = s.get("http"), s["kind"], s.get("headers", {})
        if len({h.lower() for h in heads}) != len(heads):
            return "%s: two headers with one name" % name
        if name is not None and (kind == "out") == (name in last):
            return "%s: sent twice, or an answer to nothing" % name
        if kind in ("status", "body", "event", "comment", "end"):
            if last[name] == "end" or last[name] == "body" and kind != "end" \
                    or kind == "body" and last[name] in ("event", "comment"):
                return "%s: %s after %s" % (name, kind, last[name])
            if kind != "end" and (kind == "status") == (name in answered):
                return "%s: a second status, or a %s without one" % (name, kind)
            if name in answered and s.get("how") == "BROKEN_BEFORE_FIRST_BYTE":
                return "%s: an answer to a request that did not go out" % name
            answered.add(name)
        if name is not None:
            last[name] = kind
    return None


def traces_of(path, form):
    """The traces of one file. ValueError if it has not the form, holds no trace, or unread() names something."""
    raw = Path(form).read_bytes()
    if hashlib.sha256(raw).hexdigest() != FORM:
        raise ValueError("%s has other bytes than the form that this file was written from" % Path(form).name)
    value, form = strict(Path(path).read_bytes().decode("ascii")), strict(raw.decode("ascii"))
    if not isinstance(value, dict) or set(value) != {"traces", "notReached"}:
        raise ValueError("not the two members traces and notReached")
    if not isinstance(value["traces"], list) or not value["traces"]:
        raise ValueError("no trace")
    for n, trace in enumerate(value["traces"], 1):
        if not fits(trace, form["$defs"]["trace"], form):
            raise ValueError("trace %d has not the form" % n)
        why = unread(trace)
        if why is not None:
            raise ValueError("%s, %s" % (trace["id"], why))
    if len({t["id"] for t in value["traces"]}) != len(value["traces"]):
        raise ValueError("an id twice")
    if not fits(value, form, form):
        raise ValueError("not the form of a file")
    return value["traces"]


def main(argv):
    if len(argv) < 6 or argv[1] != "--tables" or argv[3] != "--form" or argv[6:] not in ([], ["--rows"]):
        print(__doc__)
        return 2
    try:
        tables = Tables(argv[2])
        traces = traces_of(argv[5], argv[4])
    except (ValueError, RecursionError, Unjudged, OSError) as error:
        why = "%s: %s" % (Path(error.filename or "").name, error.strerror) if isinstance(error, OSError) else str(error)
        print("NOT_JUDGED", Path(argv[5]).name, why or type(error).__name__)
        return 3
    count, all_used, gaps = {"OK": 0, "FAULT": 0, "UNJUDGED": 0}, set(), []
    for trace in traces:
        word, rule, text, used = judge(trace, tables)
        count[word] += 1
        all_used |= used if word == "OK" else set()
        print(trace["id"], word, *([rule] if rule else []), *([text] if text else []))
        gap = sorted(i for i in trace["reaches"] if i[0] != "W" and i not in used)
        if gap and word == "OK":
            gaps.append("%s says it reaches %s; the checker did not use it there" % (trace["id"], " ".join(gap)))
    print("\n".join(gaps)) if gaps else None
    print("traces %d: OK %d, FAULT %d, UNJUDGED %d" % (len(traces), count["OK"], count["FAULT"], count["UNJUDGED"]))
    print("rows used in OK traces: %d of %d" % (len(all_used), len(tables.rows)))
    if "--rows" in argv:
        print("not used:", " ".join(sorted(set(tables.rows) - all_used)))
    return 1 if count["FAULT"] or count["UNJUDGED"] else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
