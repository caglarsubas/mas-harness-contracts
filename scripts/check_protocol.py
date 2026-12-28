"""Checks the protocol gateway's vectors: single documents and sequences. Standard library only.

usage: check_protocol.py --schemas DIR [--schemas DIR ...] --openapi FILE FILE [FILE ...]
Each FILE holds {"documents": [...]} or {"sequences": [...]}. Exit code 0: each vector is judged as it says; 1: one is
not; 3: a file has not this form or holds no vector, and nothing was judged.
What one document can show of a rule is read from its schema ("$comment" is the rule's number). What takes more than
one document stands here; a schema's rule is named here too when a document has the right form and does not fit what
happened. The rules in words: docs/protocol-api.md.
"""
from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path
from urllib.parse import urljoin

BASE = "https://harness.planeon.ai/schemas/v1alpha1/"
MAX_BODY, MAX_DEPTH, MAX_OUTPUT, MAX_AHEAD_MS, KEEP_MS = 1048576, 16, 8388608, 300000, 86400000
END_STORE_MS = 1000  # an end, a registry's word and a validation cut off are stored at most this long after the cause
MAX_CAPABILITIES = 256
MAX_READINGS = 4096  # of one sequence; if none of them is right and there are more, it is not judged: "READINGS"
ACTS = ("stored", "sent", "answer")  # only a gateway that runs does this
CALLING = ("ACCEPTED", "NEGOTIATING", "RUNNING")
REST = ("INPUT_REQUIRED", "AUTH_REQUIRED")
ENDED = ("SUCCEEDED", "CANCELLED", "TIMED_OUT", "FAILED", "OUTCOME_UNKNOWN")
# each state: its own rule, and what remoteExecution can be in it
OWN = {"ACCEPTED": ("P28", "NOT_SENT"), "NEGOTIATING": ("P28", "NOT_SENT"), "RUNNING": ("P28", "POSSIBLE"),
       "INPUT_REQUIRED": ("P28", "ANSWERED"), "AUTH_REQUIRED": ("P28", "ANSWERED"), "SUCCEEDED": ("P27", "ANSWERED"),
       "FAILED": ("P23", "NOT_SENT ANSWERED"), "TIMED_OUT": ("P24", "NOT_SENT ANSWERED"),
       "CANCELLED": ("P25", "NOT_SENT ANSWERED"), "OUTCOME_UNKNOWN": ("P26", "POSSIBLE")}
I_NEXT = {None: ("ACCEPTED",), "ACCEPTED": ("NEGOTIATING", "FAILED", "TIMED_OUT", "CANCELLED"),
          "NEGOTIATING": ("RUNNING", "FAILED", "TIMED_OUT", "CANCELLED"),
          "RUNNING": ("RUNNING", "SUCCEEDED", *REST, "FAILED", "CANCELLED", "TIMED_OUT", "OUTCOME_UNKNOWN")}
E_NEXT = {None: ("DECLARED",), "DECLARED": ("VALIDATING",), "VALIDATING": ("VERIFIED", "INCOMPATIBLE"),
          "INCOMPATIBLE": ("VALIDATING",), "VERIFIED": ("ACTIVE", "VALIDATING"), "ACTIVE": ("DEGRADED",),
          "DEGRADED": ("ACTIVE",), "DISABLED": ("DECLARED",), "REVOKED": ()}
ROUTES = {"register": ("/protocol/v1/endpoints", "post"),
          "read-endpoint": ("/protocol/v1/endpoints/{endpointId}", "get"),
          "validate": ("/protocol/v1/endpoints/{endpointId}:validate", "post"),
          "activate": ("/protocol/v1/endpoints/{endpointId}:activate", "post"),
          "list": ("/protocol/v1/endpoints/{endpointId}/capabilities", "get"),
          "invoke": ("/protocol/v1/capabilities/{capabilityId}:invoke", "post"),
          "cancel": ("/protocol/v1/invocations/{invocationId}:cancel", "post"),
          "read-invocation": ("/protocol/v1/invocations/{invocationId}", "get")}
SHA, UUID, STAMP = "sha256:" + "0" * 64, "00000000-0000-4000-8000-000000000000", "2026-01-01T00:00:00Z"
# what a single vector holds besides id, text and expect
MEMBERS = {"document": ("kind", "schema", "document"), "body": ("kind", "schema", "recipe"),
           "header": ("kind", "header", "value"), "error": ("kind", "status", "document"),
           "deadline": ("kind", "nowUnixMs", "deadlineUnixMs", "timeoutSeconds")}
# a refusal that nothing in the sequence calls for: the rule that names its cause
WHY = {"ENDPOINT_NOT_ACTIVE": "P37", "CAPABILITY_CHANGED": "P20", "SIDE_EFFECT_NOT_ADMITTED": "P34",
       "CAPACITY_EXCEEDED": "P58", "DEADLINE_EXCEEDED": "P55", "STATE_CONFLICT": "P36", "UNSUPPORTED_PROTOCOL": "P15",
       "LOSSY_TRANSLATION": "P45"}


# ------------------------------------------------------------------------------------------------ schemas
class Schemas:
    """The part of JSON Schema 2020-12 that these documents use. An unknown keyword is an error, never ignored."""

    SILENT = {"$schema", "$id", "$defs", "$comment", "title", "description", "then", "else", "x-rule"}
    TYPES = {"object": dict, "array": list, "string": str, "boolean": bool, "null": type(None)}

    def __init__(self, folders):
        self.by_id = {}
        for folder in folders:
            for path in sorted(Path(folder).rglob("*.schema.json")):
                value = json.loads(path.read_text())
                self.by_id[value["$id"]] = value

    def resolve(self, reference, base):
        target, _, pointer = urljoin(base, reference).partition("#")
        value = self.by_id[target]
        for part in [p for p in pointer.split("/") if p]:
            value = value[part.replace("~1", "/").replace("~0", "~")]
        return value, target

    def check(self, name, value):
        """The numbers of the broken rules, in order of finding."""
        schema, base = self.resolve(name, BASE)
        found = []
        for rule in self.walk(schema, value, base, "FORM"):
            for number in rule.split():
                if number not in found:
                    found.append(number)
        return found

    def walk(self, schema, value, base, rule):
        rule = schema.get("$comment", rule)
        for word, want in schema.items():
            if word not in self.SILENT:
                yield from getattr(self, "k_" + word.replace("$", ""))(schema, want, value, base, rule)

    def ok(self, schema, value, base):
        return next(self.walk(schema, value, base, "x"), None) is None

    @staticmethod
    def same(a, b):
        return json.dumps(a, sort_keys=True) == json.dumps(b, sort_keys=True)

    def k_ref(self, schema, want, value, base, rule):
        target, new_base = self.resolve(want, base)
        yield from self.walk(target, value, new_base, rule)

    def k_type(self, schema, want, value, base, rule):
        if want == "integer":
            good = isinstance(value, int) and not isinstance(value, bool)
        else:
            good = isinstance(value, self.TYPES[want])
        if not good:
            yield rule

    def k_const(self, schema, want, value, base, rule):
        if not self.same(want, value):
            yield rule

    def k_enum(self, schema, want, value, base, rule):
        if not any(self.same(one, value) for one in want):
            yield rule

    def k_pattern(self, schema, want, value, base, rule):
        if isinstance(value, str) and not re.search(want, value):
            yield rule

    def k_minLength(self, schema, want, value, base, rule):
        if isinstance(value, str) and len(value) < want:
            yield rule

    def k_maxLength(self, schema, want, value, base, rule):
        if isinstance(value, str) and len(value) > want:
            yield rule

    def k_minimum(self, schema, want, value, base, rule):
        if isinstance(value, (int, float)) and not isinstance(value, bool) and value < want:
            yield rule

    def k_maximum(self, schema, want, value, base, rule):
        if isinstance(value, (int, float)) and not isinstance(value, bool) and value > want:
            yield rule

    def k_minItems(self, schema, want, value, base, rule):
        if isinstance(value, list) and len(value) < want:
            yield rule

    def k_maxItems(self, schema, want, value, base, rule):
        if isinstance(value, list) and len(value) > want:
            yield rule

    def k_uniqueItems(self, schema, want, value, base, rule):
        if want and isinstance(value, list) and len({json.dumps(v, sort_keys=True) for v in value}) != len(value):
            yield rule

    def k_items(self, schema, want, value, base, rule):
        for one in value if isinstance(value, list) else ():
            yield from self.walk(want, one, base, rule)

    def k_required(self, schema, want, value, base, rule):
        if isinstance(value, dict) and any(name not in value for name in want):
            yield rule

    def k_properties(self, schema, want, value, base, rule):
        for name, part in want.items() if isinstance(value, dict) else ():
            if name in value:
                yield from self.walk(part, value[name], base, rule)

    def k_additionalProperties(self, schema, want, value, base, rule):
        if want is not False:
            raise ValueError("an open object")
        if isinstance(value, dict) and set(value) - set(schema["properties"]):
            yield rule

    def k_allOf(self, schema, want, value, base, rule):
        for part in want:
            yield from self.walk(part, value, base, rule)

    def k_anyOf(self, schema, want, value, base, rule):
        if not any(self.ok(part, value, base) for part in want):
            yield rule

    def k_oneOf(self, schema, want, value, base, rule):
        fits = sum(self.ok(part, value, base) for part in want)
        if fits == 1:
            return
        # {null or X}: name the rule inside X
        if fits == 0 and value is not None and len(want) == 2 and want[0] == {"type": "null"}:
            yield from self.walk(want[1], value, base, rule)
        else:
            yield rule

    def k_not(self, schema, want, value, base, rule):
        if self.ok(want, value, base):
            yield rule

    def k_if(self, schema, want, value, base, rule):
        part = schema.get("then" if self.ok(want, value, base) else "else")
        if part is not None:
            yield from self.walk(part, value, base, rule)


