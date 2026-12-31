from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

import validate_porting
import zero_bill_scan


class GuardTests(unittest.TestCase):
    def test_repository_porting_ledger_is_inert(self) -> None:
        root = Path(__file__).resolve().parents[1]
        validate_porting.validate_inert_ledger(root / "PORTING.yaml")

    def test_porting_copy_claim_is_rejected(self) -> None:
        with tempfile.TemporaryDirectory(prefix="con-001-porting-") as directory:
            path = Path(directory) / "PORTING.yaml"
            path.write_text(
                "schemaVersion: harness.planeon.ai/porting-record/v1alpha1\n"
                "destinationRepository: mas-harness-contracts\n"
                "records: [COPY_AUTHORIZED]\n",
                encoding="utf-8",
            )
            with self.assertRaisesRegex(ValueError, "NO_AUTHORIZATION"):
                validate_porting.validate_inert_ledger(path)

    def test_zero_bill_negative_workflow_fixture_is_rejected(self) -> None:
        with tempfile.TemporaryDirectory(prefix="con-001-zero-bill-") as directory:
            base = Path(directory)
            for name in ("plain", "empty", "hosted", "nested", "file", "linked-file", "linked-directory", "linked-parent", "broken"):
                (base / name).mkdir()
            (base / "empty/.github/workflows").mkdir(parents=True)
            for name, relative in (("hosted", "verify.yml"), ("nested", "more/other.txt")):
                path = base / name / ".github/workflows" / relative
                path.parent.mkdir(parents=True)
                path.write_text("on: pull_request\n", encoding="utf-8")
            (base / "file/.github").mkdir()
            (base / "file/.github/workflows").write_text("on: pull_request\n", encoding="utf-8")
            (base / "linked-file/.github/workflows").mkdir(parents=True)
            (base / "linked-file/.github/workflows/verify.yml").symlink_to(base / "hosted/.github/workflows/verify.yml")
            (base / "linked-directory/.github").mkdir()
            (base / "linked-directory/.github/workflows").symlink_to(base / "hosted/.github/workflows")
            (base / "linked-parent/.github").symlink_to(base / "hosted/.github")
            (base / "broken/.github").mkdir()
            (base / "broken/.github/workflows").symlink_to(base / "absent")
            for name in ("plain", "empty"):
                self.assertEqual(zero_bill_scan.scan(base / name), [], name)
            for name in ("hosted", "nested", "file", "linked-file"):
                violations = zero_bill_scan.scan(base / name)
                self.assertEqual(len(violations), 1, name)
                self.assertIn("workflow files are forbidden", violations[0], name)
            for name in ("linked-directory", "linked-parent", "broken"):
                violations = zero_bill_scan.scan(base / name)
                self.assertEqual(violations, ["a linked .github or workflow directory is forbidden"], name)
        self.assertEqual(zero_bill_scan.scan(Path(__file__).resolve().parents[1]), [])


if __name__ == "__main__":
    unittest.main()

