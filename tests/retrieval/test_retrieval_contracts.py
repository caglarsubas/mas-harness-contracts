"""CON-RETRIEVAL-001: the forms, the routes, the page, the checker and its vectors. Standard library only."""

from __future__ import annotations

import contextlib
import copy
import hashlib
import io
import json
import re
import tempfile
import unittest
from pathlib import Path
from typing import Any

from scripts import check_retrieval as checker

ROOT = Path(__file__).resolve().parents[2]
FORMS = ROOT / "schemas/v1alpha1/retrieval"
FIXTURES = ROOT / "tests/fixtures/retrieval"
NAMES = {"common", "passage-reference", "retrieve-request", "retrieve-answer", "refusal", "resolve-request", "resolve-answer", "answer-ending", "withheld-evidence"}
FIXTURE_SHA = {
    "documents.json": "6e412ba350dcc1b36382abe2520f84e7cfcdb8e46ec92f5d55ddad45e721359f",
    "outside-set.json": "236a6f415e31be206e2cc586733b9febfe4d73ddc3834c53f4fc65dcdb70a56a",
    "sequence.schema.json": "48a367f2d0f7e1f8f240feb63c4ce4efda5c0c21ad8fad4adecf991f6f548947",
    "sequences.json": "cc1a7b13e5ae336971eeca96782eda50350caf3b29a0b7170aa41f84301053a0",
}
RULES = [f"RT{number:02d}" for number in range(1, 39)]
# Bad vectors that break more than their own rule, and what else they break.
FURTHER = {
    "rt01-bad-message": "RT07",
    "rt02-bad-refusal-with-an-empty-list": "RT01",
    "rt03-bad-store-stopped-no-match": "RT17",
    "rt03-bad-resolved-with-the-store-stopped": "RT17",
    "rt06-bad-with-a-text": "RT01",
    "rt07-bad-newer-version": "RT01 RT18",
    "rt10-bad-title": "RT01",
    "rt11-bad-tenant": "RT01",
    "rt11-bad-tenant-in-resolve": "RT01",
    "rt18-bad-latest": "RT01",
    "rt20-bad-told-in-an-ending": "RT01",
    "rt24-bad-reason-null": "RT01",
    "rt25-bad-not-retryable": "RT36",
    "rt27-bad-term": "RT01",
    "rt31-bad-recordid": "RT01",
    "rt31-bad-recorddigest": "RT01",
    "rt31-bad-decisionid": "RT01",
    "rt31-bad-record-without-the-value": "RT06",
    "rt36-bad-refusal-in-a-result": "RT01",
    "rt05-bad-count-of-two": "RT01",
    "rt05-bad-withheld-passage-shown": "RT12",
    "rt06-bad-record-with-a-text": "RT01",
    "rt11-bad-tenant-taken-at-the-last-check": "RT01",
    "rt12-bad-revoked": "RT13",
    "rt12-bad-passages-shown-without-the-permission-service": "RT04",
    "rt13-bad-withdrawn-told": "RT01",
    "rt14-bad-new-search-old-generation": "RT15",
    "rt14-bad-sent-all-the-same": "RT37",
    "rt15-bad-stale-at-once": "RT16",
    "rt15-bad-new-version-before-the-swap": "RT29",
    "rt17-bad-stale-for-everybody": "RT16",
    "rt17-bad-resolved": "RT13",
    "rt17-bad-list-cannot-be-read-passages-shown": "RT03",
    "rt17-bad-the-other-gone-too": "RT29",
    "rt19-bad-obligation-taken-as-yes": "RT05 RT12",
    "rt19-bad-refused-by-id-answered": "RT12 RT38",
    "rt19-bad-wrong-class-at-the-last-check": "RT38",
    "rt23-bad-names-the-other-source": "RT01",
    "rt26-bad-digest-does-not-fit-and-answered": "RT10",
    "rt27-bad-another-order": "RT29",
    "rt27-bad-a-passage-less": "RT29",
    "rt29-bad-no-telling-word-store-stopped": "RT03 RT17",
    "rt30-bad-stage-in-the-handover": "RT01 RT24",
    "rt30-bad-count-in-the-handover": "RT01 RT24",
    "rt30-bad-refusal-handed-over": "RT35",
    "rt31-bad-decision-id-in-the-ending": "RT01",
    "rt32-bad-delivered-all-the-same": "RT12 RT38",
    "rt32-bad-sent-after-the-ending": "RT37",
    "rt32-bad-another-ending": "RT30 RT35",
    "rt33-bad-not-retryable": "RT25 RT36",
    "rt33-bad-one-member-more": "RT01 RT24 RT30",
    "rt34-bad-second-check-answered": "RT33",
    "rt35-bad-refusal-in-place-of-withheld": "RT30",
    "rt35-bad-text-sent-in-silence": "RT37",
    "rt37-bad-yes-ended-and-answered": "RT38",
    "rt37-bad-under-a-second-answered-with-0": "RT24",
    "rt38-bad-class-not-in-the-list": "RT19",
    "rt38-bad-source-twice": "RT19",
    "rt38-bad-class-refused-and-answered": "RT12 RT19",
    "rt38-bad-yes-has-ended": "RT37",
    "rt36-bad-answered-without-it": "RT24",
    "rt38-bad-no-to-a-passage-not-named-and-answered": "RT12",
    "rt24-bad-asked-wrongly-and-ended-with-that-word": "RT01",
    "rt24-bad-names-one-checked-and-ended-as-no-match": "RT37",
    "rt24-bad-names-one-checked-and-ended-as-unreadable": "RT37",
    "rt24-bad-names-one-checked-and-ended-as-away": "RT37",
    "rt24-bad-nothing-told-of-the-model-checked-and-ended-as-unreadable": "RT37",
    "rt21-bad-ends-behind-the-largest-document": "RT10",
    "rt26-bad-reason-out-of-the-list": "RT01 RT06",
    "rt26-bad-two-reasons-in-one-record": "RT01 RT06",
    "rt24-bad-names-one-and-ended-as-withheld-nobody-asked": "RT35",
    "rt37-bad-sent-before-the-reply-has-come": "RT35",
    "rt19-bad-source-and-class-left-out-at-the-last-check": "RT38",
    "rt19-bad-row-twice-in-the-question-once-in-the-reply": "RT38",
    "rt35-bad-late-reply-and-sent": "RT37",
    "rt24-bad-without-retryable": "RT36",
}