# ------------------------------------------------------------------------------------------------ single documents
class Twice(ValueError):
    pass


def pairs(items):
    out = dict(items)
    if len(out) != len(items):
        raise Twice()
    return out


def constant(name):
    raise ValueError(name)


def number(text):
    value = float(text)
    if value in (float("inf"), float("-inf")):
        raise ValueError(text)
    return value


def depth(text):
    level = most = 0
    inside = escaped = False
    for sign in text:
        if inside:
            if escaped:
                escaped = False
            elif sign == "\\":
                escaped = True
            elif sign == '"':
                inside = False
        elif sign == '"':
            inside = True
        elif sign in "[{":
            level += 1
            most = max(most, level)
        elif sign in "]}":
            level -= 1
    return most


def read_json(raw):
    """P53: strict JSON. Returns (value, code)."""
    if len(raw) > MAX_BODY:
        return None, "INVALID_REQUEST"
    try:
        text = raw.decode("utf-8")
        if text.startswith("\ufeff"):
            raise ValueError("mark")
        if depth(text) > MAX_DEPTH:
            return None, "INVALID_REQUEST"
        value = json.loads(text, object_pairs_hook=pairs, parse_constant=constant, parse_float=number)
        json.dumps(value, ensure_ascii=False).encode("utf-8")
        return value, None
    except (ValueError, RecursionError):
        return None, "MALFORMED_JSON"


def build(recipe):
    """Bytes from a recipe: a list of {"text"} or {"hex"} parts, each with an optional "times"."""
    return b"".join((bytes.fromhex(p["hex"]) if "hex" in p else p["text"].encode("utf-8")) * p.get("times", 1)
                    for p in recipe)


def deadline_code(now, deadline, timeout_seconds):
    """P55: the deadline lies ahead, at most 300,000 ms, and within the endpoint's own timeout. Nothing is cut."""
    if deadline <= now:
        return "DEADLINE_EXCEEDED"
    return "INVALID_REQUEST" if deadline - now > min(MAX_AHEAD_MS, timeout_seconds * 1000) else None


class Documents:
    def __init__(self, schemas, openapi):
        self.schemas, self.openapi = schemas, openapi

    def check(self, vector):
        """(numbers of the broken rules, code or None)"""
        return getattr(self, "on_" + vector["kind"].replace("-", "_"))(vector)

    def on_document(self, vector):
        value = vector["document"]
        found = self.schemas.check(vector["schema"], value)
        asked = vector["schema"].endswith(("-request.schema.json", "-registration.schema.json"))
        code = "INVALID_REQUEST" if found and asked else None  # only a request is answered with a code
        if asked and "P15" in found and isinstance(value, dict) and value.get("protocol") in ("openapi", "asyncapi"):
            code = "UNSUPPORTED_PROTOCOL"
        listed = vector["schema"] == "protocol/capability-list.schema.json"
        if not found and (listed or vector["schema"] == "protocol/capability-manifest.schema.json"):
            names = [c["capabilityId"] for c in (value["manifest"] if listed else value)["capabilities"]]
            if len(set(names)) != len(names):
                return ["P22"], None
            if listed and value["manifest"]["endpointId"] != value["endpointId"]:
                return ["P78"], None
        if not found and vector["schema"] == "protocol/endpoint.schema.json":
            if (value["activeVersion"] == value["endpointVersion"]) != (value["state"] in ("ACTIVE", "DEGRADED")):
                found = ["P19"]
            if value["state"] in ("DISABLED", "REVOKED") and value["activeVersion"] is not None:
                found = ["P80"]
        if not found and vector["schema"] == "events/protocol-cloud-event.schema.json":
            if value["partitionkey"] != value["organizationid"]:
                found = ["P63"]
            if value["data"]["aggregateId"] != value["subject"]:
                found = ["P62"]
            if value["data"]["aggregateVersion"] != value["sequence"]:
                found = ["P64"]
        return found, code

    def on_body(self, vector):
        value, code = read_json(build(vector["recipe"]))
        if code:
            asked = vector["schema"].endswith(("-request.schema.json", "-registration.schema.json"))
            return ["P53"], code if asked else None
        found, code = self.on_document({"schema": vector["schema"], "document": value})
        if not found and "argumentsJson" in value:
            _, inner = read_json(value["argumentsJson"].encode("utf-8"))
            if inner:
                return ["P53"], "INVALID_REQUEST"
        return found, code

    def on_header(self, vector):
        where = self.openapi["components"]
        if vector["header"] == "Retry-After":
            part = where["responses"]["Error429"]["headers"]["Retry-After"]
        else:
            part = next(p for p in where["parameters"].values() if p["name"] == vector["header"])
        if vector["value"] is None:
            good = not part["required"]
        else:
            good = self.schemas.ok(part["schema"], vector["value"], BASE)
        return ([] if good else [part["x-rule"]]), (
            None if good or vector["header"] == "Retry-After" else "INVALID_REQUEST")

    def on_error(self, vector):
        name = "protocol/error.schema.json#/$defs/http%d" % vector["status"]
        return self.schemas.check(name, vector["document"]), None

    def on_deadline(self, vector):
        code = deadline_code(vector["nowUnixMs"], vector["deadlineUnixMs"], vector["timeoutSeconds"])
        return (["P55"] if code else []), code


# ------------------------------------------------------------------------------------------------ sequences
class Enough(Exception):
    """A further reading has broken a rule: the rest of it need not be read."""


