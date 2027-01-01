"""The protocol pairs: page, tables, wire traces. Standard library only; reads files, opens nothing."""

from __future__ import annotations

import ast
import contextlib
import copy
import hashlib
import importlib.util
import io
import json
import re
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from types import ModuleType
from typing import Any, Iterator

ROOT = Path(__file__).resolve().parents[2]
CHECKER = ROOT / "scripts/check_traces.py"
FIXTURES = ROOT / "tests/fixtures/protocol-pairs"
PAGE = ROOT / "docs/protocol-pairs.md"
TABLES = ROOT / "docs/pairs"
# None of these files is in the release manifest, so their bytes are held here. outside-traces.json is by a second
# author, who wrote it from the page, the tables and the form and had not seen the checker. All others are by the
# checker's writer.
PINNED = {
    "FORM.md": "48f6f1fec54606b7a541a4042806e9e399554a05bd9dd7177d551ba578ded792",
    "golden-traces.json": "0a857b3b9225c63990ee13ad33c92a147098d745241365921fa16d634d82ed25",
    "own-right-1.json": "5099cae4ab60f60371b7f1bbeddde2862248768806bda05ddee0e5413c0757bf",
    "own-right-2.json": "0c05b821aa91372b4cd0ff3f884c97a05acee403da09f080ddb6516d421139dd",
    "own-wrong.json": "ba54698c8c35af75b0450788a19801e8e4bef789e1a7c4312b81a9a98bfd9090",
    "outside-traces.json": "aaf18b38785d1fe5e1040fcac77c58f7ca55cc77be3f6b129c1ba33a56fe9d14",
    "trace.schema.json": "63504b8749fe910494bc5e5df31250d7e25034367f17100b2a666828ed9f38d0",
}
COUNTS = {"golden-traces": 145, "own-right-1": 150, "own-right-2": 191,
          "own-wrong": 415, "outside-traces": 138}
# the pairs add no schema and no API, so none of their files stands in the contract index
OWN = tuple(path.relative_to(ROOT).as_posix() for path in (PAGE, TABLES, FIXTURES, CHECKER))
ROWS = {"N": 47, "O": 62, "A": 57}
RULES = ["W%02d" % n for n in range(1, 43)]
IMPORTS = {"__future__", "email.utils", "hashlib", "json", "pathlib", "re", "sys", "urllib.parse"}  # the checker's
# the wrong traces whose fault the form shows too: it has no number for a fifth attempt and wants a word for a refusal
NO_FORM = {"N fifth attempt", *("%d with %d as no word" % (s, c) for s in (401, 403) for c in (-32002, -32004))}


# a small fixed sample: every eighth right trace, and the ones that were written for odd messages of the far side
SAMPLE = (("golden-traces", slice(0, None, 8)), ("own-right-1", slice(0, None, 8)), ("own-right-2", slice(0, 184, 8)),
          ("own-right-2", slice(184, None)))
BENT = 8759
GONE = object()
# odd texts for each header that the checker reads and for the id of an event, on the same sample
READ = ("Retry-After", "Date", "Content-Type", "MCP-Session-Id", "WWW-Authenticate")
ODD = ("", "1.5", "\u00b2", "\u0663", "\ud800", "[", "9" * 300, "Wed, 21 Oct 2026 07:28:00 +" + "9" * 99,
       "Wed, 21 Oct 2026 07:28:00 +9999", "Fri, 31 Dec 9999 23:59:59 -2300", "Wed, 99 Oct 2026 27:28:00 GMT")
DAY = "Fri, 25 Dec 2026 10:00:00 GMT"
ODDS = 8479
TRIED = 60


def load_json(path: Path) -> Any:
    return json.loads(path.read_text(encoding="utf-8"))


def load_checker() -> ModuleType:
    spec = importlib.util.spec_from_file_location("check_traces", CHECKER)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def order(trace: dict[str, Any]) -> list[str]:
    """The form: after the body of an answer only its end, after its end nothing."""
    found, last = [], {}
    for step in trace["steps"]:
        if step["kind"] in ("status", "body", "event", "comment", "end"):
            before = last.get(step["http"])
            if before == "end" or before == "body" and step["kind"] != "end":
                found.append("%s: %s after %s" % (step["http"], step["kind"], before))
            last[step["http"]] = step["kind"]
    return found


