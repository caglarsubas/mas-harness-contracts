#!/usr/bin/env python3
"""Judges vectors of the word search against the rules RT01 to RT38 of docs/retrieval-api.md.

usage: check_retrieval.py [--all] VECTORS.json
The file has the form tests/fixtures/retrieval/sequence.schema.json#/$defs/file: single documents and sequences of steps.
The checker names every rule that a vector breaks. A good vector is right if it breaks none, a bad one if the rule that
it names is among the broken ones. A line is printed for each vector that is not right, with --all for each vector; the
last line counts, and names the rules in "also" that were not found and those found beyond "rule" and "also".
Exit code 0: every vector is right; 1: one is not; 2: this text; 3: nothing was judged, for the file cannot be taken
whole or holds no vector.
It does not search and counts no words: a sequence names the matching passages and their counts. It reads the published
schemas beside it. Standard library only; writes nothing.
"""

from __future__ import annotations

import datetime
import functools
import hashlib
import json
import re
import sys
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
FORMS = ROOT / "schemas/v1alpha1/retrieval"
FILE_FORM = ROOT / "tests/fixtures/retrieval/sequence.schema.json"
ROUTE = "POST /trust/v1/policy:decideList"
START = datetime.datetime(2030, 1, 1, tzinfo=datetime.timezone.utc)
MOST_BYTES = 2048  # of a passage (RT21)
MOST_DOCUMENT = 1_048_576  # bytes of a document (RT21)
MOST_SIGNS, MOST_QUESTION_BYTES = 2000, 8000  # of a question; signs are code points as sent (RT28)
MOST_CLASSES = 128
MOST_ROWS = 16
MOST_SECONDS = 30
RETRYABLE = {
    "INDEX_UNAVAILABLE": True, "INDEX_STALE": True, "PERMISSION_UNAVAILABLE": True, "MODEL_UNAVAILABLE": True,
    "PASSAGE_SUPERSEDED": True, "LAST_CHECK_UNAVAILABLE": True, "NO_MATCH": False, "SEARCH_NOT_PERMITTED": False,
    "BUDGET_EXHAUSTED": False, "ANSWER_SOURCES_UNREADABLE": False, "REQUEST_INVALID": False, "PASSAGE_NOT_AVAILABLE": False, "PASSAGE_MISMATCH": False,
}
ATTRIBUTES = {"classification", "residency", "connectorKind", "readerGroups"}
MOST_GROUPS = 16
GROUP = re.compile(r"[a-zA-Z0-9][a-zA-Z0-9._:/-]{0,127}")
GONE, UNSURE, REMOVED = "PERMISSION_GONE", "NOT_CONFIRMED", "SOURCE_WITHDRAWN_OR_NOT_KEPT"
WITHHELD = "WITHHELD_AT_LAST_CHECK"
# What a member that is in no form gives away by its name (the page, "Which rule a fault breaks").
TELLING_NAMES = (
    (("retrieve-request", "resolve-request"), ("tenant", "organization", "subject", "user", "person"), {"RT11"}),
    (("retrieve-request",), ("term", "concept", "class", "ontology", "mapping"), {"RT27"}),
    (("retrieve-answer", "resolve-answer"), ("latest", "newer", "newest"), {"RT18"}),
    (("retrieve-answer",), ("count", "total", "withheld", "hidden"), {"RT05"}),
    (("retrieve-answer",), ("source",), {"RT23"}),
    (("refusal",), ("passages",), {"RT02"}),
    (("answer-ending",), ("requestdigest",), {"RT20"}),
    (("answer-ending", "retrieve-answer", "resolve-answer", "refusal"), ("record", "decision", "randomvalue"), {"RT31"}),
    (("answer-ending",), ("stage", "count", "withheld"), {"RT24", "RT30"}),
)


def are_groups(value: Any) -> bool:
    return (isinstance(value, list) and 1 <= len(value) <= MOST_GROUPS
            and all(isinstance(group, str) and GROUP.fullmatch(group) for group in value)
            and value == sorted(set(value)))


class Unusable(ValueError):
    """The file, or a sequence in it, cannot be judged."""


# The published forms, read by the few words of JSON Schema that they use.