class Sequence:
    def __init__(self, schemas, openapi, value, forget=False, plan=None):
        self.schemas, self.openapi, self.value, self.broken = schemas, openapi, value, []
        self.forget, self.owner, self.denied = forget, {}, {}
        self.first, self.plan, self.trail, self.reach = plan is None, plan or [], [], None
        self.open, self.read = {}, {}
        self.ends, self.calls, self.keys, self.asks, self.past = {}, {}, {}, {}, {}
        self.events, self.taken, self.numbers, self.now, self.up = {}, set(), {}, 0, 0
        event = schemas.by_id[BASE + "events/protocol-cloud-event.schema.json"]
        self.kinds = [(p["if"]["properties"]["type"]["const"], p["then"]["properties"]["data"])
                      for p in event["allOf"]]

    def bad(self, rule):
        if self.reach is None:
            self.reach = len(self.trail)
        if rule not in self.broken:
            self.broken.append(rule)
        if not self.first:
            raise Enough()

    def need(self, truth, rule):
        if not truth:
            self.bad(rule)
        return bool(truth)

    def run(self):
        """The broken rules of the first reading, or none if one reading breaks none. Three things may be so or not, and
        each reading is tried: after 24 hours a key and a record are known (P14); an open cancel counts (settle); a
        stored change belongs to this or that request (whose, admit). Whether an open request held the next one with its
        key, and whether a cancel that changes nothing was admitted, is told by what comes later (in_turn, claimed)."""
        if self.schemas.check("https://harness.planeon.ai/fixtures/protocol/sequence.schema.json", self.value):
            return ["FORM"]
        found, tried = self.walk(), 1
        for forget in (False, True)[:1 + (self.value["steps"][-1]["t"] >= KEEP_MS)]:
            plan = [] if forget else self.next_plan()
            while found and plan is not None:
                if tried == MAX_READINGS:
                    return ["READINGS"]
                one, tried = Sequence(self.schemas, self.openapi, self.value, forget, plan), tried + 1
                try:
                    found = one.walk() and found
                except Enough:
                    pass
                plan = one.next_plan()
        return found

    def pick(self, many):
        """One of several readings, by its number; the first one unless the plan names another."""
        if many < 2:
            return 0
        at = len(self.trail)
        self.trail.append((self.plan[at] if at < len(self.plan) else 0, many))
        return self.trail[-1][0]

    def next_plan(self):
        """The picks of the next reading. What was picked after the first broken rule cannot mend it."""
        trail = self.trail[:self.reach]
        while trail and trail[-1][0] + 1 == trail[-1][1]:
            trail.pop()
        return [taken for taken, _ in trail[:-1]] + [trail[-1][0] + 1] if trail else None

    def settle(self):
        """Which requests are open: the sequence does not show whether they counted. Answered 500, or the caller hung
        up, or without an answer although the gateway restarted or an earlier request had the same key. The value is
        what the first reading takes. Any other request without an answer counts: its answer is still to come."""
        steps, ends, keys = self.value["steps"], {}, set()
        for s in steps:
            if s["kind"] in ("answer", "hangup"):
                ends.setdefault(s["ref"], s.get("code", "HANGUP"))
        up = max((n for n, s in enumerate(steps) if s["kind"] == "restart"), default=-1)
        for n, s in enumerate(steps):
            if s["kind"] == "request" and s["key"]:
                behind = (s["organizationId"], s["key"]) in keys
                keys.add((s["organizationId"], s["key"]))
                if ends.get(s["ref"]) in ("INTERNAL_ERROR", "HANGUP") or (s["ref"] not in ends and (behind or n < up)):
                    self.open[s["ref"]] = ends.get(s["ref"]) != "INTERNAL_ERROR"
        self.denied = {r: code for r, code in ends.items() if code not in (None, "INTERNAL_ERROR", "HANGUP")}

    def counts(self, ask):
        """Does this cancel count? If it is open, one reading says yes and another no."""
        ref = ask["ref"]
        if ask["passed"] and not ask["bound"]:
            return False
        if ask["bound"] or ref not in self.open:
            return ask["bound"] or ref not in self.denied
        if ref not in self.read:
            self.read[ref] = self.open[ref] != bool(self.pick(2))
        return self.read[ref]

    def can_be(self):
        """Can the sequence start like this? Active is the version that is ACTIVE or DEGRADED, at most one of an
        endpoint; no version stands twice; DISABLED and REVOKED are the state of all versions or of none (P80)."""
        ends = {}
        for e in self.value["start"]["endpoints"]:
            ends.setdefault((e["organizationId"], e["endpointId"]), []).append(e)
            if e["active"] != (e["state"] in ("ACTIVE", "DEGRADED")):
                return False
        return all(sum(e["active"] for e in end) < 2 and len({e["version"] for e in end}) == len(end)
                   and (len({e["state"] for e in end}) == 1 or not {"DISABLED", "REVOKED"} & {e["state"] for e in end})
                   for end in ends.values())

    def manifest(self, capabilities):
        self.need(len({c["capabilityId"] for c in capabilities}) == len(capabilities), "P22")
        self.need(len(capabilities) <= MAX_CAPABILITIES, "P57")

    def walk(self):
        self.settle()
        if not self.can_be():
            return ["FORM"]
        for e in self.value["start"]["endpoints"]:
            self.manifest(e["capabilities"])
            one = self.ends.setdefault((e["organizationId"], e["endpointId"]), {"versions": {}, "active": None})
            one["versions"][e["version"]] = dict(e, checked=None, reason="?", lost="?", started=True)
            if e["active"]:
                one["active"] = e["version"]
                if not self.own((e["organizationId"], e["endpointId"]), e["capabilities"]):
                    return ["FORM"]
        for step in self.value["steps"]:
            if step["t"] < self.now:
                return ["FORM"]
            self.now = step["t"]
            if self.forget:
                self.drop()
            if step["kind"] in ACTS:
                self.in_time()
            if getattr(self, "on_" + step["kind"])(step) == "FORM":
                return ["FORM"]
            self.watch()
        return self.broken

    def drop(self):
        """P14: what was kept for 24 hours is unknown again. A request from before may still be answered with it."""
        for name in [n for n, c in self.calls.items() if c["ended"] is not None and self.now - c["ended"] >= KEEP_MS]:
            self.past[name] = self.calls.pop(name)
            self.numbers.pop(name, None)
        for name, old in list(self.keys.items()):
            ask = self.asks[old["ref"]]
            if ((name[0], ask["body"]["invocationId"]) not in self.calls if old["route"] == "invoke"
                    else self.now - ask["bound_at"] >= KEEP_MS):
                del self.keys[name]

    def own(self, name, capabilities):
        """P36: a capability belongs to the first endpoint that activates it. False if another one has it."""
        return all([self.owner.setdefault((name[0], c["capabilityId"]), name) == name for c in capabilities])

    def in_time(self):
        """Every open bound is asked at every act of the gateway, with the state before it, and nowhere else. Only an
        act shows that the gateway ran; a bound that was over by then was missed, whatever comes later."""
        for call in self.calls.values():
            for rule in self.overdue(call) if call["record"]["state"] not in ENDED else ():
                self.bad(rule)
        for end in self.ends.values():
            if end.get("word") is not None:  # P80: the state after the registry's word
                self.need(self.now <= max(end["word"], self.up) + END_STORE_MS, "P80")
            for one in end["versions"].values():  # P79: the end of a validation that a restart cut off
                self.need(not one.get("cut") or self.now <= self.up + END_STORE_MS, "P79")

    def overdue(self, call):
        """The rules whose time to store the end or the rest of this call is over. P38 counts from the deadline, P39
        from the restart, P82 from the withdrawal, P23 from the ask, P29 from the answer, P74 from the closing. A
        request for input that the deadline overtakes gives no rest any more: P38 bounds it."""
        found = []

        def over(since, rule):
            if self.now > since + END_STORE_MS and rule not in found:
                found.append(rule)
        over(max(call["deadline"], self.up), "P38")  # if the gateway was down, it counts from the restart
        if call["cut"]:  # P39 goes first, also after the registry's word
            over(self.up, "P39")
            return found + ["P82"] * ("P39" in found and call["revoked"] is not None)
        state, words = call["record"]["state"], [w for w in (call["out"], call["revoked"]) if w is not None]
        if call["final"]:
            over(call["taken"], "P29")
        elif call["rest"] and state not in REST and call["taken"] + END_STORE_MS < call["deadline"]:
            over(call["taken"], "P29")
        if state in ("ACCEPTED", "NEGOTIATING"):
            asks = [a["t"] for a in self.asks.values() if self.asks_cancel(a, call)]
            if asks:
                over(min(asks), "P23")
            if words:
                over(min(words), "P82")
        elif call["revoked"] is not None and (state == "RUNNING" or call["final"]):  # at rest: a confirmed cancel
            over(call["revoked"], "P82")
        if call["out"] is not None and state == "RUNNING" and not (call["final"] or call["rest"]) and (
                self.gone(call) or call["sent"] < call["record"]["attempts"]):  # nothing is out any more
            over(max(call["out"], call["lost_at"]), "P82")
        if call["closed"] is not None:
            over(call["closed"], "P74")
        return found

    # -------------------------------------------------------------------------------------------- requests
    def active(self, org, capability):
        """The endpoint that has the capability, its version that takes calls, and its newest version that names it."""
        def named(end, started=False):
            return next((v for _, v in sorted(end["versions"].items(), reverse=True) if (v["started"] or not started)
                         and any(c["capabilityId"] == capability for c in v["capabilities"])), None)
        name = self.owner.get((org, capability))
        if name is None:  # a version of the start may have been active before: the sequence does not tell
            name = next((n for n, end in self.ends.items() if n[0] == org and named(end, True)), None)
        end = self.ends.get(name)
        return (name, end["versions"].get(end["active"]), named(end)) if end else (None, None, None)

    def missing(self, ask):
        """P02: is the target unknown? None if the sequence does not tell."""
        org, target, route = ask["organizationId"], ask["target"], ask["route"]
        if route == "register":
            return False
        if route in ("cancel", "read-invocation"):
            return (org, target) not in self.calls
        if route == "invoke":
            known = (org, target) in self.owner
            return False if known else None if self.active(org, target)[0] else True
        end = self.ends.get((org, target))
        return end is None or (route in ("validate", "activate") and ask["body"]["version"] not in end["versions"])

    def marks(self, ask, arrival=False):
        """What forbids this request at this moment: (rule, code)."""
        route, org = ask["route"], ask["organizationId"]
        if route == "invoke":
            name, now, any_version = self.active(org, ask["target"])
            return self.causes(name, now, any_version, ask["target"], ask["body"], arrival) if name else []
        if route == "list":
            end = self.ends.get((org, ask["target"]))
            return [("P37", "ENDPOINT_NOT_ACTIVE")] if end is None or end["active"] is None else []
        return ([("P36", "STATE_CONFLICT")] * self.conflict(ask)
                + [("P21", "CAPABILITY_CHANGED")] * self.other_digest(ask))

    def watch(self):
        """What forbids a waiting request between its arrival and its answer; since when a cancel changes nothing."""
        for ask in self.asks.values():
            if not (ask["answered"] or ask["bound"] or ask["void"]):
                if ask["idle_at"] is None and self.changes_nothing(ask):
                    ask["idle_at"] = self.now
                found = self.marks(ask)
                ask["between"] |= {code for _, code in found}
                ask["free"] = ask["free"] or not found

    def on_request(self, s):
        if s["ref"] in self.asks:
            return "FORM"
        ask = self.asks[s["ref"]] = dict(s, policy=None, limits="NOT_READ", answered=False, admitted=False, gone=False,
                                         low=False, causes=[], stored_before=None, same=None, clash=None, absent=False,
                                         bound=False, bound_at=None, version=None, stood=None,
                                         void=False, between=set(), free=False, passed=False, idle=False,
                                         idle_at=None)
        org, body, target = s["organizationId"], s["body"], s["target"]
        self.relate(ask)
        ask["absent"] = self.missing(ask)
        if s["route"] in ("read-endpoint", "validate", "activate", "list"):
            if ask["same"]:
                ask["stood"] = self.view(self.ends.get((org, target)), ask["version"])
        elif s["route"] in ("cancel", "read-invocation"):
            call = self.calls.get((org, target))
            ask["stored_before"] = dict(call["record"]) if call else None
        elif s["route"] == "invoke":
            call = self.calls.get((org, body["invocationId"]))
            if call:
                ask["stored_before"] = dict(call["record"])
        if not ask["same"] and not ask["clash"]:
            ask["causes"] = self.marks(ask, True)
        return None

    def bind(self, ask):
        """The record that this request asked for is stored: from now on its key is taken."""
        self.in_turn(ask)
        self.need(not ask["passed"], "P08")  # the next request with its key went first: this one was refused
        # P14: a cancel that changes nothing may have been admitted as soon as that was so, long before its answer
        ask["bound"], ask["bound_at"] = True, self.now if ask["idle_at"] is None else ask["idle_at"]
        self.keys.setdefault((ask["organizationId"], ask["key"]),
                             {k: ask[k] for k in ("ref", "route", "target", "bodyDigest", "version")})

    def in_turn(self, ask):
        """P08: while an earlier request with the same key is neither admitted nor refused, this one waits. One that is
        open, or that is seen to be refused later, may have been refused already: only so can this one be judged now,
        and then that one never gets a record."""
        if ask["key"] is None or (ask["organizationId"], ask["key"]) in self.keys:
            return
        for a in self.asks.values():
            if a is ask:
                return
            if (a["organizationId"], a["key"]) != (ask["organizationId"], ask["key"]) or a["bound"] or a["same"]:
                continue  # a replay is never held (P12), so it holds up nobody, though its key is forgotten since
            if a["void"]:  # never made, or a cancel that changed nothing and was refused before the restart
                a["passed"] = True
            elif (a["ref"] in self.open and self.read.get(a["ref"]) is not True) or a["ref"] in self.denied:
                a["passed"] = True
            elif a["ref"] in self.open or not a["answered"]:
                self.bad("P08")
                if any(a[k] != ask[k] for k in ("route", "target", "bodyDigest")):
                    self.bad("P09")

    def changes_nothing(self, ask):
        """P43: a further cancel, a cancel of an ended call, and one at the deadline or after it."""
        call = self.calls.get((ask["organizationId"], ask["target"])) if ask["route"] == "cancel" else None
        return bool(call) and (call["ended"] is not None or ask["t"] >= call["deadline"] or any(
            a["bound"] for a in self.asks.values() if a is not ask and (a["route"], a["organizationId"], a["target"]) ==
            ("cancel", ask["organizationId"], ask["target"])))

    def claimed(self, ask, same=False):
        """P09: this request is told that its key is taken, or (same) gets the answer of a replay. A cancel that changes
        nothing is admitted without a stored change, so the sequence shows it by its answer alone; if that is still to
        come or never comes, by this. An open one may have been refused as well, and a replay was then a first request:
        that is a further reading. One that this reading has taken as refused is not admitted here."""
        for a in self.asks.values():
            if a is ask:
                return
            if self.read.get(a["ref"]) is False:
                continue
            if (a["organizationId"], a["key"]) == (ask["organizationId"], ask["key"]) and not (
                    a["bound"] or a["passed"] or a["ref"] in self.denied) and (
                    a["idle"] if a["void"] else self.changes_nothing(a)) and not (
                    same and (any(a[k] != ask[k] for k in ("route", "target", "bodyDigest"))
                              or (a["ref"] in self.open and self.pick(2)))):
                self.bind(a)
                self.relate(ask)
                return

    def waits(self, a, org, route):
        """Is this a request of this route that has no record yet and may still get one?"""
        return a["organizationId"] == org and a["route"] == route and not (
            a["bound"] or a["same"] or a["clash"] or a["void"] or (a["answered"] and a["ref"] not in self.open))

    def whose(self, org, route, test, newest=None):
        """The request that a stored change of an endpoint belongs to: one that waits for it, each in its own reading;
        one that is refused later comes last. If none waits, the newest of this kind, and the rule that it breaks."""
        fits = [a for a in self.asks.values()
                if self.waits(a, org, route) and test(a) and (org, a["key"]) not in self.keys]
        fits = [a for a in fits if a["ref"] not in self.denied] or fits
        if fits:
            return fits[self.pick(len(fits))]
        ask = next((a for a in reversed(list(self.asks.values()))
                    if a["organizationId"] == org and a["route"] == route and (newest or test)(a)), None)
        if ask:
            self.need(not ask["answered"] or ask["void"] or ask["ref"] in self.open, "P13")
            if not ask["bound"]:
                self.relate(ask)  # a request with the same key may have been stored since
            self.need(not (ask["void"] or ask["bound"] or ask["same"]), "P08")
            self.need(not ask["clash"], "P09")
        return ask

    def allowed(self, ask):
        """P05: the policy service did not say ALLOW. Without a step of it the sequence does not tell."""
        self.need(ask["policy"] in ("ALLOW", None), "P05")

    def conflict(self, ask):
        """Does the endpoint's state forbid this register, validate or activate?"""
        if ask["route"] not in ("register", "validate", "activate"):
            return False
        end = self.ends.get((ask["organizationId"], ask["target"] or ask["body"]["endpointId"]))
        if end is None:
            return False
        if ask["route"] == "register":
            return any(v["state"] in ("DISABLED", "REVOKED") for v in end["versions"].values())
        one = end["versions"].get(ask["body"]["version"])
        if one is None:
            return False
        if ask["route"] == "validate":
            return one["state"] not in ("DECLARED", "INCOMPATIBLE", "VERIFIED")
        name = (ask["organizationId"], ask["target"])  # P36: the second ground, a capability of another endpoint
        taken = any(self.owner.get((name[0], c["capabilityId"]), name) != name for c in one["capabilities"])
        return one["state"] != "VERIFIED" or taken

    def perhaps_taken(self, ask):
        """Another endpoint of the start may have had one of these capabilities active before: nobody can tell."""
        name = (ask["organizationId"], ask["target"])
        one = self.ends.get(name, {"versions": {}})["versions"].get(ask["body"]["version"])
        mine = {c["capabilityId"] for c in one["capabilities"]} if one else set()
        return any(n != name and n[0] == name[0] and v["started"] and any(
            c["capabilityId"] in mine for c in v["capabilities"])
                   for n, end in self.ends.items() for v in end["versions"].values())

    def other_digest(self, ask):
        """Does this activate name another manifest digest than its version has?"""
        end = self.ends.get((ask["organizationId"], ask["target"])) if ask["route"] == "activate" else None
        one = end and end["versions"].get(ask["body"]["version"])
        return bool(one) and one["manifestDigest"] != ask["body"]["manifestDigest"]

    @staticmethod
    def view(end, number):
        one = end["versions"].get(number) if end else None
        return one and (one["state"], one["reason"], one["lost"], end["active"])

    def relate(self, ask):
        """Is this request a replay of a stored one (same), or does it clash with one?"""
        org = ask["organizationId"]
        old = self.keys.get((org, ask["key"])) if ask["key"] else None
        if old:
            equal = all(old[k] == ask[k] for k in ("route", "target", "bodyDigest"))
            ask["same" if equal else "clash"] = old["ref"] if equal else "P09"
            if equal:
                ask["version"] = old["version"]
        elif ask["route"] == "invoke" and (org, ask["body"]["invocationId"]) in self.calls:
            ask["clash"] = "P10"

    def causes(self, name, now, any_version, capability, body, arrival=False):
        out = []
        if now is None or now["state"] != "ACTIVE" or self.ends[name].get("word") is not None:
            out.append(("P37", "ENDPOINT_NOT_ACTIVE"))
        held = now or any_version
        if held["manifestDigest"] != body["manifestDigest"] or all(
                c["capabilityId"] != capability for c in held["capabilities"]):
            out.append(("P20", "CAPABILITY_CHANGED"))
        side = [c["sideEffect"] for c in held["capabilities"] if c["capabilityId"] == capability]
        if side and side[0] != "NONE":
            out.append(("P34", "SIDE_EFFECT_NOT_ADMITTED"))
        code = deadline_code(self.now, body["deadline"], held["timeoutSeconds"])
        if code == "DEADLINE_EXCEEDED" or (code and arrival):  # too far ahead is measured at the arrival only
            out.append(("P55", code))
        busy = sum(c["endpoint"] == name and c["record"]["state"] in CALLING for c in self.calls.values())
        if busy >= held["maxConcurrency"]:
            out.append(("P58", "CAPACITY_EXCEEDED"))
        return out

    def on_policy(self, s):
        ask = self.asks.get(s["ref"])
        if ask is None:
            return "FORM"
        if ask["route"] in ("invoke", "register", "validate", "activate"):
            self.need(not (ask["admitted"] or ask["bound"]), "P05")  # its change is stored, and the word comes now
            if ask["route"] != "invoke" and (ask["answered"] or ask["passed"]):  # refused for a word that comes now
                self.need(self.denied.get(ask["ref"]) != "POLICY_DENIED", "P05")
        if ask["policy"] != "DENY":  # a DENY for this request stays, whatever word comes after it
            ask["policy"] = s["result"]
        return None

    def on_limits(self, s):
        ask = self.asks.get(s["ref"])
        if ask is None or ask["route"] != "invoke":
            return "FORM"
        old = self.keys.get((ask["organizationId"], ask["key"]))  # the record under this key, if it is stored
        if old and self.protocol(ask) and all(old[k] == ask[k] for k in ("route", "target", "bodyDigest")):
            self.bad("P83")
        ask["limits"] = s["limits"]  # the last word counts, but limits that refuse a hand-over stay
        ask["low"] = ask["low"] or (isinstance(s["limits"], dict) and s["limits"]["delegationDepth"] < 1)
        return None

    def protocol(self, ask):
        """The protocol of the version that takes the call; if none does, of the one that has the capability."""
        _, now, any_version = self.active(ask["organizationId"], ask["target"])
        return (now or any_version or {}).get("protocol")

    def limited(self, ask):
        """P83: the code that the caller's limits ask for; None if they allow the call or the protocol is not named."""
        protocol = self.protocol(ask)
        if protocol is None:
            return None
        if protocol == "a2a" and ask["low"]:  # for mcp the depth means nothing
            return "POLICY_DENIED"
        return None if isinstance(ask["limits"], dict) else "DEPENDENCY_UNAVAILABLE"  # a status or no answer

    def on_hangup(self, s):
        if s["ref"] not in self.asks:
            return "FORM"
        self.asks[s["ref"]]["gone"] = True
        return None

    # -------------------------------------------------------------------------------------------- answers
    def on_answer(self, s):
        ask = self.asks.get(s["ref"])
        if ask is None or ask["answered"] or ask["gone"]:
            return "FORM"
        ask["answered"] = True
        path, method = ROUTES[ask["route"]]
        if not (ask["admitted"] or ask["bound"] or ask["same"] or ask["clash"] or ask["passed"]):
            self.relate(ask)  # another request may have been stored since this one came
        told = self.openapi["paths"][path][method]["responses"]
        self.need(str(s["status"]) in told and (s["status"] < 300) == (s["code"] is None), "P48")
        self.need(not ask["void"], "P08")
        if s["code"] is not None:
            self.refusal(ask, s)
            return None
        of_call = ask["route"] in ("invoke", "cancel", "read-invocation")
        self.need(ask["route"] == "invoke" or not s["hasOutput"], "P11")
        self.need(s["endpoint" if of_call else "invocation"] is None, "P78")  # a record that is not this route's
        self.need(ask["route"] != "list" or s["endpoint"] is None, "P78")
        if ask["absent"] and self.missing(ask):
            self.bad("P02")
            return None
        if ask["clash"]:
            self.bad(ask["clash"])
            return None
        if ask["key"] and ask["route"] in ("validate", "activate"):
            self.need(ask["bound"] or ask["same"], "P36")
        if ask["key"] and not ask["same"]:
            self.claimed(ask, True)
        if ask["key"] and not ask["same"]:
            self.bind(ask)
        if ask["route"] == "invoke":
            self.answer_invoke(ask, s)
        elif ask["route"] in ("cancel", "read-invocation"):
            self.answer_call(ask, s)
        elif ask["route"] == "list":
            self.need(ask["free"], "P37")
        else:
            self.answer_endpoint(ask, s)
        return None

    def refusal(self, ask, s):
        lost = ["TASK"] if s["code"] == "LOSSY_TRANSLATION" else None
        kinds = {"400": "invalid_request_error", "401": "authentication_error", "403": "permission_error",
                 "404": "not_found_error", "409": "invalid_request_error", "422": "invalid_request_error",
                 "429": "rate_limit_error"}
        document = {"error": {"code": s["code"], "type": kinds.get(str(s["status"]), "server_error"),
                              "message": "The request could not be completed.", "param": None, "lostSemantics": lost}}
        name = "http%d" % s["status"]
        known = name in self.schemas.by_id[BASE + "protocol/error.schema.json"]["$defs"]
        self.need(known, "P46")
        for rule in self.schemas.check("protocol/error.schema.json#/$defs/" + name, document) if known else ():
            self.bad(rule)
        self.need(s["invocation"] is None and s["endpoint"] is None and not s["hasOutput"], "P76")
        if s["code"] == "INTERNAL_ERROR":
            return
        self.need(not (ask["admitted"] or ask["bound"]), "P47")  # what it asked for is stored
        if s["code"] in ("UNAUTHENTICATED", "MALFORMED_JSON", "INVALID_REQUEST"):
            self.need(s["code"] == "UNAUTHENTICATED" or not ask["same"], "P08")  # its bytes were good before
            return
        missing = self.missing(ask)
        if ask["absent"] and missing:
            self.need(s["code"] == "NOT_FOUND", "P02")
            return
        if s["code"] == "FORBIDDEN":
            return
        if s["code"] == "IDEMPOTENCY_CONFLICT" and not (ask["same"] or ask["clash"]):
            self.claimed(ask)
        self.in_turn(ask)
        if s["code"] == "NOT_FOUND":
            old = ask["stored_before"] if ask["route"] in ("cancel", "read-invocation") else None
            call = self.calls.get((ask["organizationId"], ask["target"]))
            fresh = call and (call["ended"] is None or ask["t"] - call["ended"] < KEEP_MS)
            if old is not None:
                self.need(not fresh, "P14")
            else:
                self.need(ask["absent"] is not False or missing is not False, "P02")
        elif ask["clash"]:
            self.need(s["code"] == "IDEMPOTENCY_CONFLICT", ask["clash"])
        elif ask["same"]:
            self.bad("P08")
        elif s["code"] == "IDEMPOTENCY_CONFLICT":
            self.need(not ask["passed"], "P08")  # so it had waited, and the next one with its key went first
            self.bad("P09")
        else:
            self.caused(ask, s["code"])

    def caused(self, ask, code):
        """A refusal must have its cause: at the arrival, at the answer or between them."""
        route, must = ask["route"], ask["causes"] + self.marks(ask)
        if code in ("POLICY_DENIED", "DEPENDENCY_UNAVAILABLE"):
            if route == "invoke":
                unasked = ask["policy"] is None and ask["limits"] != "NOT_READ"  # only the limits can be the reason
                if self.protocol(ask) and (ask["policy"] == "ALLOW" or unasked):
                    self.need(code == self.limited(ask), "P83")
            elif route in ("register", "validate", "activate"):
                self.need(code != "POLICY_DENIED" or ask["policy"] != "ALLOW", "P05")
            return
        if route in ("cancel", "read-invocation"):
            self.bad("P43" if route == "cancel" else "P48")
            return
        may = {c for _, c in must} | ask["between"]
        if route == "activate" and self.perhaps_taken(ask):
            may.add("STATE_CONFLICT")
        if route == "register" and "protocol" not in ask["body"]:
            may.add("UNSUPPORTED_PROTOCOL")
        if code not in may:
            own = "P21" if code == "CAPABILITY_CHANGED" and route != "invoke" else WHY.get(code, "P45")
            self.bad(own if not must or (route == "invoke" and code == "STATE_CONFLICT") else must[0][0])

    def known(self, ask, name):
        """The call that this request is answered with. A forgotten one only if the request came before that (P14)."""
        name = (ask["organizationId"], name)
        past = self.past.get(name)
        return self.calls.get(name) or (past if past and ask["t"] - past["ended"] < KEEP_MS else None)

    def shown(self, record, seen):
        return record is not None and seen is not None and all(record[k] == seen[k] for k in seen)

    def answer_invoke(self, ask, s):
        call, seen = self.known(ask, ask["body"]["invocationId"]), s["invocation"]
        if call is None or seen is None:
            self.bad("P78")
            return
        self.need(not s["hasOutput"] or call["record"]["state"] == "SUCCEEDED", "P71")
        whole = {"invocation": self.whole(call, seen), "outputJson": "{}" if s["hasOutput"] else None}
        for rule in self.schemas.check("protocol/invoke-response.schema.json", whole):
            self.bad(rule)
        if ask["admitted"]:
            self.need(self.shown(call["record"], seen), "P78")
            self.need(s["status"] == 200 and seen["state"] not in CALLING, "P77")
            self.need(s["hasOutput"] == (seen["state"] == "SUCCEEDED"), "P11")
            return
        # a replay: the record as it stood when the replay came
        self.need(not s["hasOutput"], "P11")
        stood = ask["stored_before"] or call["first"]
        self.need(self.shown(stood, seen) and s["status"] == (202 if stood["state"] in CALLING else 200), "P12")

    def answer_call(self, ask, s):
        call, seen = self.known(ask, ask["target"]), s["invocation"]
        if call is None:
            self.bad("P78")
            return
        fits = self.shown(call["record"], seen) or (ask["same"] and self.shown(ask["stored_before"], seen))
        if not self.need(fits, "P78"):
            return
        if ask["route"] == "cancel":
            self.need(s["status"] == (200 if seen["state"] in ENDED else 202), "P43")
            self.need(seen["state"] not in ("ACCEPTED", "NEGOTIATING"), "P43")  # what is stored there is the end
            if seen["state"] not in ENDED and ask["t"] < call["deadline"]:  # it is answered only after it is stored
                self.need(seen["remoteCancel"] != "NOT_REQUESTED", "P40")

    def answer_endpoint(self, ask, s):
        name = ask["target"] or ask["body"]["endpointId"]
        end, seen = self.ends.get((ask["organizationId"], name)), s["endpoint"]
        if end is None or seen is None:
            self.bad("P78")
            return
        number = max(end["versions"]) if ask["route"] == "read-endpoint" else (
            ask["version"] if ask["route"] == "register" else ask["body"]["version"])
        told = (seen["state"], seen["reasonCode"], seen["lostSemantics"], seen["activeVersion"])
        views = [v for v in (self.view(end, number), ask["stood"]) if v]
        self.need(seen["endpointId"] == name and seen["version"] == number and any(
            all(a == "?" or a == b for a, b in zip(v, told)) for v in views), "P78")

    # -------------------------------------------------------------------------------------------- records
    def whole(self, call, seen):
        """A full record around what a sequence shows, so that the schema's own rules are asked."""
        ended = STAMP if seen["state"] in ENDED else None
        return {"schemaVersion": "harness.planeon.ai/protocol-invocation/v1alpha1", "organizationId": call["org"],
                "capabilityId": call["capability"], "endpointId": call["endpoint"][1], "endpointVersion": 1,
                "capabilityManifestDigest": SHA, "inputDigest": SHA, "policyDecisionDigest": SHA, "deadlineUnixMs": 1,
                "createdAt": STAMP, "updatedAt": STAMP, "endedAt": ended, **seen}

    def on_stored(self, s):
        if (s["invocation"] is None) == (s["endpoint"] is None):
            return "FORM"
        return self.stored_call(s) if s["invocation"] else self.stored_endpoint(s)

    def admit(self, s, new):
        org = s["organizationId"]
        fits = [a for a in self.asks.values() if a["route"] == "invoke" and a["organizationId"] == org
                and a["body"]["invocationId"] == new["invocationId"] and not a["same"] and not a["clash"]]
        if not fits:
            return None
        for test in (lambda a: a["correlationId"] == new["correlationId"], lambda a: not a["void"],
                     lambda a: a["ref"] not in self.denied):  # P04: the record names the correlation of its request
            fits = [a for a in fits if test(a)] or fits
        open_ = [a for a in fits if not a["answered"] or a["ref"] in self.open]
        ready = [a for word in ("ALLOW", None) for a in open_ if a["policy"] == word]  # not refused by the policy
        fits = [a for a in ready if not self.limited(a)] or ready or open_ or fits[-1:]
        ask = fits[self.pick(len(fits))]
        self.need(not ask["answered"] or ask["ref"] in self.open, "P13")
        self.need(not ask["void"], "P08")
        self.allowed(ask)
        self.need(not self.limited(ask), "P83")
        self.relate(ask)  # a request with the same key may have been stored since
        if ask["same"] or ask["clash"]:
            self.bad(ask["clash"] or "P08")
        name, now, any_version = self.active(org, ask["target"])
        self.need(name is not None, "P02")
        found = self.causes(name, now, any_version, ask["target"], ask["body"]) if name else []
        for rule, _ in found + [c for c in ask["causes"] if c[0] == "P55"]:
            self.bad(rule)
        ask["admitted"], name = True, name or (org, "unknown.endpoint")
        self.bind(ask)
        call = {"org": org, "capability": ask["target"], "endpoint": name, "record": None, "ask": ask, "ended": None,
                "first": dict(new), "id": new["invocationId"], "deadline": ask["body"]["deadline"], "sent": 0,
                "lost": 0, "final": None, "rest": None, "cut": False, "cancel_sent": False, "cancel_reply": None,
                "version": self.ends[name]["active"] if name in self.ends else None, "out": None, "revoked": None,
                "again": False, "closed": None, "shut": False, "lost_at": 0, "taken": None, "torn": 0}
        self.calls[(org, new["invocationId"])] = call
        return call

    def asks_cancel(self, a, call):
        """Is this request a cancel of the call that came before its deadline and is not refused, now or later?"""
        if (a["route"], a["organizationId"], a["target"]) != ("cancel", call["org"], call["id"]) or (
                a["t"] >= call["deadline"] or a["ref"] in self.denied):
            return False
        key = None if a["bound"] else self.keys.get((a["organizationId"], a["key"]))
        if key and any(key[k] != a[k] for k in ("route", "target", "bodyDigest")):
            return False
        return a["bound"] or (not a["void"] and self.counts(a))

    def cancel_asked(self, call, stored=False):
        """Did a caller ask for a cancel before the deadline, and is that request stored (P40)?"""
        return any(self.asks_cancel(a, call) and (a["bound"] or not stored) for a in self.asks.values())

    def stored_call(self, s):
        new = s["invocation"]
        call = self.calls.get((s["organizationId"], new["invocationId"])) or self.admit(s, new)
        if call is None:
            return "FORM"
        old = call["record"]
        before = old["state"] if old else None
        if before in ENDED:
            self.need(new == old, "P31")
            self.need(s["event"] is None, "P62")  # nothing changed, so no event
            return None
        for rule in self.schemas.check("protocol/invocation.schema.json", self.whole(call, new)):
            self.bad(rule)
        if before in REST:
            if not self.need(new["state"] in (before, "CANCELLED", "TIMED_OUT"), "P35") and call["again"]:
                self.bad("P39")
        else:
            self.need(new["state"] in I_NEXT[before] or new["state"] == before, "P32")
        self.need(new["correlationId"] == call["ask"]["correlationId"], "P04")
        self.truth(call, new)
        if (new["remoteCancel"] != "NOT_REQUESTED" or new["state"] == "CANCELLED") and not self.cancel_asked(call):
            self.need(not any(a["route"] == "cancel" and (a["organizationId"], a["target"]) == (call["org"], call["id"])
                              and a["ref"] in self.denied for a in self.asks.values()), "P47")  # stored, then refused
        call["record"] = dict(new)
        while new["remoteCancel"] != "NOT_REQUESTED" or new["state"] == "CANCELLED":
            ask = next((a for a in self.asks.values() if self.waits(a, call["org"], "cancel")
                        and a["target"] == call["id"] and self.counts(a)), None)
            if ask is None:
                break
            self.relate(ask)
            if not ask["same"] and not ask["clash"]:
                self.bind(ask)
        if new["state"] in ENDED:
            call["ended"] = self.now
        self.event(s, "ProtocolInvocation", new["invocationId"], before, new["state"], new["reasonCode"],
                   new["correlationId"])
        return None

    def truth(self, call, new):
        state, why, final = new["state"], new["reasonCode"], call["final"]
        old = call["record"] or {"remoteExecution": "NOT_SENT", "attempts": 0}
        answered = final is not None or call["rest"] is not None
        # P29: the border is the stored RUNNING, not the first byte
        ran = old["remoteExecution"] != "NOT_SENT" or state == "RUNNING" or call["sent"] > 0
        real, (own, fits) = "ANSWERED" if answered else "POSSIBLE" if ran else "NOT_SENT", OWN[state]
        if new["remoteExecution"] != real:
            self.bad("P29")
            self.bad(own)
            if call["revoked"] is not None:  # nothing is taken after the word, and what was taken before it counts
                self.bad("P82")
        self.need(real in fits.split(), own)
        confirmed = bool(final) and final["what"] == "CANCEL_CONFIRMED" and final["asked"]
        if (state == "CANCELLED" and ran) or new["remoteCancel"] == "ACKNOWLEDGED":
            if not self.need(confirmed, "P41") and state == "CANCELLED" and old.get("state") in REST:
                self.bad("P35")
        self.need(ran or new["remoteCancel"] == "NOT_REQUESTED", "P40")
        had = old["attempts"]
        again = state == "RUNNING" and had > 0 and new["attempts"] == had + 1
        self.need(new["attempts"] == (1 if state == "RUNNING" and had == 0 else had) or again, "P72")
        if state == "RUNNING" and had == 0:
            self.need(not self.cancel_asked(call, True), "P40")
        if again:
            self.need(self.may_repeat(call) and call["sent"] == had and not self.cancel_asked(call, True), "P75")
        if state == "RUNNING" and new["attempts"] > had:
            self.need(call["out"] is None and call["revoked"] is None, "P82")
        if final and state not in CALLING and not (state in REST and call["record"]["state"] in REST):
            wanted, reasons, rule = self.verdict(call, final)
            if not (state == wanted and why in reasons):
                self.bad(rule)
                if state != wanted:
                    self.bad(own)
                if call["cancel_sent"]:
                    self.bad("P42")
            elif state == "SUCCEEDED" and new["outputDigest"] != final["outputDigest"]:
                self.bad("P29")
                self.bad(own)
        if ran and not final and state in ("SUCCEEDED", "FAILED"):  # a request for input is not final (P42)
            self.bad("P29")
            self.bad(own)
        asked_for = dict(zip(("INPUT_REQUEST", "AUTH_REQUEST"), REST)).get(call["rest"])
        if state in REST and asked_for not in (None, state):
            self.bad("P29")
            self.bad(own)
        # P73: remoteCancel tells what happened to the cancel
        asked = self.cancel_asked(call)
        reply = {"CANCEL_CONFIRMED": "ACKNOWLEDGED", "CANCEL_REFUSED": "REFUSED",
                 "CANCEL_NOT_SUPPORTED": "NOT_SUPPORTED"}.get(call["cancel_reply"])
        if reply:
            allowed = (reply,)
        elif call["cancel_sent"]:
            allowed = ("NO_ANSWER",) if state in ENDED else ("REQUESTED",)
        else:
            allowed = ("NOT_REQUESTED",) + (("NO_ANSWER" if state in ENDED else "REQUESTED",) if asked else ())
        told = (call["record"] or {}).get("remoteCancel", "NOT_REQUESTED")
        if why == "CANCEL_NOT_CONFIRMED" and not reply:  # P38: also when the request was not stored by the deadline
            allowed = ("NOT_SUPPORTED",) if told == "NOT_SUPPORTED" else ("NO_ANSWER",)
        if told != "NOT_REQUESTED":
            allowed = tuple(a for a in allowed if a != "NOT_REQUESTED")
        if old.get("state") in REST and state in ENDED and asked and not reply:
            allowed = tuple(a for a in allowed if a != "NOT_REQUESTED")
            self.need(new["remoteCancel"] != "NOT_REQUESTED", "P38")
        if old.get("state") == "RUNNING" and call["rest"] and state == "TIMED_OUT" and asked and not reply:
            allowed = tuple(a for a in allowed if a != "NOT_REQUESTED")  # neither the rest nor the cancel was stored
            self.need(new["remoteCancel"] != "NOT_REQUESTED", "P38")
        if ran and asked and not reply and state in ENDED and self.now >= call["deadline"]:
            allowed = tuple(a for a in allowed if a != "NOT_REQUESTED")  # P38: the request counts, stored or not
            self.need(new["remoteCancel"] != "NOT_REQUESTED", "P38")
        self.need(new["remoteCancel"] in allowed, "P73")
        self.reason(call, new, asked, ran)

    def verdict(self, call, final):
        what = final["what"]
        if what == "CANCEL_CONFIRMED":
            if final["asked"]:
                return "CANCELLED", ("CANCELLED_BY_CALLER",), "P42"
            return "FAILED", ("REMOTE_CANCELLED",), "P29"
        if what == "ERROR":
            return "FAILED", ("REMOTE_ERROR",), "P29"
        if what == "PROTOCOL_ERROR":
            return "FAILED", ("REMOTE_PROTOCOL_ERROR",), "P29"
        if final["unknownPart"]:
            return "FAILED", ("LOSSY_TRANSLATION",), "P50"
        if (final["outputBytes"] or 0) > MAX_OUTPUT:
            return "FAILED", ("OUTPUT_TOO_LARGE",), "P54"
        if what == "RESULT_INVALID":
            return "FAILED", ("OUTPUT_INVALID",), "P29"
        return "SUCCEEDED", (None,), "P29"

    def reason(self, call, new, asked, ran):
        """P74: the reason is what happened. P38: after the deadline only the end is stored."""
        state, why, late = new["state"], new["reasonCode"], self.now >= call["deadline"]
        if state not in ENDED:
            self.need(not late, "P38")
        if call["revoked"] is not None and call["rest"] and not call["final"] and state in ENDED:
            self.need(late, "P82")  # it rests until its deadline
        if state == "CANCELLED" and not asked:
            self.bad("P44" if call["ask"]["gone"] else "P74")
        if call["cut"]:
            wanted = "OUTCOME_UNKNOWN" if new["attempts"] else "FAILED"
            if not self.need(why == "GATEWAY_RESTARTED" and state == wanted, "P39") and call["revoked"] is not None:
                self.bad("P82")
            return
        if why == "GATEWAY_RESTARTED":
            self.bad("P74")
        withdrawn = call["out"] is not None or call["revoked"] is not None
        if why == "ENDPOINT_WITHDRAWN":
            self.need(withdrawn, "P74")
        if withdrawn and not ran and state in ENDED:
            self.need(state == "FAILED" or (state == "CANCELLED" and asked), "P82")
            self.need(not asked or why != "ENDPOINT_WITHDRAWN", "P82")  # a cancel was asked for: CANCELLED
        if state == "OUTCOME_UNKNOWN":
            lost, closed = self.gone(call), call["closed"] is not None
            ended = "CANCEL_NOT_CONFIRMED" if asked else "DEADLINE_EXCEEDED"
            wanted = ("ENDPOINT_WITHDRAWN" if withdrawn else "CONNECTION_LOST" if lost else
                      "CANCEL_NOT_CONFIRMED" if closed else ended if late else None)
            self.need(why == wanted, "P74")
            if withdrawn and call["revoked"] is None:  # the attempt that is out may finish
                self.need(lost or late or closed or call["sent"] < new["attempts"], "P82")
        if state == "TIMED_OUT":
            self.need(late, "P74")
            if asked and not ran:
                self.bad("P38")
                self.bad("P24")

    @staticmethod
    def gone(call):
        """The newest attempt is lost."""
        return call["lost"] > 0 and call["lost"] == call["record"]["attempts"]

    def may_repeat(self, call):
        """P75: a next attempt only after the last one was sent and lost, never after an answer or a CANCEL."""
        return (call["sent"] > 0 and call["lost"] == call["sent"] and not call["final"] and not call["rest"]
                and not call["cancel_sent"])

    # -------------------------------------------------------------------------------------------- the wire
    def on_sent(self, s):
        call = self.calls.get((s["organizationId"], s["invocationId"]))
        if call is None:
            self.bad("P30")
            return None
        record = call["record"]
        if s["what"] == "CANCEL" and not 1 <= s["attempt"] <= max(record["attempts"], 1):
            return "FORM"  # it names an attempt that never was
        if s["what"] in ("CANCEL", "CANCEL_BY_CLOSING"):
            if self.need(self.cancel_asked(call), "P74"):
                self.need(self.cancel_asked(call, True), "P40")
            self.need(self.now < call["deadline"], "P38")
            self.need(not call["cut"], "P39")
            self.need(not call["cancel_sent"], "P40")
            self.need(record["state"] not in ENDED, "P43")
            self.need(call["revoked"] is None, "P82")
            self.need(not (call["final"] and call["final"]["what"] == "CANCEL_CONFIRMED"), "P42")
            call["cancel_sent"] = True
            if s["what"] == "CANCEL_BY_CLOSING":
                # P74: a stream is open from the sending of the newest attempt to its loss or a final answer
                open_ = s["attempt"] == call["sent"] == record["attempts"] > call["torn"]
                self.need(open_ and not call["final"], "P74")
                call["shut"] = True  # P74: no answer can come any more
                if record["state"] == "RUNNING" and not (call["final"] or call["rest"]):
                    call["closed"] = self.now
            return None
        self.need(self.now < call["deadline"], "P38")
        self.need(not call["again"], "P39")
        self.need(call["out"] is None and call["revoked"] is None, "P82")
        self.need(not call["cancel_sent"], "P75")
        self.need(s["attempt"] <= 4, "P33")
        ready = record["state"] == "RUNNING" and record["remoteExecution"] == "POSSIBLE"
        self.need(ready and record["attempts"] >= s["attempt"], "P30")
        again = call["lost"] == 0 if call["sent"] == 0 else self.may_repeat(call)
        if not (again and s["attempt"] == call["sent"] + 1):
            self.bad("P75")
            if any(a["same"] == call["ask"]["ref"] for a in self.asks.values()):
                self.bad("P08")
        call["sent"] = max(call["sent"], s["attempt"])
        return None

    def on_far(self, s):
        call = self.calls.get((s["organizationId"], s["invocationId"]))
        if call is None or not 1 <= s["attempt"] <= call["sent"]:
            return "FORM"
        if s["what"] in ("RESULT", "RESULT_INVALID") and s["outputBytes"] is None:
            return "FORM"  # P54 needs the size
        what, state, asked = s["what"], call["record"]["state"], self.cancel_asked(call)
        first = call["cut"] or call["final"] or call["revoked"] is not None or call["shut"]
        if self.now >= call["deadline"] or first or state in ENDED:
            return None  # not taken: too late, or something came first
        if self.overdue(call):
            return None  # its end or its rest had to be stored by then; the gateway's next act shows whether it ran
        if asked and (what == "CANCEL_CONFIRMED" or (what.startswith("CANCEL_") and call["cancel_sent"])):
            if call["cancel_reply"] in (None, "CANCEL_RECEIVED") or what == "CANCEL_CONFIRMED":
                call["cancel_reply"] = what
        if what == "CANCEL_CONFIRMED" and (asked or state not in REST):
            call.update(final=dict(s, asked=asked), taken=self.now)
        if state in REST:
            return None  # P35: whatever else arrives at rest is dropped
        if call["rest"] and what in ("INPUT_REQUEST", "AUTH_REQUEST"):
            return None  # P42: the first request for input counts
        if what in ("RESULT", "RESULT_INVALID", "ERROR", "PROTOCOL_ERROR") or (
                what in ("INPUT_REQUEST", "AUTH_REQUEST") and s["unknownPart"]):  # P50: it ends the call
            call.update(final=dict(s, asked=asked), taken=self.now)
        elif what in ("INPUT_REQUEST", "AUTH_REQUEST"):
            call.update(rest=what, taken=self.now)
        return None

    def on_lost(self, s):
        call = self.calls.get((s["organizationId"], s["invocationId"]))
        if call is None or s["attempt"] != call["record"]["attempts"]:
            return "FORM"
        call["torn"] = s["attempt"]  # its stream is gone, whatever was taken before
        if self.now < call["deadline"] and call["lost"] != s["attempt"] and not (  # it is lost once
                call["cut"] or call["final"] or call["rest"] or call["closed"] is not None):
            call["lost"], call["lost_at"] = s["attempt"], self.now
        return None

    def on_restart(self, s):
        self.up = self.now
        for call in self.calls.values():  # an answer that was not stored is lost
            state = call["record"]["state"]
            if state not in ENDED:
                call.update(cut=state in CALLING, again=True, final=None, rest=call["rest"] if state in REST else None,
                            torn=call["record"]["attempts"])  # and no stream is left
                if call["record"]["remoteCancel"] in ("NOT_REQUESTED", "REQUESTED"):
                    call["cancel_reply"] = None
        for ask in self.asks.values():  # P08: without a stored record it was never made, also one with its 500
            told = ask["answered"] and ask["ref"] not in self.open
            ask["idle"] = ask["idle"] or (not ask["void"] and self.changes_nothing(ask))
            ask["void"] = ask["void"] or not (told or ask["bound"] or ask["same"])
        for end in self.ends.values():
            for one in end["versions"].values():
                one["cut"] = one["state"] == "VALIDATING"
        return None

    # -------------------------------------------------------------------------------------------- endpoints
    def on_registry(self, s):
        end = self.ends.get((s["organizationId"], s["endpointId"]))
        if end is None:
            return "FORM"
        before, waits = end.get("registry"), end.get("word") is not None
        if s["what"] == "DISABLED" and waits and "REVOKED" in (before, end.get("first")):
            return None  # P80: a DISABLED does not take back a REVOKED
        end["registry"] = s["what"]
        if s["what"] == "RELEASED":  # P80: a word that is not stored yet is stored first
            if waits and before != "RELEASED":
                end["first"] = before
        elif any(v["state"] not in (s["what"], "REVOKED") for v in end["versions"].values()):
            end["first"] = None
            end["word"] = self.now if end.get("word") is None else end["word"]
            mark = "revoked" if s["what"] == "REVOKED" else "out"
            for call in self.withdrawn_from((s["organizationId"], s["endpointId"])):
                call[mark] = self.now if call[mark] is None else call[mark]
        return None

    def withdrawn_from(self, name):
        """The calls of an endpoint that have neither ended nor reached their deadline."""
        return [c for c in self.calls.values() if c["endpoint"] == name and c["record"]["state"] not in ENDED
                and self.now < c["deadline"]]

    def on_health(self, s):
        end = self.ends.get((s["organizationId"], s["endpointId"]))
        if end is None:
            return "FORM"
        end["health"] = s["what"]
        return None

    def on_validated(self, s):
        end = self.ends.get((s["organizationId"], s["endpointId"]))
        if end is None or s["version"] not in end["versions"]:
            return "FORM"
        end["versions"][s["version"]]["checked"] = s
        return None

    def stored_endpoint(self, s):
        new, org = s["endpoint"], s["organizationId"]
        name, version = (org, new["endpointId"]), new["version"]
        end = self.ends.get(name)
        ask = None
        if end is None or version not in end["versions"]:
            ask = self.whose(org, "register", lambda a: a["body"]["endpointId"] == new["endpointId"])
            if ask is None:
                return "FORM"
            self.allowed(ask)
            end = self.ends.setdefault(name, {"versions": {}, "active": None})
            self.need(version == max(end["versions"], default=0) + 1, "P19")
            self.manifest(ask["body"]["capabilities"])  # not at the request: it may be refused as INVALID_REQUEST
            self.need(all(v["state"] not in ("DISABLED", "REVOKED") for v in end["versions"].values()), "P36")
            ask["admitted"], ask["version"] = True, version
            self.bind(ask)
            end["versions"][version] = {**{k: ask["body"][k] for k in (
                "manifestDigest", "timeoutSeconds", "maxConcurrency", "capabilities")},
                "protocol": ask["body"].get("protocol"), "state": None, "checked": None, "reason": None, "lost": None,
                "started": False}
        one = end["versions"][version]
        before, state, was_active = one["state"], new["state"], end["active"]
        full = {"schemaVersion": "harness.planeon.ai/protocol-endpoint/v1alpha1", "organizationId": org,
                "endpointId": new["endpointId"], "protocol": "mcp", "revision": "2026-07-28",
                "endpoint": "https://example.internal/x", "serverIdentity": "x", "capabilityManifestDigest": SHA,
                "allowedCapabilities": ["a.b"], "timeoutSeconds": 1, "maxConcurrency": 1, "networkIntentId": "a.b",
                "dataClassifications": ["x"], "credentialBound": False, "endpointVersion": version,
                "activeVersion": new["activeVersion"], "state": state, "reasonCode": new["reasonCode"],
                "lostSemantics": new["lostSemantics"], "correlationId": UUID, "createdAt": STAMP, "updatedAt": STAMP,
                "validatedAt": None}
        for rule in self.schemas.check("protocol/endpoint.schema.json", full):
            self.bad(rule)
        active = was_active
        if state in ("DISABLED", "REVOKED"):
            self.need(state in (end.get("registry"), end.get("first")), "P80")
            end["first"] = None
            self.need(before != "REVOKED", "P36")
            self.need(version == (was_active or max(end["versions"])), "P80")
            active = None
            end["word"] = None
            for other in end["versions"].values():
                if other["state"] != "REVOKED":
                    other.update(state=state, reason=new["reasonCode"], lost=None, checked=None, cut=False)
        else:
            self.need(state in E_NEXT[before], "P36")
        if before == "DISABLED" and state == "DECLARED":
            self.need(end.get("registry") == "RELEASED" and version == max(end["versions"]), "P80")
            for other in end["versions"].values():
                if other["state"] == "DISABLED":
                    other.update(state="DECLARED", reason=None, lost=None, checked=None)
        if state == "VALIDATING":
            one["checked"], one["cut"] = None, False
            ask = self.whose(org, "validate", lambda a: a["target"] == new["endpointId"]
                             and a["body"]["version"] == version)
            if ask is None:
                return "FORM"
            self.allowed(ask)
            if not ask["bound"]:
                self.bind(ask)
        if state in ("VERIFIED", "INCOMPATIBLE"):
            fact = one["checked"]
            if one.get("cut"):  # the gateway restarted: what was found is lost
                fact = {"reason": "GATEWAY_RESTARTED", "lostSemantics": None}
            elif not self.need(fact is not None and fact["reason"] != "GATEWAY_RESTARTED", "P79"):
                fact = {"reason": None, "lostSemantics": None}
            one["cut"] = False
            wanted = "INCOMPATIBLE" if fact["reason"] else "VERIFIED"
            rule = "P51" if fact["reason"] == "LOSSY_TRANSLATION" else "P79"
            self.need(state == wanted and new["reasonCode"] == fact["reason"]
                      and new["lostSemantics"] == fact["lostSemantics"], rule)
        if state == "ACTIVE" and before == "VERIFIED":
            ask = self.whose(org, "activate", lambda a: a["target"] == new["endpointId"]
                             and a["body"]["version"] == version, lambda a: a["target"] == new["endpointId"])
            self.need(ask is not None and ask["body"]["version"] == version
                      and ask["body"]["manifestDigest"] == one["manifestDigest"], "P21")
            if ask:
                self.allowed(ask)
            if ask and not ask["bound"]:
                self.bind(ask)
            self.need(self.own(name, one["capabilities"]), "P36")
            if was_active not in (None, version):  # P19: the replaced version, in the same transaction
                end["versions"][was_active].update(state="DECLARED", reason=None, lost=None, checked=None)
            active, end["health"] = version, None  # P81: it starts with its health good
        if {before, state} == {"ACTIVE", "DEGRADED"}:
            self.need(end.get("health") == {"DEGRADED": "LOST", "ACTIVE": "RESTORED"}[state], "P81")
        self.need(new["activeVersion"] == active, "P19")
        end["active"] = active
        one.update(state=state, reason=new["reasonCode"], lost=new["lostSemantics"])
        for call in self.withdrawn_from(name):  # P82: the version that admitted the call no longer takes calls
            held = end["versions"].get(call["version"])
            if call["out"] is None and (held is None or held["state"] not in ("ACTIVE", "DEGRADED")):
                call["out"] = self.now
        self.event(s, "ProtocolEndpoint", new["endpointId"], before, state, new["reasonCode"], None)
        return None

    # -------------------------------------------------------------------------------------------- events
    def event(self, s, kind, subject, before, after, why, correlation):
        event, move = s["event"], {"from": before, "to": after}
        wanted = [] if before == after or before is None else [
            name for name, part in self.kinds
            if part["properties"]["aggregateKind"]["const"] == kind
            and self.schemas.ok(part["properties"]["transition"], move, BASE)]
        if event is None:
            self.need(not wanted, "P62")
            return
        part = dict(self.kinds)[event["type"]]
        told = {"from": event["from"], "to": event["to"]}
        self.need(part["properties"]["aggregateKind"]["const"] == kind and self.schemas.ok(
            {"anyOf": part["anyOf"]}, {"transition": told, "reasonCode": event["reasonCode"]}, BASE), "P60")
        fits = event["type"] in wanted and (event["from"], event["to"]) == (before, after)
        self.need(fits and event["subject"] == subject and event["id"] not in self.events, "P62")
        if fits and why is not None:
            self.need(event["reasonCode"] == why, "P62")
        self.need(event["organizationId"] == s["organizationId"] == event["partitionKey"], "P63")
        if correlation is not None:
            self.need(event["correlationId"] == correlation, "P04")
        last = self.numbers.get((event["organizationId"], subject), 0)
        known = last or kind == "ProtocolInvocation"  # an endpoint of the start may have raised events before
        self.need(event["sequence"] == last + 1 if known else event["sequence"] > 0, "P64")
        self.numbers[(event["organizationId"], subject)] = max(last, event["sequence"])
        self.events[event["id"]] = event

    def on_delivered(self, s):
        event = self.events.get(s["eventId"])
        if event is None:
            return "FORM"
        self.need(event["organizationId"] == s["organizationId"], "P63")
        if s["applied"]:
            self.need((s["organizationId"], s["eventId"]) not in self.taken, "P65")
            self.taken.add((s["organizationId"], s["eventId"]))
        return None