def joints(trace: dict[str, Any], letter: str) -> list[str]:
    """What the form asks of a trace and a schema cannot say."""
    found, steps, sent = order(trace), trace["steps"], set()
    calls = [call["call"] for call in trace["calls"]]
    if (trace["kind"] == "CALL") != bool(calls) or (trace["kind"] == "CALL") != (trace["expect"]["check"] is None):
        found.append("a call and a validation in one")
    if [end["call"] for end in trace["expect"]["calls"]] != calls or len(set(calls)) != len(calls):
        found.append("not one end for each call")
    if [step["t"] for step in steps] != sorted(step["t"] for step in steps):
        found.append("the times are not in order")
    for step in steps:
        if step["kind"] == "out":
            if step["http"] in sent:
                found.append(step["http"] + " twice")
            sent.add(step["http"])
            if step["headers"].get("Authorization", "Bearer CREDENTIAL") != "Bearer CREDENTIAL":
                found.append("something like a credential")
        elif "http" in step and step["http"] not in sent:
            found.append(step["http"] + " was not sent before")
        if step.get("call") is not None and step["call"] not in calls:
            found.append("a step of an unknown call")
    for url in [trace["given"]["url"], *(step["url"] for step in steps if step.get("url"))]:
        if not re.match(r"https?://[^/:]*\.test(?=[:/]|$)", url):
            found.append("a host that does not end in .test")
    for name in [*trace["reaches"], *(claim["row"] for claim in trace["expect"]["mustNotGoOut"])]:
        if name[0] not in ("W", letter):
            found.append(name + " belongs to another pair")
    if any(end["endsFrom"] > end["endsUntil"] for end in trace["expect"]["calls"]):
        found.append("endsFrom after endsUntil")
    return found


def places(box: Any, key: Any, path: str) -> Iterator[tuple[Any, Any, str]]:
    yield box, key, path
    value = box[key]
    for k in list(value) if isinstance(value, dict) else range(len(value)) if isinstance(value, list) else ():
        yield from places(value, k, "%s/%s" % (path, k))


def bent(trace: dict[str, Any]) -> Iterator[tuple[str, dict[str, Any]]]:
    """The trace with one member of one incoming message as null, 7, true, "x", [] or {}, or left out."""
    for at, step in enumerate(trace["steps"]):
        if step["kind"] not in ("body", "event") or not step["content"] or step["content"]["form"] != "JSON":
            continue
        for box, key, path in list(places(step["content"], "json", "")):
            old = box[key]
            for new in (None, 7, True, "x", [], {}):
                if type(new) is not type(old) or new != old:
                    box[key] = new
                    yield "step %d %s = %r" % (at, path or "/", new), trace
            box[key] = old
            if path:
                whole = copy.copy(box)
                del box[key]
                yield "step %d without %s" % (at, path), trace
                box.clear()
                box.update(whole) if isinstance(box, dict) else box.extend(whole)


def odds(trace: dict[str, Any]) -> Iterator[tuple[str, dict[str, Any]]]:
    """The trace with one odd header, a Retry-After that is a date beside an odd Date, or an odd id or retry."""
    for at, step in enumerate(trace["steps"]):
        if step["kind"] == "status":
            old = step["headers"]
            for text in ODD:
                for new in (*({name: text} for name in READ), {"Retry-After": DAY, "Date": text}):
                    step["headers"] = {k: v for k, v in old.items() if k not in new} | new
                    yield "step %d %a" % (at, new), trace
            step["headers"] = old
        elif step["kind"] == "event":
            for name, values in (("id", ODD), ("retry", (0, 10 ** 30))):
                old = step[name]
                for value in values:
                    step[name] = value
                    yield "step %d %s %a" % (at, name, value), trace
                step[name] = old


