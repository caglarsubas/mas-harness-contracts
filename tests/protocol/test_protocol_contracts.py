"""The protocol gateway contracts: vectors, sequences, documents. Standard library only; reads files, opens nothing."""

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
CHECKER = ROOT / "scripts/check_protocol.py"
FIXTURES = ROOT / "tests/fixtures/protocol"
OPENAPI = ROOT / "openapi/protocol.openapi.json"
ASYNCAPI = ROOT / "asyncapi/protocol-events.asyncapi.json"
EVENT = ROOT / "schemas/v1alpha1/events/protocol-cloud-event.schema.json"
SCHEMAS = ROOT / "schemas/v1alpha1/protocol"
# None of these files is in the release manifest, so their bytes are held here. sequences, limits-sequences and
# limits-registered were written by a second reader of the rules who had not seen the checker; a change of their bytes
# ends that. The packet's writer later changed words of texts only, no input and no expectation: the words quoted from
# P83 in six texts of the two limits files, and marks without a meaning here, taken out of eleven texts of sequences
# and of eleven of the limits files. documents, limits-own and own-sequences are by the writer of the checker. The
# steps in reading-sequences are by three later readers who had seen the checker; where they left the answer open, it
# was ruled. Two of them, B601 and B655, got one more step from the writer of the packet.
PINNED = {
    "documents.json": "60aaebf6f84ef18dd4acaef4b47eff237282fa34a75209386bb56c02e84ac55c",
    "sequences.json": "d1508ae721da0c5cb6041b8e118e95d9e07eb19e4ae3770cfd425e89fa0da7de",
    "limits-sequences.json": "3a20490e88bda93418c60677915b08d8e90a60f87319493539588aef08fabfa6",
    "limits-registered.json": "602a8a0ea57a823f573921b30f4b10c3f692dfa794a9962c16cbf266d6427ba8",
    "limits-own.json": "cc9224729903da330bdc68d2d539e09a5fac39bef7a3f145cca8b71e5be2b042",
    "own-sequences.json": "c7495e5ea265f25b539acc74816375ef1a2603b2b295a0293d52febd2948540c",
    "reading-sequences.json": "c2dfe6f78e75efc6a3780254243e376c0bfa198d7cfefba33a7de93159c139ab",
    "sequence.schema.json": "c6cf231a76283c2fbe19310a8b4bb8e2c0feeb0d23e51b66bdd0b504d3ecb430",
}
COUNTS = {"documents": (64, 110), "sequences": (104, 113), "limits-sequences": (37, 28),
          "limits-registered": (7, 3), "limits-own": (12, 14), "own-sequences": (154, 191),
          "reading-sequences": (66, 105)}
NOTHING_TO_HOLD = {"P06"}


def load_json(path: Path) -> Any:
    return json.loads(path.read_text(encoding="utf-8"))


def load_checker() -> ModuleType:
    spec = importlib.util.spec_from_file_location("check_protocol", CHECKER)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def nodes(value: Any) -> Iterator[dict[str, Any]]:
    if isinstance(value, dict):
        yield value
        for part in value.values():
            yield from nodes(part)
    elif isinstance(value, list):
        for part in value:
            yield from nodes(part)


class ProtocolContractTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.checker = load_checker()
        cls.openapi = load_json(OPENAPI)
        cls.schemas = cls.checker.Schemas([ROOT / "schemas", FIXTURES])
        cls.vectors = {name: load_json(FIXTURES / (name + ".json"))["documents" if name == "documents" else "sequences"]
                       for name in COUNTS}

    def found(self, vector: dict[str, Any]) -> tuple[list[str], str | None]:
        if "steps" in vector:
            return self.checker.Sequence(self.schemas, self.openapi, vector).run(), None
        return self.checker.Documents(self.schemas, self.openapi).check(vector)

    def command(self, *files: Path) -> subprocess.CompletedProcess[str]:
        return subprocess.run(
            [sys.executable, "-I", "-B", str(CHECKER), "--schemas", str(ROOT / "schemas"), "--schemas", str(FIXTURES),
             "--openapi", str(OPENAPI), *map(str, files)],
            capture_output=True, text=True, timeout=120, check=False)

    def test_every_vector_is_judged_as_it_says(self) -> None:
        for kind, vectors in self.vectors.items():
            for vector in vectors:
                with self.subTest(kind=kind, id=vector["id"]):
                    found, code = self.found(vector)
                    self.assertTrue(self.checker.judge(vector["expect"], found, code), (vector["expect"], found, code))

    def test_no_vector_passes_with_the_opposite_word(self) -> None:
        for vectors in self.vectors.values():
            for vector in vectors:
                with self.subTest(id=vector["id"]):
                    found, code = self.found(vector)
                    if vector["expect"]["result"] == "ACCEPT":
                        self.assertEqual(found, [])
                    else:
                        self.assertFalse(self.checker.judge({"result": "ACCEPT"}, found, code))

    def test_a_sequence_with_too_many_readings_is_not_judged(self) -> None:
        most = self.checker.MAX_READINGS
        self.addCleanup(setattr, self.checker, "MAX_READINGS", most)
        good = next(v for v in self.vectors["own-sequences"] if v["id"] == "G490")
        for limit, wanted in ((most, []), (1, ["READINGS"])):
            self.checker.MAX_READINGS = limit
            self.assertEqual(self.found(good)[0], wanted)
        self.assertFalse(self.checker.judge({"result": "REFUSE", "rule": "P74"}, ["READINGS"], None))
        with tempfile.TemporaryDirectory(prefix="protocol-") as folder:  # the command does not pass it either
            file = Path(folder) / "one.json"
            for expect in ({"result": "ACCEPT"}, {"result": "REFUSE", "rule": "P74"}):
                file.write_text(json.dumps({"sequences": [dict(good, expect=expect)]}), encoding="utf-8")
                with self.subTest(expect=expect), contextlib.redirect_stdout(io.StringIO()) as said:
                    code = self.checker.main(["--schemas", str(ROOT / "schemas"), "--schemas", str(FIXTURES),
                                              "--openapi", str(OPENAPI), str(file)])
                    self.assertEqual(code, 1)
                    self.assertIn("READINGS", said.getvalue())
                    self.assertEqual(said.getvalue().splitlines()[-1], "vectors 1 differ 1")

    def test_command_accepts_the_files_and_refuses_a_wrong_one(self) -> None:
        files = [FIXTURES / (name + ".json") for name in COUNTS]
        total = sum(sum(pair) for pair in COUNTS.values())
        result = self.command(*files)
        self.assertEqual((result.returncode, result.stdout), (0, "vectors %d differ 0\n" % total), result.stderr)
        good = copy.deepcopy(next(v for v in self.vectors["sequences"] if v["expect"]["result"] == "ACCEPT"))
        good["expect"] = {"result": "REFUSE", "rule": "P29"}
        with tempfile.TemporaryDirectory(prefix="protocol-") as folder:
            wrong = Path(folder) / "wrong.json"
            wrong.write_text(json.dumps({"sequences": [good]}), encoding="utf-8")
            result = self.command(wrong)
            self.assertEqual(result.returncode, 1)
            self.assertIn("DIFFERS " + good["id"], result.stdout)
            result = self.command(files[1], files[1])
            self.assertEqual(result.returncode, 1)
            self.assertIn("TWICE", result.stdout)
            text, single = json.dumps(good), json.dumps(self.vectors["documents"][0])
            unread = {
                "nothing": "{}", "no-sequence": '{"sequences": []}', "no-document": '{"documents": []}',
                "unknown-name": '{"vectors": [%s]}' % text, "other-case": '{"Sequences": [%s]}' % text,
                "name-beside": '{"sequences": [%s], "sequence": []}' % text,
                "both-lists": '{"sequences": [%s], "documents": [%s]}' % (text, single),
                "list-twice": '{"sequences": [%s], "sequences": [%s]}' % (text, text),
                "expect-twice": '{"sequences": [%s, "expect": {"result": "ACCEPT"}}]}' % text[:-1],
                "a-list": "[%s]" % text, "null": "null", "no-json": "{", "no-bytes": "",
                "not-a-list": '{"sequences": {}}',
                "not-a-number": json.dumps({"sequences": [dict(good, text=float("nan"))]}),
                "not-finite": json.dumps({"sequences": [dict(good, text=0)]}).replace('"text": 0', '"text": 1e999'),
                "step-member-twice": json.dumps({"sequences": [good]}).replace('"t": ', '"t": 0, "t": ', 1),
                "document-member-twice": '{"documents": [%s]}' % single.replace(
                    '"document": {', '"document": {"%s": 7, ' % next(
                        iter(self.vectors["documents"][0]["document"])), 1),
                "deep": '{"sequences": %s}' % ("[" * 100000 + "]" * 100000),
                "not-a-vector": '{"sequences": [null]}', "wrong-list": '{"documents": [%s]}' % text,
                **{"without-" + key: json.dumps({"sequences": [{k: v for k, v in good.items() if k != key}]})
                   for key in good},
                **{"expect-%d" % n: json.dumps({"sequences": [dict(good, expect=expect)]}) for n, expect in enumerate((
                    None, {}, {"result": "PASS"}, {"result": "REFUSE"}, {"result": "ACCEPT", "rule": "P29"},
                    {"result": "REFUSE", "rule": "FORM"}, {"result": "REFUSE", "rule": "P29", "code": "X"}))},
                "unknown-member": json.dumps({"documents": [dict(self.vectors["documents"][0], x=1)]}),
                "unknown-kind": json.dumps({"documents": [dict(self.vectors["documents"][0], kind="x")]}),
                "unknown-schema": json.dumps({"documents": [dict(
                    self.vectors["documents"][0], schema="protocol/none.schema.json")]}),
                "silent-schema": json.dumps({"documents": [dict(
                    self.vectors["documents"][0], schema="protocol/common.schema.json")]}),
                "empty-id": json.dumps({"documents": [dict(self.vectors["documents"][0], id="")]}),
            }
            for name, value in unread.items():  # what would go by unread is never a pass, alone or beside a good file
                file = Path(folder) / (name + ".json")
                file.write_text(value, encoding="utf-8")
                for before in ([], [str(files[0])]) if name == "nothing" else ([],):
                    with self.subTest(file=name, before=len(before)), contextlib.redirect_stdout(io.StringIO()) as said:
                        code = self.checker.main(["--schemas", str(ROOT / "schemas"), "--schemas", str(FIXTURES),
                                                  "--openapi", str(OPENAPI), *before, str(file)])
                        self.assertEqual(code, 3)
                        self.assertTrue(said.getvalue().startswith("NOT_JUDGED " + file.name + " "), said.getvalue())
            result = self.command(Path(folder) / "nothing.json")
            self.assertEqual((result.returncode, result.stderr), (3, ""))
        self.no_sequence()

    def no_sequence(self) -> None:
        """What cannot be is no sequence: FORM. The expect of a sequence names a rule, so no fixture can say this."""
        good = {v["id"]: v for v in self.vectors["own-sequences"]}
        ended, cancelled, late = good["G836"], good["G862"], good["G860"]

        def start(*parts: tuple[int, str, bool]) -> dict[str, Any]:
            one = ended["start"]["endpoints"][0]
            return dict(ended, start={"endpoints": [
                dict(one, version=version, state=state, active=active) for version, state, active in parts]})

        def other(vector: dict[str, Any], what: str, **new: Any) -> dict[str, Any]:
            self.assertIn(what, [s.get("what") for s in vector["steps"]])
            return dict(vector, steps=[dict(s, **new) if s.get("what") == what else s for s in vector["steps"]])

        cases = {
            **{"active but " + state: start((1, state, True)) for state in (
                "DECLARED", "VALIDATING", "VERIFIED", "INCOMPATIBLE", "DISABLED", "REVOKED")},
            "ACTIVE but not active": start((1, "ACTIVE", False)),
            "DEGRADED but not active": start((1, "DEGRADED", False)),
            "two active": start((1, "ACTIVE", True), (2, "DEGRADED", True)),
            "a version twice": start((1, "ACTIVE", True), (1, "DECLARED", False)),
            "one of two DISABLED": start((1, "ACTIVE", True), (2, "DISABLED", False)),
            "one of two REVOKED": start((1, "DISABLED", False), (2, "REVOKED", False)),
            "a result without a size": other(ended, "RESULT", outputBytes=None),
            "a cancel of no attempt": other(cancelled, "CANCEL", attempt=2),
            "after 24 hours, a record that never was": dict(late, steps=late["steps"][:-1] + [dict(
                late["steps"][-1], invocation=dict(late["steps"][-1]["invocation"], reasonCode="REMOTE_ERROR"))]),
        }
        for vector in (ended, cancelled, start((1, "ACTIVE", True), (2, "VERIFIED", False))):
            self.assertEqual(self.found(vector)[0], [])
        for case, vector in cases.items():
            with self.subTest(case=case):
                self.assertEqual(self.found(vector)[0], ["FORM"])

    def test_inventory_ids_and_custody(self) -> None:
        self.assertEqual({p.name for p in FIXTURES.iterdir()}, set(PINNED))
        self.assertEqual(set(PINNED), {"sequence.schema.json", *(name + ".json" for name in COUNTS)})
        self.assertEqual(sum(name.startswith("test_") for name in dir(type(self))), 11)  # a lost test is seen here
        for name, digest in PINNED.items():
            self.assertEqual(hashlib.sha256((FIXTURES / name).read_bytes()).hexdigest(), digest, name)
        ids = [v["id"] for vectors in self.vectors.values() for v in vectors]
        self.assertEqual(len(ids), len(set(ids)))
        for kind, vectors in self.vectors.items():
            good = sum(v["expect"]["result"] == "ACCEPT" for v in vectors)
            self.assertEqual((good, len(vectors) - good), COUNTS[kind])
            self.assertTrue(all(v["id"][0] == "GB"[v["expect"]["result"] == "REFUSE"] for v in vectors))

    def test_every_rule_of_the_text_has_a_vector_that_breaks_it(self) -> None:
        text = (ROOT / "docs/protocol-api.md").read_text(encoding="utf-8")
        rules = re.findall(r"^- (P[0-9]{2})\. ", text, re.MULTILINE)
        self.assertEqual(len(rules), len(set(rules)))
        broken = {v["expect"]["rule"] for vectors in self.vectors.values() for v in vectors if "rule" in v["expect"]}
        self.assertEqual(broken, set(rules) - NOTHING_TO_HOLD)

    def test_schemas_are_closed_and_named_by_their_path(self) -> None:
        paths = [EVENT, *sorted(SCHEMAS.iterdir())]
        self.assertEqual(len(paths), 12)
        for path in paths:
            document = load_json(path)
            with self.subTest(path=path.name):
                self.assertTrue(document["$id"].endswith("/" + path.relative_to(ROOT).as_posix()))
                for node in nodes(document):
                    if node.get("type") == "object" and "properties" in node:
                        self.assertIs(node.get("additionalProperties"), False)
                    if isinstance(node.get("pattern"), str):
                        self.assertTrue(node["pattern"].endswith("(?![\\s\\S])"), node["pattern"])

    def test_references_are_local_and_resolve(self) -> None:
        for path in (OPENAPI, ASYNCAPI, EVENT, *sorted(SCHEMAS.iterdir())):
            for node in nodes(load_json(path)):
                reference = node.get("$ref")
                if not isinstance(reference, str):
                    continue
                with self.subTest(path=path.name, reference=reference):
                    target, _, pointer = reference.partition("#")
                    self.assertNotIn(":", target)
                    home = (path.parent / target).resolve() if target else path
                    self.assertTrue(home.is_relative_to(ROOT) and home.is_file())
                    value = load_json(home)
                    for part in [p for p in pointer.split("/") if p]:
                        value = value[part.replace("~1", "/").replace("~0", "~")]

    def test_events_are_broker_neutral_and_complete(self) -> None:
        document = load_json(ASYNCAPI)
        self.assertNotIn("servers", document)
        types = {part["if"]["properties"]["type"]["const"] for part in load_json(EVENT)["allOf"]}
        self.assertEqual({channel["address"] for channel in document["channels"].values()}, types)
        self.assertEqual(len(document["operations"]), len(types))

    def test_release_index_holds_every_protocol_document(self) -> None:
        paths = [OPENAPI, ASYNCAPI, EVENT, *sorted(SCHEMAS.iterdir())]
        for name in ("generated/contract-index.json", "contracts/release-manifest.json"):
            entries = {entry["path"]: entry for entry in load_json(ROOT / name)["entries"]}
            for path in paths:
                canonical = json.dumps(
                    load_json(path), ensure_ascii=False, sort_keys=True, separators=(",", ":")) + "\n"
                with self.subTest(index=name, path=path.name):
                    self.assertEqual(entries[path.relative_to(ROOT).as_posix()], {
                        "path": path.relative_to(ROOT).as_posix(), "role": "PUBLIC_CONTRACT",
                        "sha256": "sha256:" + hashlib.sha256(canonical.encode("utf-8")).hexdigest()})

    def test_checker_needs_the_standard_library_only_and_no_network(self) -> None:
        names = set()
        for node in ast.walk(ast.parse(CHECKER.read_text(encoding="utf-8"))):
            if isinstance(node, ast.Import):
                names |= {alias.name.split(".")[0] for alias in node.names}
            elif isinstance(node, ast.ImportFrom):
                names.add((node.module or "").split(".")[0])
        self.assertLessEqual(names, set(sys.stdlib_module_names))
        self.assertFalse(names & {"asyncio", "http", "socket", "ssl", "subprocess", "urllib3"})


if __name__ == "__main__":
    unittest.main()