# ------------------------------------------------------------------------------------------------ command
def judge(expect, found, code):
    if expect["result"] == "ACCEPT":
        return not found and code is None
    return expect["rule"] in found and expect.get("code", code) == code


def says(schemas, name):
    """Is this the name of a schema that asks something? common.schema.json holds definitions only."""
    try:
        return isinstance(name, str) and "type" in schemas.resolve(name, BASE)[0]
    except KeyError:
        return False


def vectors_of(path, schemas):
    """The vectors of one file. ValueError if anything in it would go by unread: a name that is unknown or stands twice,
    another list, an empty list, a vector of another form, a schema that asks nothing."""
    value = json.loads(path.read_text(encoding="utf-8"), object_pairs_hook=pairs, parse_constant=constant,
                       parse_float=number)
    if not isinstance(value, dict) or list(value) not in (["documents"], ["sequences"]):
        raise ValueError("not one list, documents or sequences")
    (name, vectors), = value.items()
    if not isinstance(vectors, list) or not vectors:
        raise ValueError("no vector")
    for vector in vectors:
        if not isinstance(vector, dict) or not isinstance(vector.get("id"), str) or not vector["id"]:
            raise ValueError("a vector without an id")
        members = ("start", "steps") if name == "sequences" else MEMBERS.get(str(vector.get("kind")), ())
        expect, rest = vector.get("expect"), ("rule",) if name == "sequences" else ("rule", "code")
        if not members or set(vector) != {"id", "text", "expect", *members}:
            raise ValueError("the members of " + vector["id"])
        if "schema" in members and not says(schemas, vector["schema"]):
            raise ValueError("the schema of " + vector["id"])
        if expect != {"result": "ACCEPT"} and not (
                isinstance(expect, dict) and set(expect) == {"result", *rest} and expect["result"] == "REFUSE"
                and isinstance(expect["rule"], str) and re.fullmatch("P[0-9]{2}", expect["rule"])
                and isinstance(expect.get("code"), (str, type(None)))):
            raise ValueError("the expect of " + vector["id"])
    return vectors


def main(argv):
    parser = argparse.ArgumentParser()
    parser.add_argument("--schemas", action="append", required=True)
    parser.add_argument("--openapi", required=True)
    parser.add_argument("files", nargs="+")
    args = parser.parse_args(argv)
    schemas, openapi = Schemas(args.schemas), json.loads(Path(args.openapi).read_text())
    files, seen, wrong = [], set(), 0
    for name in args.files:
        try:
            files.append(vectors_of(Path(name), schemas))
        except (ValueError, RecursionError) as error:
            print("NOT_JUDGED", Path(name).name, str(error) or "not strict JSON")
            return 3
    for vectors in files:
        for vector in vectors:
            if vector["id"] in seen:
                print("TWICE", vector["id"])
                wrong += 1
            seen.add(vector["id"])
            if "steps" in vector:
                found, code = Sequence(schemas, openapi, vector).run(), None
            else:
                found, code = Documents(schemas, openapi).check(vector)
            if not judge(vector["expect"], found, code):
                wrong += 1
                print("DIFFERS", vector["id"], "expected", json.dumps(vector["expect"]), "found", found, code)
    print("vectors", len(seen), "differ", wrong)
    return 1 if wrong else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