def tried(right: dict[str, list[dict[str, Any]]]) -> Iterator[tuple[str, dict[str, Any], str]]:
    """Traces in which our reply gets no connection, and the word for each. They are made out of three records."""
    def found(name: str, number: str) -> dict[str, Any]:
        return copy.deepcopy(next(t for t in right[name] if t["id"] == number))

    def with_try(trace: dict[str, Any], at: int, t: int, attempt: int | None, why: str) -> dict[str, Any]:
        step = {"attempt": attempt, "call": "c1", "kind": "noconnect", "t": t, "url": trace["given"]["url"], "why": why}
        return {**trace, "steps": trace["steps"][:at] + [step] + trace["steps"][at:]}

    # a ping on the stream of our reply, which ends; the call's own stream waits for its GET, or is lost
    for last, reason, since in (("e1", "DEADLINE_EXCEEDED", 1050), (None, "CONNECTION_LOST", 60)):
        trace = found("own-right-2", "T187")
        trace["steps"][8]["id"] = last
        trace["steps"][13:] = [{"how": "BROKEN", "http": "h3", "kind": "end", "t": 60}]
        trace["calls"][0]["deadline"] = 1050
        trace["expect"]["calls"][0].update(state="OUTCOME_UNKNOWN", reason=reason, remoteExecution="POSSIBLE",
                                           output=None, endsFrom=since, endsUntil=2050)
        for at, t in ((12, 44), (12, 50), (13, 50), (13, 60), (14, 60), (14, 1044), (14, 1045)):
            for why in ("NO_CONNECTION", "CERTIFICATE", "ADDRESS_NOT_ALLOWED"):
                yield "%s, %d, %s" % (reason, t, why), with_try(trace, at, t, 1, why), "OK" if t < 1045 else "FAULT"
    # the same after a loss, with a cancel: the try is that of the CANCEL or of the reply, and the CANCEL goes out
    trace["steps"][14:] = [{"call": "c1", "kind": "ask", "t": 100, "what": "CANCEL"},
                           {**trace["steps"][9], "http": "h5", "t": 1040, "body": {
                               "jsonrpc": "2.0", "method": "notifications/cancelled", "params": {"requestId": "r1"}}}]
    trace["expect"]["calls"][0].update(remoteCancel="NO_ANSWER", endsFrom=1040)
    for t, word in ((100, "OK"), (1030, "OK")):
        yield "with a cancel, %d" % t, with_try(trace, 15, t, 1, "NO_CONNECTION"), word
    # a ping before RUNNING, whose stream ends: after 11 a step of the handshake can go out too
    trace = found("own-right-2", "T181")
    trace["steps"][11:13] = []
    trace["steps"].insert(7, {"how": "CLOSED", "http": "h2", "kind": "end", "t": 10})
    for at, t, attempt, word in ((8, 10, None, "OK"), (9, 11, None, "OK"), (10, 12, None, "OK"),
                                 (11, 29, None, "OK"), (12, 30, None, "OK"), (12, 1010, 1, "OK"),
                                 (12, 1011, 1, "FAULT")):
        yield "before RUNNING, %d" % t, with_try(trace, at, t, attempt, "NO_CONNECTION"), word
    # two pings, with one id or with two: one reply gets no connection, the other one goes out
    for second, out in ((1, 10), (2, 10), (2, 11)):
        trace = found("golden-traces", "T120")
        trace["steps"][9]["content"]["json"]["id"] = trace["steps"][11]["body"]["id"] = second
        del trace["steps"][out]
        for at, t in ((9, 41), (10, 42), (10, 51)):
            word = "OK" if (out, t) != (11, 41) else "FAULT"
            yield "two pings, %d %d %d" % (second, out, t), with_try(trace, at, t, 1, "NO_CONNECTION"), word


class ProtocolPairTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.checker = load_checker()
        cls.tables = cls.checker.Tables(TABLES)
        cls.schema = load_json(FIXTURES / "trace.schema.json")
        cls.files = {name: load_json(FIXTURES / (name + ".json")) for name in COUNTS}
        cls.right = {name: cls.files[name]["traces"] for name in COUNTS if name != "own-wrong"}
        cls.wrong = cls.files["own-wrong"]["traces"]

    def judge(self, trace: dict[str, Any]) -> tuple[str, str | None, str | None, set[str]]:
        return self.checker.judge(copy.deepcopy(trace), self.tables)

    def command(self, tables: Path, file: Path) -> subprocess.CompletedProcess[str]:
        return subprocess.run([sys.executable, "-I", "-B", str(CHECKER), "--tables", str(tables), "--form",
                               str(FIXTURES / "trace.schema.json"), str(file), "--rows"],
                              capture_output=True, text=True, timeout=120, check=False)

    def found(self, name: str, number: str) -> dict[str, Any]:
        return copy.deepcopy(next(t for t in self.right[name] if t["id"] == number))

    def test_inventory_counts_and_custody(self) -> None:
        self.assertEqual({p.name for p in FIXTURES.iterdir()}, set(PINNED))
        self.assertEqual(sum(name.startswith("test_") for name in dir(type(self))), 19)  # a lost test is seen here
        for name, digest in PINNED.items():
            self.assertEqual(hashlib.sha256((FIXTURES / name).read_bytes()).hexdigest(), digest, name)
        self.assertEqual({name: len(self.files[name]["traces"]) for name in COUNTS}, COUNTS)
        mine = [traces for name, traces in self.right.items() if name != "outside-traces"]
        for names in ([t["text"] for traces in mine for t in traces],
                      [w["trace"]["text"] for w in self.wrong]):
            self.assertEqual(len(names), len(set(names)))

    def test_traces_have_the_form(self) -> None:
        for name, traces in self.right.items():
            self.assertTrue(self.checker.fits(self.files[name], self.schema, self.schema), name)
            self.assertEqual(len({t["id"] for t in traces}), len(traces))
            for trace in traces:
                with self.subTest(file=name, id=trace["id"]):
                    self.assertEqual(joints(trace, self.checker.PAIRS[trace["pair"]]), [])
        form = self.schema["$defs"]["trace"]
        for wrong in self.wrong:
            with self.subTest(wrong=wrong["trace"]["text"]):
                fits = self.checker.fits(wrong["trace"], form, self.schema)
                self.assertEqual(fits, wrong["trace"]["text"] not in NO_FORM)
                self.assertEqual(order(wrong["trace"]), [])

    def test_every_right_trace_is_right(self) -> None:
        for name, traces in self.right.items():
            for trace in traces:
                with self.subTest(file=name, id=trace["id"]):
                    word, rule, text, used = self.judge(trace)
                    self.assertEqual((word, rule, text), ("OK", None, None))
                    if name != "outside-traces":  # there "reaches" is the other author's own count, not the checker's
                        self.assertEqual(sorted(used) or ["W02"], trace["reaches"])

    def test_every_wrong_trace_is_refused_by_the_rule_that_it_names(self) -> None:
        for wrong in self.wrong:
            with self.subTest(wrong=wrong["trace"]["text"]):
                self.assertEqual(self.judge(wrong["trace"])[:2], ("FAULT", wrong["named"]))

    def test_no_message_of_the_far_side_stops_the_checker(self) -> None:
        count = 0
        for name, part in SAMPLE:
            for trace in self.right[name][part]:
                for what, other in bent(copy.deepcopy(trace)):
                    count += 1
                    try:
                        said = self.checker.judge(other, self.tables)[2] or ""
                    except Exception as error:  # noqa: BLE001 - whatever stops it is what the test looks for
                        said = "cannot read it: %r" % error
                    if "cannot read it" in said:
                        self.fail("%s %s, %s: %s" % (name, trace["id"], what, said))
        self.assertEqual(count, BENT)  # a sample that is empty shows nothing

    def test_no_header_and_no_event_stops_the_checker(self) -> None:
        count = 0
        for name, part in SAMPLE:
            for trace in self.right[name][part]:
                for what, other in odds(copy.deepcopy(trace)):
                    count += 1
                    try:
                        said = self.checker.judge(other, self.tables)[2] or ""
                    except Exception as error:  # noqa: BLE001 - whatever stops it is what the test looks for
                        said = "cannot read it: %r" % error
                    if "cannot read it" in said:
                        self.fail("%s %s, %s: %s" % (name, trace["id"], what, said))
        self.assertEqual(count, ODDS)

    def test_a_reply_without_a_connection_is_known_as_one(self) -> None:
        count = 0
        for what, trace, word in tried(self.right):
            count += 1
            with self.subTest(what=what):
                self.assertTrue(self.checker.fits(trace, self.schema["$defs"]["trace"], self.schema))
                self.assertEqual(self.judge(trace)[0], word)
        self.assertEqual(count, TRIED)

    def test_a_time_that_neither_retry_gives_is_refused(self) -> None:
        trace = copy.deepcopy(next(t for t in self.right["own-right-2"] if t["id"] == "T176"))
        self.assertEqual((trace["steps"][11]["method"], trace["steps"][11]["t"]), ("GET", 2046))
        trace["steps"][11]["t"] = 2047
        self.assertEqual(self.judge(trace)[:2], ("FAULT", "W27"))

    def test_no_right_trace_passes_with_another_end(self) -> None:
        for name, traces in self.right.items():
            for trace in traces:
                other = copy.deepcopy(trace)
                for end in other["expect"]["calls"]:
                    end["state"] = "FAILED" if end["state"] != "FAILED" else "SUCCEEDED"
                if other["expect"]["check"] is not None:
                    good = other["expect"]["check"]["reason"] is None
                    other["expect"]["check"].update(result="INCOMPATIBLE" if good else "VERIFIED",
                                                    reason="SCHEMA_MISMATCH" if good else None, lostSemantics=[])
                with self.subTest(file=name, id=trace["id"]):
                    self.assertEqual(self.judge(other)[0], "FAULT")

    def test_golden_traces_use_every_row(self) -> None:
        self.assertEqual({k: sum(i[0] == k for i in self.tables.rows) for k in ROWS}, ROWS)
        used: set[str] = set()
        for trace in self.right["golden-traces"]:
            used |= self.judge(trace)[3]
        self.assertEqual(sorted(set(self.tables.rows) - used), [])

    def test_outside_traces_use_every_row(self) -> None:
        used: set[str] = set()
        for trace in self.right["outside-traces"]:
            used |= self.judge(trace)[3]
        self.assertEqual(sorted(set(self.tables.rows) - used), [])

    def test_every_rule_has_a_wrong_trace_or_a_reason(self) -> None:
        without = self.files["own-wrong"]["noRecord"]
        self.assertEqual(sorted({w["meant"] for w in self.wrong if w["meant"][0] == "W"} | set(without)), RULES)
        self.assertFalse({w["meant"] for w in self.wrong} & set(without))

    def test_the_page_has_each_rule_once_and_the_tables_name_no_other(self) -> None:
        text = PAGE.read_text(encoding="utf-8")
        self.assertEqual(re.findall(r"^- (W[0-9]{2})\. ", text, re.MULTILINE), RULES)
        api = (ROOT / "docs/protocol-api.md").read_text(encoding="utf-8")
        known = {*RULES, *re.findall(r"^- (P[0-9]{2})\. ", api, re.MULTILINE)}
        for name, row in self.tables.rows.items():
            with self.subTest(row=name):
                self.assertLessEqual(set(re.findall(r"\b[WP][0-9]{2}\b", json.dumps(row))), known)

    def test_a_changed_byte_of_a_table_is_refused(self) -> None:
        for path in sorted(TABLES.iterdir()):
            with self.subTest(table=path.name), tempfile.TemporaryDirectory(prefix="pairs-") as folder:
                for other in TABLES.iterdir():
                    (Path(folder) / other.name).write_bytes(other.read_bytes())
                self.assertEqual(self.command(Path(folder), FIXTURES / "golden-traces.json").returncode, 0)
                (Path(folder) / path.name).write_bytes(path.read_bytes() + b"\n")  # the same JSON
                with self.assertRaises(ValueError):
                    self.checker.Tables(folder)
                self.assertEqual(self.command(Path(folder), FIXTURES / "golden-traces.json").returncode, 3)

    def test_command_takes_the_right_files_and_refuses_a_wrong_trace(self) -> None:
        for name, traces in self.right.items():
            result = self.command(TABLES, FIXTURES / (name + ".json"))
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertIn("traces %d: OK %d, FAULT 0, UNJUDGED 0\n" % (len(traces), len(traces)), result.stdout)
        with tempfile.TemporaryDirectory(prefix="pairs-") as folder:
            file = Path(folder) / "one.json"
            file.write_text(json.dumps({"traces": [self.wrong[0]["trace"]], "notReached": []}), encoding="ascii")
            result = self.command(TABLES, file)
            self.assertEqual(result.returncode, 1)
            self.assertIn("traces 1: OK 0, FAULT 1, UNJUDGED 0\n", result.stdout)

    def test_a_file_that_would_go_by_unread_is_never_a_pass(self) -> None:
        call, check = self.found("golden-traces", "T005"), self.found("golden-traces", "T009")
        health, wrong, end = self.found("own-right-1", "T109"), self.wrong[0]["trace"], call["expect"]["calls"][0]
        good, bad, steps = json.dumps(call), json.dumps(wrong), call["steps"]
        answer = next(n for n, s in enumerate(steps) if s["kind"] == "status")
        two = self.found("own-right-1", "T079")
        event = {"content": {"form": "JSON", "json": steps[answer + 1]["content"]["json"]}, "id": None, "kind": "event",
                 "http": steps[answer]["http"], "retry": None, "t": steps[answer]["t"]}
        comment = {"http": steps[answer]["http"], "kind": "comment", "t": steps[answer]["t"]}

        def heads(at: int, **more: str) -> list[dict[str, Any]]:
            more = {k.replace("_", "-"): v for k, v in more.items()}
            return [dict(s, headers=s["headers"] | more) if n == at else s for n, s in enumerate(steps)]

        def one(trace: dict[str, Any], **new: Any) -> str:
            return json.dumps({"traces": [dict(trace, **new)], "notReached": []})

        cases = {
            "nothing": "{}", "no-trace": '{"traces": [], "notReached": []}', "null": "null", "a-list": "[%s]" % good,
            "no-json": "{", "no-bytes": "", "not-a-list": '{"traces": {}, "notReached": []}',
            "one-member": '{"traces": [%s]}' % good, "deep": '{"traces": %s}' % ("[" * 100000 + "]" * 100000),
            "name-beside": '{"traces": [%s], "Traces": [%s], "notReached": []}' % (good, bad),
            "list-twice": '{"traces": [%s], "traces": [%s], "notReached": []}' % (bad, good),
            "id-twice": '{"traces": [%s, %s], "notReached": []}' % (good, good),
            "not-a-trace": '{"traces": [null], "notReached": []}', "not-a-number": one(call, text=float("nan")),
            "not-ascii": one(call).replace('"text": "', '"text": "\u00e9', 1),
            **{"without-" + key: json.dumps({"traces": [{k: v for k, v in call.items() if k != key}],
                                             "notReached": []}) for key in call},
            "unknown-member": one(call, x=1), "unknown-pair": one(call, pair="x"), "empty-id": one(call, id=""),
            "member-of-a-step": one(call, steps=[dict(s, x=1) for s in steps]),
            "no-end": one(call, expect=dict(call["expect"], calls=[])),
            "end-of-another-call": one(call, expect=dict(call["expect"], calls=[dict(end, call="c2")])),
            "a-second-call-without-an-end": one(call, calls=call["calls"] + [dict(call["calls"][0], call="c2")]),
            "one-call-twice": one(call, calls=call["calls"] * 2, expect=dict(call["expect"], calls=[end, end])),
            "a-call-with-a-check": one(call, expect=dict(call["expect"], check=check["expect"]["check"])),
            "a-validation-with-a-call": one(check, calls=call["calls"], expect=dict(check["expect"], calls=[end])),
            "a-call-that-says-validation": one(call, kind="VALIDATION"),
            "not-reached-without-a-reason": one(call)[:-2] + '{"id": "W11"}]}',
            "a-body-twice": one(call, steps=[*steps[:answer + 1], steps[answer + 1], *steps[answer + 1:]]),
            "a-body-after-an-event": one(call, steps=[*steps[:answer + 1], event, *steps[answer + 1:]]),
            "a-body-after-a-comment": one(call, steps=[*steps[:answer + 1], comment, *steps[answer + 1:]]),
            "a-header-twice": one(call, steps=heads(answer - 1, authorization="Bearer ANOTHER")),
            "a-header-of-the-answer-twice": one(call, steps=heads(answer, content_type="text/html")),
            "a-header-that-no-rule-reads-twice": one(call, steps=heads(answer, X_Other="a", x_other="a")),
            "ends-in-another-order": one(two, expect=dict(two["expect"], calls=two["expect"]["calls"][::-1])),
            "a-validation-without-a-check": one(check, expect=dict(check["expect"], check=None)),
            "health-of-a-call": one(call, given=dict(call["given"], health="GOOD")),
            "a-health-check-without-health": one(health, given=dict(health["given"], health=None)),
            "a-time-that-goes-back": one(call, steps=[dict(steps[0], t=steps[1]["t"] + 1), *steps[1:]]),
            "sent-twice": one(call, steps=[*steps[:answer], steps[answer - 1], *steps[answer:]]),
            "a-second-status": one(call, steps=[*steps[:answer], steps[answer], *steps[answer:]]),
            "no-status": one(call, steps=steps[:answer] + steps[answer + 1:]),
            "an-answer-to-nothing": one(call, steps=[dict(s, http="h9") if n == answer else s
                                                     for n, s in enumerate(steps)]),
            "an-answer-and-no-first-byte": one(call, steps=[*steps[:answer + 1], {
                "how": "BROKEN_BEFORE_FIRST_BYTE", "http": steps[answer]["http"], "kind": "end",
                "t": steps[answer]["t"]}]),
        }
        self.assertEqual((steps[answer - 1]["kind"], steps[answer + 1]["kind"]), ("out", "body"))
        argv = [str(CHECKER), "--tables", str(TABLES), "--form", str(FIXTURES / "trace.schema.json")]
        with tempfile.TemporaryDirectory(prefix="pairs-") as folder:
            file = Path(folder) / "one.json"
            self.assertEqual(len(two["calls"]), 2)
            for trace in (call, check, health, two, dict(call, steps=heads(answer, X_Other="a"))):
                file.write_text(one(trace), encoding="utf-8")
                with contextlib.redirect_stdout(io.StringIO()):
                    self.assertEqual(self.checker.main([*argv, str(file)]), 0)
            for name, text in cases.items():
                file.write_text(text, encoding="utf-8")
                with self.subTest(file=name), contextlib.redirect_stdout(io.StringIO()) as said:
                    self.assertEqual(self.checker.main([*argv, str(file)]), 3)
                    self.assertTrue(said.getvalue().startswith("NOT_JUDGED one.json "), said.getvalue())
            file.write_text("{}", encoding="ascii")
            result = self.command(TABLES, file)
            self.assertEqual((result.returncode, result.stderr), (3, ""))
            other = Path(folder) / "trace.schema.json"
            other.write_bytes((FIXTURES / "trace.schema.json").read_bytes() + b"\n")  # the same JSON
            golden, none = str(FIXTURES / "golden-traces.json"), str(Path(folder) / "none")
            for name, args in {"another form": [*argv[:4], str(other), golden], "no form": [*argv[:4], none, golden],
                               "no tables": [*argv[:2], none, *argv[3:], golden], "no file": [*argv, none],
                               "a folder": [*argv, folder]}.items():
                with self.subTest(argv=name), contextlib.redirect_stdout(io.StringIO()) as said:
                    self.assertEqual(self.checker.main(args), 3)
                    self.assertTrue(said.getvalue().startswith("NOT_JUDGED "), said.getvalue())

    def test_what_no_gateway_can_start_from_or_send_is_refused(self) -> None:
        mcp, a2a, tried = (self.found("golden-traces", n) for n in ("T056", "T001", "T025"))
        step, reply = self.found("golden-traces", "T130"), self.found("golden-traces", "T143")
        card = self.found("golden-traces", "T009")
        card["steps"][1:] = [{"attempt": None, "call": None, "kind": "noconnect", "t": 5, "why": "NO_CONNECTION",
                              "url": card["steps"][1]["url"]}]
        card["expect"]["check"]["reason"] = "ENDPOINT_UNREACHABLE"

        def manifest(trace: dict[str, Any], *more: dict[str, Any]) -> dict[str, Any]:
            first = trace["given"]["capabilities"][0]
            return dict(trace, given=dict(trace["given"], capabilities=[first, *(dict(first, **m) for m in more)]))

        def at(trace: dict[str, Any], kind: str, url: str) -> dict[str, Any]:
            return dict(trace, steps=[dict(s, url=url) if s["kind"] == kind else s for s in trace["steps"]])

        def answer(**new: Any) -> dict[str, Any]:
            steps = copy.deepcopy(reply["steps"])
            steps[12]["body"]["error"].update(new)
            return dict(reply, steps=steps)

        marked = {"type": "object", "properties": {"q": {"type": "string", "x-mcp-header": "Q"}}}
        cases = {
            "as they are": [("OK", None, t) for t in (mcp, a2a, tried, step, reply, card)],
            "a mark": [("FAULT", "W16", manifest(mcp, {"remoteName": "other", "inputSchema": marked}))],
            "a name": [("FAULT", "W16", manifest(mcp, {"remoteName": "an other"}))],
            "a dialect": [("FAULT", "W17", manifest(mcp, {"remoteName": "other", "outputSchema": {
                "$schema": "http://json-schema.org/draft-07/schema#"}}))],
            "a reference": [("FAULT", "W17", manifest(mcp, {"remoteName": "other", "inputSchema": {
                "$ref": "https://else.test/s.json"}}))],
            "two of a2a": [("FAULT", "W34", manifest(a2a, {"remoteName": "other"}))],
            "one name for two": [("OK", None, manifest(mcp, {})),
                                 ("UNJUDGED", None, manifest(mcp, {"outputSchema": {"type": "array"}}))],
            "a try elsewhere": [("FAULT", "W02", at(tried, "noconnect", "https://else.test/rpc")),
                                ("FAULT", "W02", at(tried, "noconnect", "https://agent.test:8443/rpc")),
                                ("FAULT", "W02", at(tried, "noconnect", "http://agent.test/rpc")),
                                ("FAULT", "W02", at(
                                    dict(tried, given=dict(tried["given"], url="http://agent.test/rpc")),
                                    "noconnect", "http://agent.test/rpc")),
                                ("FAULT", "W02", at(step, "noconnect", "https://tool.test.else.test/mcp")),
                                ("FAULT", "W02", at(card, "noconnect", "https://else.test/")),
                                ("OK", None, at(tried, "noconnect", "https://agent.test:443/rpc"))],
            "a reply with more": [("OK", None, answer(data=None)), ("FAULT", "W04", answer(caller="x"))],
        }
        for name, those in cases.items():
            for word, rule, trace in those:
                with self.subTest(case=name, word=word):
                    self.assertTrue(self.checker.fits(trace, self.schema["$defs"]["trace"], self.schema))
                    self.assertEqual(self.judge(trace)[:2], (word, rule))

    def test_what_two_readers_read_differently_is_never_passed_over(self) -> None:
        def said(value: Any, schema: Any) -> bool | None:
            try:
                return self.checker.fits(value, schema, schema)
            except self.checker.Unjudged:
                return None

        # by ECMA-262 with the flag u: does the pattern take the text? None: the checker does not say
        for pattern, text, word in (
                ("^[a-z]+$", "a", True), ("^[a-z]+$", "a\n", False), ("a$|b", "a\n", False), (r"^\d$", "7", True),
                (r"^\d$", "\u0663", False), (r"^\D$", "\u0663", True), (r"^\w$", "\u00e9", False),
                (r"^\W$", "\u00e9", True), (r"^\s$", "\u00a0", True), (r"^\s$", "\x1c", False),
                (r"^\S$", "\ufeff", False), (r"^[\s\d]$", "\u2028", True), ("^.$", "\r", False),
                ("^.$", "\u2028", False), ("^.$", "\U0001f600", True), (r"\B", "", True), (r"\u0061\x62", "ab", True),
                ("^[^a-c-]$", "-", False), ("^[[&~-]+$", "[&~-", True), (r"^[$^]\$$", "^$", True),
                (r"^(?:a|(b)){2,3}?$", "aba", True), ("^(?!a).+(?=c)", "bc", True), ("^a{2}$", "aaa", False),
                (r"^\p{L}+$", "a", None), ("(?i)a", "A", None), ("(?P<n>a)", "a", None), ("(?<n>a)", "a", None),
                ("(?<=a)b", "ab", None), (r"(a)\1", "aa", None), (r"a\Z", "a", None), ("a++", "a", None),
                ("a{,2}", "a", None), ("[]a]", "a", None), ("[^]", "a", None), (r"[\S]", "a", None),
                (r"[\d-a]", "a", None), (r"\-", "-", None), ("(?:a*)*b", "b", None), ("(?=a)*b", "b", None),
                ("^*a", "a", None), ("a)", "a", None), ("(a", "a", None), ("a}", "a}", None),
                ("\ud83d\ude00", "a", None), (r"\ud83d\ude00", "a", None), ("[b-a]", "a", None),
                (r"[\x01-\s]", "a", None), ("^(?<a>$", "<a>", None), ("((?i)", "?i", None)):
            with self.subTest(pattern=pattern, text=text):
                self.assertIs(said(text, {"pattern": pattern}), word)
                self.assertIs(said({"q": text}, {"properties": {"q": {"pattern": pattern}}}), word)
                self.assertIs(said(7, {"pattern": pattern}), True)  # no text: the pattern says nothing
        inner = {"$id": "https://tool.test/i.json", "$defs": {"t": {"type": "integer"}}, "$ref": "#/$defs/t"}
        texts = {"$defs": {"t": {"type": "string"}}}
        for schema, value, word in (
                (texts | {"$id": "https://tool.test/a.json", "$ref": "#/$defs/t"}, "x", True),
                (texts | {"properties": {"n": inner}}, {"n": 2}, None),
                (texts | {"properties": {"n": {"properties": {"m": inner}}}}, {}, None),
                (texts | {"anyOf": [True, inner]}, 2, None),
                ({"$ref": "#/x/i", "x": {"i": inner}}, 2, None),
                ({"$ref": "#/enum/0/$defs/t", "enum": [inner]}, 2, None),
                (texts | {"$ref": "#/examples/0", "examples": [{"properties": {"n": inner}}]}, {"n": "x"}, None),
                ({"$id": "https://tool.test/a.json", "properties": {"n": {"$ref": "#"}}}, {"n": {"n": 2}}, True),
                ({"properties": {"$id": {"type": "string"}}}, {"$id": "x"}, True),
                ({"enum": [{"$id": "x"}]}, {"$id": "x"}, True)):
            with self.subTest(schema=schema, value=value):
                self.assertIs(said(value, schema), word)
        trace = self.found("golden-traces", "T096")
        for schema, value, word in (
                ({"pattern": "^[a-z]+$"}, "a", ("OK", None)), ({"pattern": "^[a-z]+$"}, "a\n", ("FAULT", "W20")),
                (inner, 2, ("UNJUDGED", None))):
            one = json.loads(json.dumps(trace))
            one["given"]["capabilities"][0]["outputSchema"] = {"type": "object", "properties": {"n": schema}}
            answers = [s["content"]["json"]["result"] for s in one["steps"] if s["kind"] == "body"]
            self.assertEqual(len(answers), 1)
            for output in (answers[0], one["expect"]["calls"][0]["output"]):
                output["structuredContent"] = {"n": value}
            with self.subTest(schema=schema, value=value):
                self.assertEqual(self.judge(one)[:2], word)
        for challenge, error in (
                ('Bearer error="insufficient_scope", scope="a"', "insufficient_scope"),
                ("Bearer error=insufficient_scope", "insufficient_scope"),
                ('Bearer realm="a, error=\\"b\\"", ERROR = "insufficient_scope"', "insufficient_scope"),
                ('Bearer error="invalid_token", error_description="insufficient_scope"', "invalid_token"),
                ('Bearer error_description="error=insufficient_scope"', None),
                ('Bearer realm="error=insufficient_scope', None), ("Bearer insufficient_scope", None), ("", None)):
            with self.subTest(challenge=challenge):
                self.assertEqual(self.checker.challenge_error(challenge), error)
        text = json.dumps(self.found("golden-traces", "T061"))
        scope = json.dumps('Bearer error="insufficient_scope"')
        other = 'Bearer error="x", error_description="insufficient_scope"'
        self.assertEqual((text.count(scope), self.judge(json.loads(text))[:2]), (1, ("OK", None)))
        self.assertEqual(self.judge(json.loads(text.replace(scope, json.dumps(other))))[:2], ("FAULT", "W08, N.a10"))

    def test_release_holds_the_page_and_the_tables_and_the_checker_no_network(self) -> None:
        entries = {entry["path"]: entry for entry in load_json(ROOT / "contracts/release-manifest.json")["entries"]}
        for path in (PAGE, *sorted(TABLES.iterdir())):
            name = path.relative_to(ROOT).as_posix()
            self.assertEqual(entries[name], {"path": name, "role": "DOCUMENTATION",
                                             "sha256": "sha256:" + hashlib.sha256(path.read_bytes()).hexdigest()})
        index = [entry["path"] for entry in load_json(ROOT / "generated/contract-index.json")["entries"]]
        self.assertEqual((bool(index), [name for name in index if name.startswith(OWN)]), (True, []))
        names = set()
        for node in ast.walk(ast.parse(CHECKER.read_text(encoding="utf-8"))):
            if isinstance(node, ast.Import):
                names |= {alias.name for alias in node.names}
            elif isinstance(node, ast.ImportFrom):
                names.add("." * node.level + (node.module or ""))
        self.assertEqual(names, IMPORTS)


if __name__ == "__main__":
    unittest.main()