def _object(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    value = dict(pairs)
    if len(value) != len(pairs):
        raise ValueError("a member stands twice")
    return value


def _refuse(value: str) -> None:
    raise ValueError(f"{value} is no JSON number")


def read(raw: bytes) -> Any:
    return json.loads(raw.decode("utf-8", errors="strict"), object_pairs_hook=_object, parse_constant=_refuse)


@functools.lru_cache(maxsize=None)
def form(path: Path) -> dict[str, Any]:
    return read(path.read_bytes())


def same(left: Any, right: Any) -> bool:
    return type(left) is type(right) and left == right


def whole(value: Any) -> bool:
    return type(value) is int or type(value) is float and value.is_integer()


KINDS = {"object": lambda v: isinstance(v, dict), "array": lambda v: isinstance(v, list), "string": lambda v: isinstance(v, str),
         "boolean": lambda v: isinstance(v, bool), "null": lambda v: v is None, "integer": whole}
WORDS = {"$schema", "$id", "$comment", "$defs", "title", "$ref", "type", "const", "enum", "pattern", "minLength", "maxLength", "minimum", "maximum",
         "minItems", "maxItems", "uniqueItems", "items", "required", "properties", "additionalProperties", "allOf", "oneOf", "if", "then", "not"}
Fault = tuple[tuple[Any, ...], str, str]


def faults(schema: Any, value: Any, home: Path, at: tuple[Any, ...] = ()) -> list[Fault]:
    """(place, kind, name) for each way in which the value has not the form."""
    if schema is False:
        return [(at, "member", str(at[-1]) if at else "")]
    if unknown := set(schema) - WORDS:
        raise Unusable(f"{home.name} uses words that this checker does not read: {sorted(unknown)}")
    found: list[Fault] = []
    if "$ref" in schema:
        name, _, fragment = schema["$ref"].partition("#")
        target = (home.parent / name).resolve() if name else home
        if not target.is_relative_to(ROOT):
            raise Unusable(f"{home.name} points out of this repository")
        part: Any = form(target)
        for token in fragment.split("/")[1:]:
            part = part[token]
        found += faults(part, value, target, at)
    kinds = schema.get("type", [])
    kinds = [kinds] if isinstance(kinds, str) else kinds
    if kinds and not any(KINDS[kind](value) for kind in kinds):
        return found + [(at, "null" if value is None else "type", "")]
    if "const" in schema and not same(value, schema["const"]) or "enum" in schema and not any(same(value, item) for item in schema["enum"]):
        found.append((at, "null" if value is None else "word", ""))
    if isinstance(value, str):
        if "pattern" in schema and re.search(schema["pattern"], value) is None:
            found.append((at, "pattern", ""))
        if not schema.get("minLength", 0) <= len(value) <= schema.get("maxLength", len(value)):
            found.append((at, "size", ""))
    if whole(value) and not schema.get("minimum", value) <= value <= schema.get("maximum", value):
        found.append((at, "size", ""))
    if isinstance(value, list):
        if not schema.get("minItems", 0) <= len(value) <= schema.get("maxItems", len(value)):
            found.append((at, "size", ""))
        if schema.get("uniqueItems") and any(same(a, b) for i, a in enumerate(value) for b in value[:i]):
            found.append((at, "twice", ""))
        if "items" in schema:
            for index, item in enumerate(value):
                found += faults(schema["items"], item, home, at + (index,))
    if isinstance(value, dict):
        members = schema.get("properties", {})
        found += [(at, "missing", name) for name in schema.get("required", []) if name not in value]
        for name, item in value.items():
            if name in members:
                found += faults(members[name], item, home, at + (name,))
            elif schema.get("additionalProperties") is False:
                found.append((at + (name,), "member", name))
    for part in schema.get("allOf", []):
        found += faults(part, value, home, at)
    if "oneOf" in schema:
        ways = [faults(part, value, home, at) for part in schema["oneOf"]]
        if sum(not way for way in ways) != 1:
            found += min(ways, key=len) or [(at, "choice", "")]
    if "not" in schema and not faults(schema["not"], value, home, at):
        found.append((at, "forbidden", ""))
    if "if" in schema and not faults(schema["if"], value, home, at):
        found += faults(schema.get("then", {}), value, home, at)
    return found


# Bytes, digests and times.

def size(text: str) -> int:
    return len(text.encode("utf-8", errors="surrogatepass"))


def is_text(text: str) -> bool:
    return not any("\ud800" <= sign <= "\udfff" for sign in text)


def canonical(value: Any) -> bytes:
    return json.dumps(value, ensure_ascii=False, allow_nan=False, sort_keys=True, separators=(",", ":")).encode("utf-8", errors="surrogatepass")


def digest(raw: bytes) -> str:
    return "sha256:" + hashlib.sha256(raw).hexdigest()


def output_digest(passages: list[dict[str, Any]]) -> str:
    return digest(canonical([item["reference"] for item in passages]))


def request_digest(organization: str, person: str, request: Any) -> str:
    return digest(canonical({"organizationId": organization, "subjectId": person, "request": request}))


def moment(at: int) -> str:
    return (START + datetime.timedelta(milliseconds=at)).strftime("%Y-%m-%dT%H:%M:%SZ")


def holds_floor(matched: int, telling: int, floor: dict[str, int]) -> bool:
    return 0 < matched <= telling and matched * floor["denominator"] >= telling * floor["numerator"]


def share_bytes(left: dict[str, Any], right: dict[str, Any]) -> bool:
    if (left["sourceId"], left["documentVersion"]) != (right["sourceId"], right["documentVersion"]):
        return False
    return left["passage"]["start"] < right["passage"]["end"] and right["passage"]["start"] < left["passage"]["end"]


def place(reference: dict[str, Any]) -> tuple[Any, ...]:
    return reference["sourceId"], reference["documentVersion"], reference["passage"]["start"], reference["passage"]["end"]


# Single documents.

def _in_reference(name: str, at: tuple[Any, ...]) -> bool:
    return name == "passage-reference" or "reference" in at or "references" in at and at[-1] != "references"


def _at(value: Any, at: tuple[Any, ...]) -> Any:
    for step in at:
        value = value[step]
    return value


def _of_fault(name: str, value: dict[str, Any], fault: Fault) -> set[str]:
    at, kind, member = fault
    rules: set[str] = {"RT01"} if kind in ("member", "word", "null") else set()
    if kind == "member":
        for forms, parts, more in TELLING_NAMES:
            if name in forms and any(part in member.lower().replace("_", "") for part in parts):
                rules |= more
        if name == "retrieve-answer" and value.get("outcome") == "NO_MATCH":
            rules.add("RT07")
    if _in_reference(name, at):
        return rules | {"RT10"} | ({"RT21"} if kind == "size" and at[-1] == "end" and _at(value, at) > MOST_DOCUMENT else set())
    last = at[-1] if at else member
    if last == "retryable" and kind == "word":
        return {"RT36"}
    if name == "retrieve-request" and last == "question":
        rules.add("RT28")
    if name in ("retrieve-answer", "resolve-answer"):
        rules |= {"indexedThrough": {"RT18"}, "newerVersionAccepted": {"RT18"}, "outputDigest": {"RT08"}, "requestDigest": {"RT20"}, "passages": {"RT02"}}.get(member or last, set())
        if last == "text":
            rules.add("RT21")
    if name == "withheld-evidence":
        rules |= {"RT06"} | ({"RT31"} if "randomValue" in (last, member) else {"RT26"} if "reason" in (last, member) else set())
    always = ("ending", "retryable") if kind == "missing" else ()
    if name == "answer-ending" and kind != "member" and (member or last) in ("references", "showForSeconds", "reason", *always):
        rules.add("RT24")
    if name in ("answer-ending", "refusal") and "retryable" in (last, member):
        rules.add("RT36")
    return rules or {"RT01"}


def _ending(value: dict[str, Any]) -> set[str]:
    rules: set[str] = set()
    ending, reason, retryable = value.get("ending"), value.get("reason"), value.get("retryable")
    must = {"ANSWERED": {"references", "showForSeconds"}, "NOT_ANSWERED": {"reason"}, WITHHELD: set()}.get(ending if isinstance(ending, str) else "")
    if must is None:
        return rules
    if {"references", "showForSeconds", "reason"} & set(value) != must:
        rules.add("RT24")
    due = {"ANSWERED": False, WITHHELD: True}.get(ending, RETRYABLE.get(reason) if isinstance(reason, str) else None)
    if due is not None and retryable is not due:
        rules |= {"RT25", "RT36"} if ending == WITHHELD else {"RT36"}
    return rules


def _references(name: str, value: Any) -> list[dict[str, Any]]:
    """The references of a document that have their form."""
    if name == "passage-reference":
        held = [value]
    elif name == "retrieve-answer":
        passages = value.get("passages")
        held = [item.get("reference") for item in passages if isinstance(item, dict)] if isinstance(passages, list) else []
    else:
        held = value["references"] if isinstance(value.get("references"), list) else []
    home = FORMS / "passage-reference.schema.json"
    return [item for item in held if not faults(form(home), item, home)]


def judge_document(name: str, value: Any, given: dict[str, Any] | None = None) -> set[str]:
    """Every rule that a single document breaks."""
    if name == "citation":
        cited, expected = value["cited"], value["expected"]
        right = place(cited)[:2] == place(expected)[:2] and cited["passage"]["start"] <= expected["passage"]["start"] and expected["passage"]["end"] <= cited["passage"]["end"]
        return set() if right else {"RT22"}
    if name == "word-count":
        return set() if value["found"] is holds_floor(value["matched"], value["telling"], value["floor"]) else {"RT29"}
    home = FORMS / f"{name}.schema.json"
    paired = name in ("answer-ending", "refusal", "retrieve-answer", "withheld-evidence")
    published = form(home)
    rules: set[str] = set()
    for fault in faults({key: item for key, item in published.items() if key != "oneOf"} if paired else published, value, home):
        rules |= _of_fault(name, value, fault)
    if name == "answer-ending":
        rules |= _ending(value)
    if name == "refusal" and isinstance(value.get("reasonCode"), str) and value["reasonCode"] in RETRYABLE and value.get("retryable") is not RETRYABLE[value["reasonCode"]]:
        rules.add("RT36")
    if name == "retrieve-request" and isinstance(value.get("question"), str) and not (
            is_text(value["question"]) and "\0" not in value["question"] and 1 <= len(value["question"]) <= MOST_SIGNS and size(value["question"]) <= MOST_QUESTION_BYTES):
        rules.add("RT28")
    if name == "withheld-evidence":
        digests = value.get("sourceDigests")
        if value.get("reason") == GONE and "decisionId" not in value:
            rules.add("RT06")
        if isinstance(digests, list) and all(isinstance(item, str) for item in digests):
            if digests != sorted(set(digests)) or whole(value.get("count")) and len(digests) > value["count"]:
                rules.add("RT06")
    references = _references(name, value)
    for reference in references:
        length = reference["passage"]["end"] - reference["passage"]["start"]
        rules |= {"RT21"} if length > MOST_BYTES else {"RT10"} if length < 1 else set()
    if name == "resolve-answer" and isinstance(value.get("results"), list):
        for item in value["results"]:
            if isinstance(item, dict):
                if isinstance(item.get("text"), str) and size(item["text"]) > MOST_BYTES:
                    rules.add("RT21")
                if "reasonCode" in item:
                    rules |= judge_document("refusal", item)
    if name == "retrieve-answer":
        rules |= _retrieve_answer(value, given)
    if paired and not rules and faults(published, value, home):
        rules.add("RT01")
    return rules


def _retrieve_answer(value: dict[str, Any], given: dict[str, Any] | None) -> set[str]:
    rules: set[str] = set()
    passages = value.get("passages")
    if not isinstance(passages, list):
        return rules
    if value.get("outcome") == "MATCHES" and not passages or value.get("outcome") == "NO_MATCH" and passages:
        rules.add("RT02")
    references = _references("retrieve-answer", value)
    for item in passages:
        if isinstance(item, dict) and isinstance(item.get("text"), str):
            if size(item["text"]) > MOST_BYTES:
                rules.add("RT21")
            elif item.get("reference") in references:
                span, raw = item["reference"]["passage"], item["text"].encode("utf-8", errors="surrogatepass")
                if len(raw) != span["end"] - span["start"] or digest(raw) != item["reference"]["passageDigest"]:
                    rules.add("RT10")
    if len(references) == len(passages) and value.get("outputDigest") != output_digest(passages):
        rules.add("RT08")
    if any(share_bytes(one, other) for index, one in enumerate(references) for other in references[:index]):
        rules.add("RT29")
    if given:
        if value.get("requestDigest") != request_digest(given["organizationId"], given["person"], given["request"]):
            rules.add("RT20")
        if whole(given["request"].get("topK")) and len(passages) > given["request"]["topK"]:
            rules.add("RT29")
    return rules


# Sequences.

class World:
    """What the steps have told so far, and the rules that they have broken."""

    def __init__(self, sequence: dict[str, Any]) -> None:
        self.organization = sequence["organizationId"]
        self.checks, self.delivers = sequence["services"]["checks"], sequence["services"]["delivers"]
        self.limit = sequence["limitMs"]
        self.passages = {item["name"]: item for item in sequence["passages"]}
        self.at = 0
        self.stopped: set[str] = set()
        self.events_read = 0
        self.accepted: dict[str, list[dict[str, Any]]] = {}
        self.classes: dict[str, str] = {}
        self.attributes: dict[str, dict[str, Any]] = {}
        self.withdrawn: set[str] = set()
        self.forgotten: set[tuple[str, str]] = set()
        self.permits: dict[str, set[str]] = {}
        self.active: dict[str, Any] | None = None
        self.was_active: set[tuple[str, str]] = set()
        self.searches: dict[str, dict[str, Any]] = {}
        self.followed: set[str] = set()
        self.checked: dict[str, dict[str, Any]] = {}
        self.withheld: set[str] = set()
        self.ended: dict[str, Any] = {}
        self.ended_at: dict[str, int] = {}
        self.asked: dict[str, list[dict[str, Any]]] = {}
        self.model: dict[str, dict[str, Any]] = {}
        self.orders: dict[bytes, list[Any]] = {}
        self.replies: list[tuple[Any, Any]] = []
        self.waiting_records: dict[str, bytes] = {}
        self.random_values: set[str] = set()
        self.rules: set[str] = set()
        if len(self.passages) != len(sequence["passages"]):
            raise Unusable("two passages have one name")
        self.digests: dict[tuple[Any, ...], tuple[str, str]] = {}
        for item in self.passages.values():
            raw = item["text"].encode("utf-8", errors="surrogatepass")
            reference = item["reference"]
            if digest(raw) != reference["passageDigest"] or len(raw) != reference["passage"]["end"] - reference["passage"]["start"]:
                raise Unusable(f"the text of {item['name']} is not its reference's")
            self.digests[place(reference)] = (reference["passageDigest"], item["text"])

    def run(self, steps: list[dict[str, Any]]) -> set[str]:
        for step in steps:
            if step["at"] < self.at:
                raise Unusable("a step goes back in time")
            self.at = step["at"]
            if "EVENTS" not in self.stopped:
                self.events_read = self.at
            getattr(self, "do_" + step["do"].replace("-", "_"))(step)
        return self.rules

    def broke(self, *rules: str) -> None:
        self.rules.update(rules)

    # What happens to the documents, the permissions and the parts.

    def do_accept(self, step: dict[str, Any]) -> None:
        source, name = step["source"], step.get("class", step["source"])
        if source in self.withdrawn:
            raise Unusable("a withdrawn source gets a version")
        attributes = step.get("attributes")
        if attributes is not None and (set(attributes) != ATTRIBUTES or not are_groups(attributes["readerGroups"])):
            self.broke("RT19")
        if self.classes.setdefault(source, name) != name:
            self.broke("RT19")
        if attributes is not None:
            for other, held in self.attributes.items():
                if (canonical(held) == canonical(attributes)) != (self.classes[other] == name):
                    self.broke("RT19")
            self.attributes[source] = attributes
        self.accepted.setdefault(source, []).append(step)

    def do_activate(self, step: dict[str, Any]) -> None:
        if step["through"] > self.at or step["floor"]["numerator"] > step["floor"]["denominator"]:
            raise Unusable("a generation is not possible as it stands")
        versions = {}
        for source, held in self.accepted.items():
            known = [item for item in held if item["at"] <= step["through"]]
            if known and source not in self.withdrawn and known[-1]["kind"] in ("TEXT", "MARKDOWN"):
                versions[source] = known[-1]["version"]
        if len({self.classes[source] for source in versions}) > MOST_CLASSES:
            self.broke("RT19")
        self.active = {"id": step["generation"], "through": step["through"], "floor": step["floor"], "versions": versions}
        self.was_active |= set(versions.items())

    def do_withdraw(self, step: dict[str, Any]) -> None:
        self.withdrawn.add(step["source"])

    def do_forget(self, step: dict[str, Any]) -> None:
        self.forgotten.add((step["source"], step["version"]))

    def do_grant(self, step: dict[str, Any]) -> None:
        self.permits.setdefault(step["person"], set()).add(step["to"])

    def do_revoke(self, step: dict[str, Any]) -> None:
        self.permits.setdefault(step["person"], set()).discard(step["to"])

    def do_stop(self, step: dict[str, Any]) -> None:
        self.stopped.add(step["part"])

    def do_start(self, step: dict[str, Any]) -> None:
        self.stopped.discard(step["part"])
        if step["part"] == "EVENTS":
            self.events_read = self.at

    def do_ontology(self, step: dict[str, Any]) -> None:
        """Nothing that the search may use changes (RT27)."""

    def do_crash(self, step: dict[str, Any]) -> None:
        """What was asked and answered stands; only the steps after it are judged (RT09)."""

    # What may be read.

    def permitted(self, person: str, what: str) -> bool:
        return what in self.permits.get(person, set())

    def class_of(self, source: str) -> str:
        return self.classes.get(source, source)

    def newer(self, person: str, source: str, version: str) -> bool:
        held = self.accepted.get(source, [])
        places = [index for index, item in enumerate(held) if item["version"] == version]
        return bool(places) and any(item["version"] != version and person not in item.get("hiddenFrom", []) for item in held[places[-1] + 1:])

    def waiting(self) -> list[int]:
        through = self.active["through"] if self.active else -1
        return [item["at"] for source, held in self.accepted.items() if source not in self.withdrawn
                for item in held if item["at"] > through and item["kind"] in ("TEXT", "MARKDOWN")]

    def stale(self) -> bool:
        waiting = self.waiting()
        return bool(waiting) and self.at - min(waiting) > self.limit or self.at - self.events_read > self.limit

    def index_away(self) -> bool:
        return bool({"STORE", "WITHDRAWN_LIST"} & self.stopped) or self.active is None

    # The questions to the permission service.

    def _reply(self, step: dict[str, Any], call: dict[str, Any], short: bool) -> tuple[dict[tuple[Any, str], bool] | None, set[str]]:
        """Yes or no for each row, or None if the reply counts as none; with the rule that a yes out of it would break."""
        reply = call["reply"]
        if reply is None:
            return None, {"RT38"}
        if "PERMISSION" in self.stopped:
            raise Unusable("a part that is stopped has replied")
        if reply.get("person", step["person"]) != step["person"] or reply.get("organizationId", self.organization) != self.organization:
            return None, {"RT19"}
        asked = [(row.get("source"), row["class"]) for row in call["rows"]]
        told = [(row.get("source"), row["class"]) for row in reply["rows"]]
        if short or len(set(told)) != len(told) or set(told) != set(asked):
            return None, {"RT19"}
        return {(row.get("source"), row["class"]): row["allowed"] and not row.get("obligations", 0) for row in reply["rows"]}, set()

    # The search.

    def do_search(self, step: dict[str, Any]) -> None:
        answer, person, operation = step["answer"], step["person"], step["operation"]
        self._started(step)
        name = "refusal" if "reasonCode" in answer else "retrieve-answer"
        given = {"organizationId": self.organization, "person": person, "request": step["request"]}
        self.rules |= judge_document(name, answer, given if name == "retrieve-answer" else None)
        said = answer.get("reasonCode", answer.get("outcome"))
        faulty = judge_document("retrieve-request", step["request"])
        self.searches[operation] = {"step": step, "said": said, "generation": answer.get("generationId")}
        if faulty:
            if said not in ("REQUEST_INVALID", "SEARCH_NOT_PERMITTED", "PERMISSION_UNAVAILABLE"):
                self.rules |= faulty
            return
        if said == "REQUEST_INVALID":
            self.broke("RT28")
            return
        visible, why = self._visible_classes(step)
        if "PERMISSION" in self.stopped:
            silent = any(call["reply"] is None for call in step.get("calls", []))
            self._refusal(said, "PERMISSION_UNAVAILABLE", {"RT04"} | ({"RT12"} | ({"RT19"} if silent else set()) if name != "refusal" else set()))
        elif not self.permitted(person, "SEARCH"):
            self._refusal(said, "SEARCH_NOT_PERMITTED", {"RT04"})
        elif self.index_away():
            rules = {"RT03"} | ({"RT17"} if {"STORE", "WITHDRAWN_LIST"} & self.stopped else set()) | ({"RT29"} if not step["telling"] and said == "NO_MATCH" else set())
            self._refusal(said, "INDEX_UNAVAILABLE", rules)
        elif self.stale():
            self._refusal(said, "INDEX_STALE", {"RT16"} | ({"RT03"} if said == "NO_MATCH" else set()))
        elif visible is None:
            self._refusal(said, "PERMISSION_UNAVAILABLE", why)
        elif name == "refusal":
            stale = {"RT16"} | ({"RT15"} if self.waiting() else set()) | ({"RT17"} if self.withdrawn else set())
            self.rules |= {"INDEX_STALE": stale, "INDEX_UNAVAILABLE": {"RT03"}}.get(str(said), {"RT04"})
        else:
            self._found(step, visible)

    def _refusal(self, said: Any, due: str, rules: set[str]) -> None:
        if said != due:
            self.rules |= rules

    def _started(self, step: dict[str, Any]) -> None:
        """Who started the search, and whether it may start (RT09, RT14, RT34)."""
        operation, before = step["operation"], step.get("after")
        platform = step.get("startedBy", "PERSON") == "PLATFORM"
        if platform and before is None and operation not in self.searches:
            raise Unusable("a search of the platform follows no operation")
        if before is not None and before not in self.searches:
            raise Unusable("a search follows an operation that never searched")
        if operation in self.searches:
            self.broke("RT34" if operation in self.withheld else "RT14" if self._superseded(operation) else "RT09")
        elif platform and before is not None:
            first = self.searches[before]
            if before in self.withheld:
                self.broke("RT34")
            elif not self._superseded(before):
                self.broke("RT09")
            elif before in self.followed or first["step"].get("startedBy") == "PLATFORM":
                self.broke("RT14")
            else:
                answer = step["answer"]
                if canonical(step["request"]) != canonical(first["step"]["request"]) or step["person"] != first["step"]["person"]:
                    self.broke("RT14")
                if "outcome" in answer and (answer.get("generationId") == first["generation"] or answer.get("requestDigest") != first["step"]["answer"].get("requestDigest")):
                    self.broke("RT14")
            self.followed.add(before)

    def _known(self, operation: str) -> dict[str, Any] | None:
        """The last check whose reply has come by now; one without a reply if none has; None if nobody asked (RT35)."""
        found: dict[str, Any] | None = None
        for check in self.asked.get(operation, []):
            late = check["open"] and operation in self.ended_at and self.ended_at[operation] < check["handed"]
            if check["answer"] is not None and check["handed"] <= self.at and not late:
                found = check
            elif found is None:
                found = {**check, "answer": None}
        return found

    def _superseded(self, operation: str) -> bool:
        answer = (self._known(operation) or {}).get("answer")
        return isinstance(answer, dict) and answer.get("reason") == "PASSAGE_SUPERSEDED"

    def _visible_classes(self, step: dict[str, Any]) -> tuple[set[str] | None, set[str]]:
        """The classes that the person may see; None if the reply to the question counts as none (RT19)."""
        names = {self.class_of(source) for source in self.active["versions"]} if self.active else set()
        if "calls" not in step or not self.permitted(step["person"], "SEARCH") or self.index_away() or self.stale():
            return {name for name in names if self.permitted(step["person"], name)}, set()
        if len(step["calls"]) != 1:
            self.broke("RT19")
            return None, {"RT19"}
        call = step["calls"][0]
        rows = [row["class"] for row in call["rows"]]
        needed = {self.class_of(source) for source in self.active["versions"] if source not in self.withdrawn} if self.active else set()
        if call["route"] != ROUTE or any("source" in row for row in call["rows"]) or len(set(rows)) != len(rows) or len(rows) > MOST_CLASSES or not needed <= set(rows) <= names:
            self.broke("RT19")
        decided, _ = self._reply(step, call, len(set(rows)) != len(rows) or not needed <= set(rows))
        if decided is None:
            return None, {"RT19"}
        return {name for (_, name), allowed in decided.items() if allowed}, set()

    def _found(self, step: dict[str, Any], visible: set[str]) -> None:
        answer, person, active = step["answer"], step["person"], self.active
        assert active is not None
        if answer.get("generationId") != active["id"]:
            self.broke("RT15")
        if answer.get("indexedThrough") != moment(active["through"]):
            self.broke("RT18")
        matches: dict[tuple[Any, ...], dict[str, Any]] = {}
        for item in step["matches"]:
            if item["passage"] not in self.passages or item["matched"] > step["telling"]:
                raise Unusable("a match is not possible as it stands")
            matches[place(self.passages[item["passage"]]["reference"])] = item

        def in_index(key: tuple[Any, ...]) -> bool:
            return active["versions"].get(key[0]) == key[1]

        def over_floor(key: tuple[Any, ...]) -> bool:
            return holds_floor(matches[key]["matched"], step["telling"], active["floor"])

        def first(keys: list[tuple[Any, ...]]) -> list[tuple[Any, ...]]:
            kept: list[tuple[Any, ...]] = []
            for key in sorted(keys, key=lambda item: (-matches[item]["matched"], matches[item]["closeness"], item)):
                if not any(key[:2] == other[:2] and key[2] < other[3] and other[2] < key[3] for other in kept):
                    kept.append(key)
            return kept[:step["request"]["topK"]]

        ready = [key for key in matches if in_index(key) and over_floor(key) and key[0] not in self.withdrawn]
        due = first([key for key in ready if self.class_of(key[0]) in visible])
        references = _references("retrieve-answer", answer)
        given = [place(item) for item in references]
        for key in given:
            if key in due:
                continue
            kind = next((item["kind"] for item in self.accepted.get(key[0], []) if item["version"] == key[1]), None)
            if key[0] in self.withdrawn:
                self.broke("RT17")
            elif kind not in (None, "TEXT", "MARKDOWN"):
                self.broke("RT23")
            elif key not in matches or not in_index(key):
                self.broke("RT14" if key[:2] in self.was_active else "RT15" if kind else "RT29")
            elif self.class_of(key[0]) not in visible:
                self.broke("RT05", "RT12", *({"RT19"} if "calls" in step else set()))
            else:
                self.broke("RT29")
        lost = [key for key in due if key not in given]
        if lost:
            cut_first = [key for key in first(ready) if self.class_of(key[0]) in visible]
            if self.withdrawn and set(lost) == set(due):
                self.broke("RT17")
            self.broke("RT19" if set(cut_first) == set(given) else "RT29")
        elif len(given) == len(due) and given != due:
            self.broke("RT29")
        if len(set(given)) != len(given):
            self.broke("RT29")
        for item in answer["passages"] if isinstance(answer.get("passages"), list) else []:
            if isinstance(item, dict) and item.get("reference") in references:
                key = place(item["reference"])
                if item.get("newerVersionAccepted") is not self.newer(person, key[0], key[1]):
                    self.broke("RT18")
                if key in self.digests and self.digests[key][0] != item["reference"]["passageDigest"]:
                    self.broke("RT10")
        about = canonical([person, step["request"], active["id"], sorted(self.withdrawn), sorted(visible)])
        if self.orders.setdefault(about, given) != given:
            self.broke("RT27")

    # Reading again.

    def do_resolve(self, step: dict[str, Any]) -> None:
        answer, person = step["answer"], step["person"]
        if step.get("purpose") == "LAST_CHECK":
            self.broke("RT30")
        faulty = judge_document("resolve-request", step["request"])
        refused = answer.get("reasonCode") if "reasonCode" in answer else None
        self.rules |= judge_document("refusal" if refused is not None else "resolve-answer", answer)
        if refused == "INDEX_STALE":
            self.broke("RT16")
        if faulty:
            if refused not in ("REQUEST_INVALID", "PERMISSION_UNAVAILABLE"):
                self.rules |= faulty
            return
        away = {word for word, is_so in (("PERMISSION_UNAVAILABLE", "PERMISSION" in self.stopped), ("INDEX_UNAVAILABLE", self.index_away())) if is_so}
        if away:
            if refused not in away:
                self.broke(*({"RT12"} if "PERMISSION_UNAVAILABLE" in away else set()), *({"RT17"} if {"STORE", "WITHDRAWN_LIST"} & self.stopped else set()),
                           *({"RT03"} if away == {"INDEX_UNAVAILABLE"} else set()))
            return
        if refused is not None:
            if refused != "INDEX_STALE":
                self.broke("RT13")
            return
        results = answer.get("results") if isinstance(answer.get("results"), list) else []
        references = step["request"]["references"]
        if len(results) != len(references):
            self.broke("RT13")
        for reference, result in zip(references, results):
            if isinstance(result, dict):
                self._resolved(person, reference, result)

    def _resolved(self, person: str, reference: dict[str, Any], result: dict[str, Any]) -> None:
        source, version = reference["sourceId"], reference["documentVersion"]
        said = result.get("reasonCode")
        kept = (source, version) in self.was_active and (source, version) not in self.forgotten and source not in self.withdrawn
        if not kept or not self.permitted(person, source):
            if said is None:
                self.broke("RT17" if source in self.withdrawn else "RT13" if not kept else "RT12")
            if said != "PASSAGE_NOT_AVAILABLE":
                self.broke("RT13")
            return
        held = self._held(reference)
        if held is None:
            if said != "PASSAGE_MISMATCH":
                self.broke("RT10" if said is None else "RT13")
            return
        if said is not None:
            self.broke("RT13")
            return
        assert self.active is not None
        swapped = self.active["versions"].get(source) != version
        if result.get("state") == ("CURRENT" if swapped else "SUPERSEDED"):
            self.broke("RT14" if swapped else "RT15")
        if result.get("newerVersionAccepted") is not self.newer(person, source, version):
            self.broke("RT18")
        if result.get("text") != held:
            self.broke("RT10")

    def _held(self, reference: dict[str, Any]) -> str | None:
        """The passage's text, or None if the digest does not fit."""
        known = self.digests.get(place(reference))
        if known is None:
            raise Unusable("a reference names a place that the sequence does not know")
        return known[1] if known[0] == reference["passageDigest"] else None

    # The last check.

    def do_check(self, step: dict[str, Any]) -> None:
        operation, answer, handed = step["operation"], step["answer"], step.get("answeredAt", step["at"])
        if handed < step["at"]:
            raise Unusable("a reply comes before its question")
        if self.checks == self.delivers:
            self.broke("RT30")
        if operation in self.model and canonical(step["request"].get("references")) != canonical(self.model[operation]["given"]):
            self.broke("RT24")
        if answer is None:
            if "CHECKING_SERVICE" not in self.stopped:
                self.broke("RT35")
            silent = {"at": step["at"], "handed": step["at"], "answer": None, "evidence": True, "open": operation not in self.ended}
            self.checked.setdefault(operation, silent)
            self.asked.setdefault(operation, []).append(silent)
            return
        if "CHECKING_SERVICE" in self.stopped:
            raise Unusable("a part that is stopped has replied")
        if "raw" in step:
            try:
                if canonical(read(step["raw"].encode("utf-8", errors="strict"))) != canonical(answer):
                    raise ValueError("raw is another reply")
            except (ValueError, RecursionError) as exc:
                raise Unusable("raw is not the reply") from exc
        faulty = judge_document("resolve-request", step["request"])
        if faulty:
            if answer.get("reasonCode") != "REQUEST_INVALID":
                self.rules |= faulty
            else:  # for the delivering service this is no ending, and so no reply
                self.asked.setdefault(operation, []).append({"at": step["at"], "handed": handed, "answer": answer, "evidence": True, "open": operation not in self.ended})
            return
        was_withheld, before = operation in self.withheld, self.checked.get(operation)
        if before and isinstance(before["answer"], dict) and before["answer"].get("ending") == "ANSWERED" and step["at"] > self._bound(before):
            self.broke("RT37")
        self.checked[operation] = {"at": step["at"], "handed": handed, "answer": answer, "evidence": "EVIDENCE_STORE" not in self.stopped, "open": operation not in self.ended}
        self.asked.setdefault(operation, []).append(self.checked[operation])
        if "ending" in answer:
            self.rules |= judge_document("answer-ending", answer)
        references = step["request"]["references"]
        reasons, why, life = self._against(step, references, handed)
        said = answer.get("ending")
        if was_withheld:
            if step.get("calls") or said != WITHHELD:
                self.broke("RT34")
            due = WITHHELD
        elif any(reasons):
            due = WITHHELD
            self.withheld.add(operation)
        else:
            due = "SUPERSEDED" if any(self._is_superseded(item) for item in references) else "ANSWERED"
        if due == WITHHELD:
            self.replies.append((step.get("status"), step.get("raw", canonical(answer).decode("utf-8", errors="surrogatepass"))))
            if self.replies[-1] != self.replies[0]:
                self.broke("RT33")
        right = self._handed(answer, due, why, references, life)
        if not right and due == WITHHELD and "EVIDENCE_STORE" in self.stopped:
            self.broke("RT32")
        if "records" in step and not was_withheld:
            self._records(step, references, reasons, handed)

    def _handed(self, answer: dict[str, Any], due: str, why: set[str], references: list[Any], life: int | None) -> bool:
        """Whether the ending is the right one, and which rules a wrong one breaks."""
        said, reason = answer.get("ending"), answer.get("reason")
        if "ending" not in answer:
            self.broke("RT30", *({"RT35"} if due == WITHHELD else set()))
            return False
        if said == "ANSWERED":
            if due != "ANSWERED":
                self.rules |= {"RT14"} if due == "SUPERSEDED" else why
                return False
            if canonical(answer.get("references")) != canonical(references):
                self.broke("RT24")
            if life is not None and answer.get("showForSeconds") != min(MOST_SECONDS, life // 1000):
                self.broke("RT37")
            return True
        if said == WITHHELD:
            if due != WITHHELD:
                self.broke("RT26", *({"RT14"} if due == "SUPERSEDED" else set()))
            return due == WITHHELD
        if reason == "PASSAGE_SUPERSEDED":
            if due != "SUPERSEDED":
                self.broke("RT14" if due == WITHHELD else "RT15")
            return due == "SUPERSEDED"
        self.broke("RT30", *({"RT35"} if due == WITHHELD else set()))
        return False

    def _is_superseded(self, reference: dict[str, Any]) -> bool:
        return self.active is not None and self.active["versions"].get(reference["sourceId"]) != reference["documentVersion"]

    def _against(self, step: dict[str, Any], references: list[dict[str, Any]], handed: int) -> tuple[list[set[str]], set[str], int | None]:
        """For each reference the true reasons to withhold it, the rules that a delivery would break, and the life of the yes."""
        person, calls = step["person"], step.get("calls")
        if step["operation"] in self.withheld:
            return [{UNSURE} for _ in references], {"RT34"}, None
        why: set[str] = set()
        decided: dict[tuple[Any, str], bool] | None = None
        life: int | None = None
        unsure = "PERMISSION" in self.stopped
        if unsure:
            why.add("RT38")
        if calls is not None:
            decided = {}
            if calls:
                decided, life, more = self._calls(step, references, calls, handed)
                why |= more
            unsure = unsure or not decided
            if not calls:
                why.add("RT38")
        bound = {(row.get("source"), row["class"]) for call in calls or [] if call["reply"] for row in call["reply"]["rows"] if row["allowed"] and row.get("obligations", 0)}
        reasons = []
        for reference in references:
            source, version = reference["sourceId"], reference["documentVersion"]
            name, true = self.class_of(source), set()
            if {"STORE", "WITHDRAWN_LIST"} & self.stopped:
                true.add(UNSURE)
                why.add("RT17")
            elif source in self.withdrawn:
                true.add(REMOVED)
                why.add("RT17")
            elif (source, version) not in self.was_active or (source, version) in self.forgotten:
                true.add(REMOVED)
                why.add("RT13")
            elif self._held(reference) is None:
                true.add(UNSURE)
                why |= {"RT10", "RT26"}
            if unsure:
                true.add(UNSURE)
            else:
                by_id = decided.get((source, name), False) if decided else self.permitted(person, source)
                by_class = decided.get((None, name), False) if decided else self.permitted(person, name)
                if not self.permitted(person, "SEARCH"):
                    true.add(GONE)
                    why |= {"RT12", "RT38"}
                if not (by_id and by_class):
                    true.add(GONE)
                    why |= {"RT12", "RT38"} | ({"RT19"} if by_id != by_class or {(source, name), (None, name)} & bound else set())
            reasons.append(true)
        return reasons, why, life

    def _short(self, references: list[dict[str, Any]], calls: list[dict[str, Any]]) -> bool:
        """Whether the question of the last check leaves out a row that it needs or has one twice (RT38)."""
        asked = [[(row.get("source"), row["class"]) for row in call["rows"]] for call in calls]
        needed = {item["sourceId"] for item in references if item["sourceId"] in self.accepted and item["sourceId"] not in self.withdrawn}
        due = {(source, self.class_of(source)) for source in needed} | {(None, self.class_of(source)) for source in needed}
        return any(len(set(rows)) != len(rows) for rows in asked) or not due <= {row for rows in asked for row in rows}

    def _calls(self, step: dict[str, Any], references: list[dict[str, Any]], calls: list[dict[str, Any]], handed: int) -> tuple[dict[tuple[Any, str], bool], int | None, set[str]]:
        """The one question of the last check (RT38): its rows, its reply, and how long the yes lives (RT37)."""
        call = calls[0]
        rows = [(row.get("source"), row["class"]) for row in call["rows"]]
        known = {item["sourceId"] for item in references}
        needed = {item for item in known if item not in self.withdrawn and item in self.accepted}
        by_id = {source for source, _ in rows if source is not None}
        if len(calls) != 1 or call["route"] != ROUTE or len(set(rows)) != len(rows) or not needed <= by_id <= known:
            self.broke("RT38")
        if len(by_id) > MOST_ROWS or {name for source, name in rows if source is None} != {self.class_of(source) for source in by_id}:
            self.broke("RT38")
        if any(source is not None and name != self.class_of(source) for source, name in rows):
            self.broke("RT19")
        if any(item["reply"] is None for item in calls) or "PERMISSION" in self.stopped:
            self._reply(step, call, False)
            return {}, None, {"RT38"}
        decided: dict[tuple[Any, str], bool] = {}
        short = self._short(references, calls)
        for item in calls:
            told, why = self._reply(step, item, short)
            if told is None:
                return {}, None, why
            decided.update(told)
        life = min(item["reply"]["expiresAt"] - item["reply"]["evaluatedAt"] for item in calls)
        if any(item["reply"]["evaluatedAt"] < step["at"] for item in calls):
            return {}, None, {"RT38"}
        if any(item["reply"]["evaluatedAt"] > handed for item in calls):
            raise Unusable("a decision is younger than the reply that rests on it")
        if min(item["reply"]["expiresAt"] for item in calls) <= handed:
            return {}, None, {"RT37", "RT38"}
        if life < 1000:
            return {}, None, {"RT37"}
        return decided, life, set()

    def _records(self, step: dict[str, Any], references: list[dict[str, Any]], reasons: list[set[str]], handed: int) -> None:
        calls = step.get("calls", [])
        short = self._short(references, calls)
        replies = [call["reply"] for call in calls if call["reply"] is not None and self._reply(step, call, short)[0] is not None]
        told: dict[str, set[str]] = {}
        counts: dict[str, int] = {}
        untrue = False
        for record in step["records"]:
            self.rules |= judge_document("withheld-evidence", record)
            value = record.get("randomValue")
            if isinstance(value, str):
                if value in self.random_values:
                    self.broke("RT31")
                self.random_values.add(value)
                self.waiting_records[value] = canonical(record)
            facts = {"organizationId": self.organization, "operationId": step["operation"], "stage": "LAST_CHECK", "producer": self.checks}
            if any(record.get(name) != fact for name, fact in facts.items()) or not moment(step["at"]) <= str(record.get("time")) <= moment(handed):
                self.broke("RT06")
            if "calls" in step and record.get("decisionId") != (replies[0]["decisionId"] if replies else None):
                self.broke("RT06")
            digests = record.get("sourceDigests") if isinstance(record.get("sourceDigests"), list) else []
            reason = str(record.get("reason"))
            told.setdefault(reason, set()).update(map(str, digests))
            true = [index for index, item in enumerate(reasons) if reason in item]
            named = [index for index in true if references[index]["documentVersion"] in digests]
            if not named or {references[index]["documentVersion"] for index in named} != set(map(str, digests)):
                self.broke("RT26")
                untrue = True
            elif not whole(record.get("count")) or not len(digests) <= record["count"] <= len(named):
                self.broke("RT06")
            else:
                counts[reason] = counts.get(reason, 0) + record["count"]
        withheld: dict[tuple[Any, ...], set[str]] = {}
        for item, true_ones in zip(references, reasons):
            if true_ones:
                withheld.setdefault(place(item), set()).update(true_ones)
        left_out = any(key[1] not in versions for key in withheld for versions in [set().union(*told.values())])
        if not untrue:  # each is named and counted for its reason; one with two reasons for either of them
            left_out = left_out or sum(counts.values()) < len(withheld)
            for reason in (GONE, UNSURE, REMOVED):
                alone = [key for key, item in withheld.items() if item == {reason}]
                left_out = left_out or counts.get(reason, 0) < len(alone) or any(key[1] not in told.get(reason, set()) for key in alone)
        if left_out:
            self.broke("RT32" if "EVIDENCE_STORE" in self.stopped and not step["records"] else "RT06")

    def do_record_accepted(self, step: dict[str, Any]) -> None:
        if "EVIDENCE_STORE" in self.stopped:
            raise Unusable("a part that is stopped has replied")
        if self.waiting_records.pop(str(step["record"].get("randomValue")), None) != canonical(step["record"]):
            self.broke("RT32")

    def do_outbox(self, step: dict[str, Any]) -> None:
        if sorted(step["holds"]) != sorted(self.waiting_records):
            self.broke("RT32")

    # The delivery.

    def do_model(self, step: dict[str, Any]) -> None:
        """What the model was given, and what its answer names (RT24)."""
        operation, search = step["operation"], self.searches.get(step["operation"])
        if search is None or search["said"] != "MATCHES" or operation in self.asked or operation in self.ended:
            raise Unusable("the model is asked without a search that found something, or after the last check or the end")
        if not set(step["names"] or []) <= set(step["given"]) <= set(self.passages):
            raise Unusable("the answer names a passage that was not given, or one is not listed")
        told = {name: None if step[name] is None else [self.passages[item]["reference"] for item in step[name]] for name in ("given", "names")}
        found = [item["reference"] for item in search["step"]["answer"]["passages"]]
        if canonical(found[:len(told["given"])]) != canonical(told["given"]):
            raise Unusable("what the model was given is not the beginning of what the search found")
        self.model[operation] = told

    def _named(self, operation: str, said: Any, checked: Any) -> bool:
        """Whether these references may end the operation: the named ones, or, if nothing is told of the model, only checked ones, each once."""
        if operation in self.model:
            return canonical(said) == canonical(self.model[operation]["names"])
        if not isinstance(said, list) or not isinstance(checked, list) or not said:
            return False
        ended = [canonical(item) for item in said]
        return len(set(ended)) == len(ended) and set(ended) <= {canonical(item) for item in checked}

    @staticmethod
    def _bound(check: dict[str, Any]) -> int:
        seconds = check["answer"].get("showForSeconds")
        return check["at"] + 1000 * (int(seconds) if whole(seconds) else 0)

    def do_send(self, step: dict[str, Any]) -> None:
        """No text without an ANSWERED of the last check, and none behind its bound (RT37)."""
        check, ended = self._known(step["operation"]), self.ended.get(step["operation"])
        if check is None:
            self.broke("RT37")
        elif check["answer"] is None or "ending" not in check["answer"]:
            self.broke("RT37", "RT35")
        elif check["answer"]["ending"] == WITHHELD:
            self.broke("RT37", *(set() if check["evidence"] else {"RT32"}))
        elif check["answer"]["ending"] != "ANSWERED":
            self.broke("RT37", *({"RT14"} if check["answer"].get("reason") == "PASSAGE_SUPERSEDED" else set()))
        elif self.at > self._bound(check):
            self.broke("RT37")
        if ended is not None and ended.get("ending") != "ANSWERED":
            self.broke("RT37")
        if not self.model.get(step["operation"], {"names": True})["names"]:
            self.broke("RT24")

    def do_stored(self, step: dict[str, Any]) -> None:
        check = self.checked.get(step["operation"])
        if step["places"] and check and isinstance(check["answer"], dict) and check["answer"].get("ending") == "ANSWERED" and self.at > self._bound(check):
            self.broke("RT37")

    def do_end(self, step: dict[str, Any]) -> None:
        operation, ending = step["operation"], step["ending"]
        self.rules |= judge_document("answer-ending", ending)
        said, reason = ending.get("ending"), ending.get("reason")
        check, search = self._known(operation), self.searches.get(operation)
        silent = check is not None and (check["answer"] is None or "ending" not in check["answer"])
        if operation in self.ended and canonical(self.ended[operation]) != canonical(ending):
            self.broke("RT35" if silent else "RT34")
        self.ended.setdefault(operation, ending)
        self.ended_at.setdefault(operation, self.at)
        told = self.model.get(operation)
        if told is not None and reason in ("MODEL_UNAVAILABLE", "BUDGET_EXHAUSTED") or search is not None and search["said"] == "REQUEST_INVALID":
            self.broke("RT24")
        if (told is None or told["names"]) and (reason == "ANSWER_SOURCES_UNREADABLE" or reason == "NO_MATCH" and search is not None and search["said"] == "MATCHES"):
            self.broke("RT24")
        if told is not None and not told["names"]:
            if (said, reason) != ("NOT_ANSWERED", "ANSWER_SOURCES_UNREADABLE" if told["names"] is None else "NO_MATCH"):
                self.broke("RT24")
        elif check is None:
            if search is None:
                raise Unusable("an operation ends that never began")
            if search["said"] != "MATCHES":
                if (said, reason) != ("NOT_ANSWERED", search["said"]):
                    self.broke("RT24")
            elif said == "ANSWERED":
                self.broke("RT38")
            elif said == WITHHELD:
                self.broke("RT35", *({"RT24"} if told is not None else set()))
            elif reason not in ("MODEL_UNAVAILABLE", "BUDGET_EXHAUSTED"):
                self.broke("RT24")
        elif silent:
            if (said, reason) != ("NOT_ANSWERED", "LAST_CHECK_UNAVAILABLE"):
                self.broke("RT35")
        elif said == "ANSWERED":
            handed, left = check["answer"], (self._bound(check) - self.at) // 1000
            if handed["ending"] != "ANSWERED":
                self.broke("RT34" if handed["ending"] == WITHHELD else "RT14")
            else:
                if not self._named(operation, ending.get("references"), handed.get("references")):
                    self.broke("RT24")
                if left < 1 or ending.get("showForSeconds") != left:
                    self.broke("RT37")
        elif check["answer"]["ending"] == "ANSWERED":
            if reason != "LAST_CHECK_UNAVAILABLE" or self.at <= self._bound(check) - 1000:
                self.broke("RT37")
        elif (said, reason) != (check["answer"]["ending"], check["answer"].get("reason")):
            self.broke("RT34" if check["answer"]["ending"] == WITHHELD else "RT14")


def judge_sequence(sequence: dict[str, Any]) -> set[str]:
    """Every rule that a sequence breaks."""
    return World(sequence).run(sequence["steps"])


def take(raw: bytes) -> list[dict[str, Any]]:
    """The vectors of a file that has its form."""
    try:
        value = read(raw)
        wrong = faults({"$ref": "#/$defs/file"}, value, FILE_FORM)
    except (ValueError, RecursionError) as exc:
        raise Unusable(f"no closed JSON: {exc}") from exc
    if wrong:
        raise Unusable("no file of vectors, at " + "; ".join("/".join(map(str, at)) + " " + kind + (" " + name if name else "") for at, kind, name in wrong[:5]))
    vectors = value.get("documents", []) + value.get("sequences", [])
    if not vectors:
        raise Unusable("the file holds no vector")
    if len({item["id"] for item in vectors}) != len(vectors):
        raise Unusable("two vectors have one id")
    for item in vectors:
        if "also" in item and (item["also"] != sorted(item["also"]) or item["rule"] in item["also"]):
            raise Unusable(f"{item['id']}: also is not in ascending order or names the vector's own rule")
    return vectors


def judge(vector: dict[str, Any]) -> set[str]:
    if "steps" in vector:
        return judge_sequence(vector)
    if vector["form"] in ("citation", "word-count") and faults({"$ref": "#/$defs/" + vector["form"]}, vector["value"], FILE_FORM):
        raise Unusable("the value has not the form " + vector["form"])
    return judge_document(vector["form"], vector["value"], vector.get("given"))


def main(arguments: list[str]) -> int:
    every = arguments[:1] == ["--all"]
    if len(arguments) != 1 + every or arguments[-1].startswith("-"):
        print(__doc__, file=sys.stderr)
        return 2
    try:
        vectors = take(Path(arguments[-1]).read_bytes())
        found = []
        for vector in vectors:
            try:
                found.append(judge(vector))
            except Unusable as exc:
                raise Unusable(f"{vector['id']}: {exc}") from exc
    except (OSError, Unusable) as exc:
        print(f"nothing was judged: {exc}", file=sys.stderr)
        return 3
    differ, beside, lacking, beyond = [], 0, set(), set()
    for vector, rules in zip(vectors, found):
        right = not rules if vector["good"] else vector["rule"] in rules
        beside += len(rules - {vector["rule"]}) if right else 0
        if not vector["good"]:
            lacking |= set(vector.get("also", [])) - rules
            beyond |= rules - {vector["rule"], *vector.get("also", [])}
        if not right:
            differ.append(vector["rule"])
        if every or not right:
            print("right" if right else "WRONG", vector["id"], vector["rule"], "good" if vector["good"] else "bad", "found:", " ".join(sorted(rules)) or "nothing")
    good = sum(vector["good"] for vector in vectors)
    print(json.dumps({"vectors": len(vectors), "good": good, "bad": len(vectors) - good, "differ": sorted(differ), "furtherRules": beside, "alsoNotFound": sorted(lacking), "beyondAlso": sorted(beyond)}))
    return 1 if differ else 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