def load(path: Path) -> Any:
    return checker.read(path.read_bytes())


def walk(value: Any) -> Any:
    if isinstance(value, dict):
        yield value
        for item in value.values():
            yield from walk(item)
    elif isinstance(value, list):
        for item in value:
            yield from walk(item)


def vectors() -> list[dict[str, Any]]:
    return checker.take((FIXTURES / "documents.json").read_bytes()) + checker.take((FIXTURES / "sequences.json").read_bytes())


def run(raw: bytes, *options: str) -> tuple[int, str]:
    with tempfile.TemporaryDirectory() as folder:
        path = Path(folder) / "vectors.json"
        path.write_bytes(raw)
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = checker.main([*options, str(path)])
        return code, out.getvalue() + err.getvalue()


def as_file(**lists: Any) -> bytes:
    return json.dumps({"schemaVersion": "harness.planeon.ai/retrieval-vectors/v1alpha1", **lists}).encode()


class RetrievalContracts(unittest.TestCase):
    def test_fixture_bytes_are_pinned_and_no_other_file_lies_there(self) -> None:
        self.assertEqual({path.name for path in FIXTURES.iterdir()}, set(FIXTURE_SHA))
        for name, sha in FIXTURE_SHA.items():
            self.assertFalse((FIXTURES / name).is_symlink())
            self.assertEqual(hashlib.sha256((FIXTURES / name).read_bytes()).hexdigest(), sha, name)

    def test_each_rule_has_a_good_and_a_bad_vector(self) -> None:
        held = {(item["rule"], item["good"]) for item in vectors()}
        self.assertEqual(held, {(rule, good) for rule in RULES for good in (True, False)})

    def test_checker_finds_in_each_vector_exactly_what_it_breaks(self) -> None:
        for vector in vectors():
            with self.subTest(vector["id"]):
                due = set() if vector["good"] else {vector["rule"], *vector.get("also", []), *FURTHER.get(vector["id"], "").split()}
                self.assertEqual(checker.judge(vector), due)
        self.assertLessEqual(set(FURTHER), {item["id"] for item in vectors() if not item["good"]})

    def test_nine_schemas_are_closed_and_take_no_null(self) -> None:
        self.assertEqual({path.name for path in FORMS.iterdir()}, {name + ".schema.json" for name in NAMES})
        for name in NAMES:
            schema = load(FORMS / f"{name}.schema.json")
            self.assertEqual(schema["$schema"], "https://json-schema.org/draft/2020-12/schema")
            self.assertEqual(schema["$id"], f"https://harness.planeon.ai/schemas/v1alpha1/retrieval/{name}.schema.json")
            for node in walk(schema):
                if node.get("type") == "object":
                    self.assertIs(node["additionalProperties"], False)
                self.assertNotEqual(node.get("type"), "null")
                self.assertNotIn(None, node.get("enum", []))
                if isinstance(node.get("$ref"), str):
                    self.assertRegex(node["$ref"], r"^(?:#/|[a-z-]+\.schema\.json(?:#/|$)|\.\./lifecycle/common\.schema\.json#/)")
                if "pattern" in node:
                    self.assertTrue(node["pattern"].endswith("$(?![\\s\\S])"), node["pattern"])

    def test_no_text_form_takes_a_newline_at_the_end(self) -> None:
        home = FORMS / "common.schema.json"
        good = {"uuid": "00000001-0001-4000-8000-000000000000", "sha256": "sha256:" + "0" * 64, "timestamp": "2030-01-01T00:00:00Z", "service": "retrieval-service",
                "organizationId": "tenant." + "1" * 32, "decisionId": "decision." + "0" * 32, "randomValue": "0" * 64}
        self.assertEqual({name for name, part in load(home)["$defs"].items() if "pattern" in json.dumps(part)}, set(good))
        for name, value in good.items():
            part = {"$ref": f"#/$defs/{name}"}
            self.assertEqual(checker.faults(part, value, home), [], name)
            for spoiled in (value + "\n", "\n" + value, value + " ", value.upper() + "!", ""):
                self.assertNotEqual(checker.faults(part, spoiled, home), [], (name, spoiled))

    def test_only_the_named_members_may_be_missing(self) -> None:
        may = {"answer-ending": {"reason", "references", "showForSeconds"}, "withheld-evidence": {"decisionId"}}
        for name in NAMES - {"common"}:
            schema = load(FORMS / f"{name}.schema.json")
            self.assertEqual(set(schema["properties"]) - set(schema["required"]), may.get(name, set()), name)

    def test_three_routes_with_local_forms_and_no_server(self) -> None:
        api = load(ROOT / "openapi/retrieval.openapi.json")
        self.assertEqual(api["openapi"], "3.1.1")
        self.assertNotIn("servers", api)
        due = {"/knowledge/v1/retrieve": ("retrieve-request", "retrieve-answer", {"200", "400", "401", "403", "503"}, True),
               "/knowledge/v1/passages:resolve": ("resolve-request", "resolve-answer", {"200", "400", "401", "503"}, False),
               "/knowledge/v1/answers:check": ("resolve-request", "answer-ending", {"200", "400", "401"}, True)}
        self.assertEqual(set(api["paths"]), set(due))
        for path, (request, answer, codes, operation) in due.items():
            self.assertEqual(set(api["paths"][path]), {"post"})
            post = api["paths"][path]["post"]
            self.assertEqual(set(post["responses"]), codes)
            self.assertEqual(post["security"], [{"localMutualTLS": []}])
            self.assertEqual(post["requestBody"]["content"]["application/json"]["schema"]["$ref"], f"../schemas/v1alpha1/retrieval/{request}.schema.json")
            self.assertEqual(post["responses"]["200"]["content"]["application/json"]["schema"]["$ref"], f"../schemas/v1alpha1/retrieval/{answer}.schema.json")
            self.assertEqual([item["$ref"].rsplit("/", 1)[1] for item in post["parameters"]], ["OperationId"] * operation + ["CorrelationId"])
        header = api["components"]["parameters"]["CorrelationId"]
        self.assertEqual((header["name"], header["in"], header["required"]), ("x-correlation-id", "header", False))
        self.assertIn("Required beside the header Planeon-Asked-By", header["description"])
        self.assertIn("262144", json.dumps(api["paths"]["/knowledge/v1/passages:resolve"]))
        for node in walk(api):
            if isinstance(node.get("$ref"), str):
                name, _, fragment = node["$ref"].partition("#")
                target = (ROOT / "openapi" / name).resolve() if name else ROOT / "openapi/retrieval.openapi.json"
                self.assertIn(target.parent, (FORMS, ROOT / "openapi"))
                part = load(target)
                for token in fragment.split("/")[1:]:
                    part = part[token]

    def test_page_says_each_rule_once_and_each_word_with_its_value(self) -> None:
        page = (ROOT / "docs/retrieval-api.md").read_text(encoding="utf-8")
        self.assertEqual(sorted(re.findall(r"^- \*\*(RT[0-9]{2})\*\* ", page, re.MULTILINE)), RULES)
        told: dict[str, set[bool]] = {}
        for line in page.splitlines():
            cells = [cell.strip() for cell in line.strip("|").split("|")]
            if line.startswith("|") and cells[-1] in ("true", "false"):
                for word in re.findall(r"\b[A-Z]+(?:_[A-Z]+)+\b", " ".join(cells[:-2])):
                    if word != "NOT_ANSWERED":
                        told.setdefault(word, set()).add(cells[-1] == "true")
        self.assertEqual(told, {word: {value} for word, value in {**checker.RETRYABLE, checker.WITHHELD: True}.items()})
        self.assertIn(checker.digest(b"[]"), page)

    def test_schemas_and_checker_hold_the_same_words(self) -> None:
        words = load(FORMS / "common.schema.json")["$defs"]
        self.assertEqual(set(words["notAnsweredReason"]["enum"]) | set(words["refusalReason"]["enum"]), set(checker.RETRYABLE))
        for name, member, closed in (("refusal", "reasonCode", "refusalReason"), ("answer-ending", "reason", "notAnsweredReason")):
            home = FORMS / f"{name}.schema.json"
            for word in words[closed]["enum"]:
                for value in (True, False):
                    document = {member: word, "retryable": value, **({"ending": "NOT_ANSWERED"} if name == "answer-ending" else {})}
                    right = value is checker.RETRYABLE[word]
                    self.assertEqual(not checker.faults(load(home), document, home), right, document)
                    self.assertEqual(checker.judge_document(name, document), set() if right else {"RT36"}, document)

    def test_release_index_and_manifest_hold_every_retrieval_document(self) -> None:
        index = {row["path"]: row for row in load(ROOT / "generated/contract-index.json")["entries"]}
        manifest = load(ROOT / "contracts/release-manifest.json")
        rows = {row["path"]: row for row in manifest["entries"]}
        contracts = [f"schemas/v1alpha1/retrieval/{name}.schema.json" for name in NAMES] + ["openapi/retrieval.openapi.json"]
        for path in contracts:
            raw = checker.canonical(load(ROOT / path)) + b"\n"
            due = {"path": path, "role": "PUBLIC_CONTRACT", "sha256": checker.digest(raw)}
            self.assertEqual(index.get(path), due, path)
            self.assertEqual(rows.get(path), due, path)
        page = "docs/retrieval-api.md"
        self.assertEqual(rows.get(page), {"path": page, "role": "DOCUMENTATION", "sha256": checker.digest((ROOT / page).read_bytes())})
        self.assertEqual(manifest["extensionPacketIds"][-1], "CON-RETRIEVAL-001")

    def test_checker_ends_with_0_or_1_when_it_has_judged(self) -> None:
        good, bad = (next(item for item in vectors() if item["rule"] == "RT08" and item["good"] is value) for value in (True, False))
        code, said = run(as_file(documents=[good, bad]))
        self.assertEqual((code, json.loads(said)), (0, {"vectors": 2, "good": 1, "bad": 1, "differ": [], "furtherRules": 0, "alsoNotFound": [], "beyondAlso": []}))
        for vector in (good, bad):
            code, said = run(as_file(documents=[{**vector, "good": not vector["good"]}]))
            self.assertEqual((code, json.loads(said.splitlines()[-1])["differ"]), (1, ["RT08"]))
        self.assertEqual(run(as_file(documents=[{**bad, "rule": "RT09"}]))[0], 1)
        self.assertEqual(len(run(as_file(documents=[good, bad]), "--all")[1].splitlines()), 3)

    def test_also_names_further_rules_and_makes_no_vector_wrong(self) -> None:
        vector = next(item for item in vectors() if item["id"] == "rt19-bad-obligation-at-the-last-check")
        self.assertEqual((vector["rule"], vector["also"]), ("RT19", ["RT12", "RT38"]))
        for also, lacking, beyond in ((["RT12", "RT38"], [], []), (["RT12"], [], ["RT38"]), (["RT12", "RT20", "RT38"], ["RT20"], []), (None, [], ["RT12", "RT38"])):
            told = {name: item for name, item in vector.items() if name != "also"} | ({"also": also} if also else {})
            code, said = run(as_file(sequences=[told]))
            last = json.loads(said)
            self.assertEqual((code, last["alsoNotFound"], last["beyondAlso"], last["furtherRules"]), (0, lacking, beyond, 2), also)
        good = next(item for item in vectors() if item["good"] and "form" in item)
        for spoiled in ({**vector, "also": ["RT38", "RT12"]}, {**vector, "also": ["RT12", "RT19"]}, {**vector, "also": []}, {**vector, "also": ["RT12", "RT12"]}, {**vector, "also": ["RT39"]}):
            self.assertEqual(run(as_file(sequences=[spoiled]))[0], 3, spoiled["also"])
        self.assertEqual(run(as_file(documents=[good]))[0], 0)
        self.assertEqual(run(as_file(documents=[{**good, "also": ["RT38"]}]))[0], 3)

    def test_a_question_is_counted_in_code_points_by_form_and_checker(self) -> None:
        home = FORMS / "common.schema.json"
        for text, right in (("x", True), ("x" * 2000, True), ("\U0001f600" * 2000, True), ("e\u0301" * 1000, True), ("", False), ("x" * 2001, False), ("\U0001f600" * 2001, False), ("e\u0301" * 1000 + "e", False)):
            self.assertEqual(not checker.faults({"$ref": "#/$defs/question"}, text, home), right, len(text))
            value = {"schemaVersion": "harness.planeon.ai/retrieve-request/v1alpha1", "question": text, "topK": 8}
            self.assertEqual(checker.judge_document("retrieve-request", value), set() if right else {"RT28"}, len(text))
        for text, right in (("\0", False), ("open\0", False), ("\ud800", False), ("open\udc00", False), ("\u0001", True), ("\x7f", True), ("\ufeff", True), (" ", True)):
            value = {"schemaVersion": "harness.planeon.ai/retrieve-request/v1alpha1", "question": text, "topK": 8}
            self.assertEqual(checker.judge_document("retrieve-request", value), set() if right else {"RT28"}, ascii(text))

    def test_a_step_of_the_model_that_cannot_be_ends_with_3(self) -> None:
        vector = next(item for item in vectors() if item["id"] == "rt24-good-two-given-one-named")
        place = next(index for index, step in enumerate(vector["steps"]) if step["do"] == "model")
        self.assertEqual(run(as_file(sequences=[vector]))[0], 0)
        for change in ({"given": ["b"], "names": ["b"]}, {"given": ["b", "a"]}, {"given": ["a"], "names": ["b"]}, {"given": ["a", "c"]}, {"names": ["c"]}, {"names": ["a", "a"]}):
            spoiled = copy.deepcopy(vector)
            spoiled["steps"][place].update(change)
            self.assertEqual(run(as_file(sequences=[spoiled]))[0], 3, change)
        for other in (place - 1, place + 2, place + 3):
            moved = copy.deepcopy(vector)
            moved["steps"].insert(other, moved["steps"].pop(place) if other < place else copy.deepcopy(moved["steps"][place]))
            self.assertEqual(run(as_file(sequences=[moved]))[0], 3, other)

    def test_checker_ends_with_3_when_it_can_judge_nothing(self) -> None:
        vector = next(item for item in vectors() if item["rule"] == "RT17" and "steps" in item)
        back = copy.deepcopy(vector)
        back["steps"][0]["at"] = 10**9
        untold = copy.deepcopy(vector)
        untold["steps"][0]["do"] = "rebuild"
        nameless = copy.deepcopy(vector)
        nameless["passages"][0]["text"] = "another text"
        whole = as_file(sequences=[vector])
        self.assertEqual(run(whole)[0], 0)
        spoiled = [b"", b"{}", b"[]", whole[:-1], whole + b"x", b"\xff" + whole, as_file(), as_file(documents=[], sequences=[]), as_file(sequences=[vector, vector]),
                   as_file(sequences=[back]), as_file(sequences=[untold]), as_file(sequences=[nameless]), whole.replace(b'"good"', b'"good": true, "good"', 1),
                   whole.replace(b'"limitMs": 600000', b'"limitMs": NaN'), whole.replace(b"/v1alpha1", b"/v1alpha2", 1), b"[" * 100_000]
        for raw in spoiled:
            with self.subTest(raw[:60]):
                code, said = run(raw)
                self.assertEqual(code, 3)
                self.assertIn("nothing was judged", said)

    def test_checker_wants_one_file(self) -> None:
        for arguments in ([], ["a", "b"], ["--all"], ["--help"]):
            with contextlib.redirect_stderr(io.StringIO()):
                self.assertEqual(checker.main(arguments), 2)


if __name__ == "__main__":
    unittest.main()
