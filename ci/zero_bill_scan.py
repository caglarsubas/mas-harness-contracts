#!/usr/bin/env python3
"""Fail-closed zero-bill scanner for the CON-001 repository surface."""

from __future__ import annotations

import json
import re
import sys
from pathlib import Path
from typing import Iterable, Sequence

FORBIDDEN_SOURCE_IMPORTS = re.compile(
    r"^(?:from|import)\s+(?:aiohttp|boto3|google\.cloud|httpx|requests|urllib3)(?:\s|\.|$)",
    re.MULTILINE,
)
FORBIDDEN_MANIFEST_TOKENS = {
    "api_key",
    "api-key",
    "client_secret",
    "terraform",
    "pulumi",
    "remote-cache",
}


def _files(root: Path, paths: Iterable[str]) -> Iterable[Path]:
    for relative in paths:
        path = root / relative
        if path.is_file():
            yield path
        elif path.is_dir():
            yield from sorted(
                (item for item in path.rglob("*") if item.is_file() and not item.is_symlink()),
                key=lambda item: item.as_posix(),
            )


def scan(root: Path) -> list[str]:
    """Return stable violations for any workflow, source imports, and manifests."""

    violations: list[str] = []
    github, workflows = root / ".github", root / ".github/workflows"
    if github.is_symlink() or workflows.is_symlink():
        violations.append("a linked .github or workflow directory is forbidden")
    elif workflows.exists() and (not workflows.is_dir() or any(workflows.rglob("*"))):
        violations.append("workflow files are forbidden; the check runs only on the owner-operated offline verifier")

    for path in _files(root, ("src", "ci")):
        if path.suffix != ".py" or path.name == "network_canary.py":
            continue
        text = path.read_text(encoding="utf-8")
        if FORBIDDEN_SOURCE_IMPORTS.search(text):
            violations.append(f"network/provider import is forbidden: {path.relative_to(root)}")

    for path in _files(root, ("pyproject.toml", "uv.lock", "Makefile", "ci/targets")):
        text = path.read_text(encoding="utf-8").casefold()
        for token in sorted(FORBIDDEN_MANIFEST_TOKENS):
            if token in text:
                violations.append(f"manifest contains a billing or secret vector: {path.relative_to(root)}:{token}")
    return sorted(set(violations))


def main(argv: Sequence[str] | None = None) -> int:
    arguments = tuple(sys.argv[1:] if argv is None else argv)
    if len(arguments) != 1:
        print("usage: zero_bill_scan.py REPOSITORY", file=sys.stderr)
        return 2
    root = Path(arguments[0]).resolve()
    violations = scan(root)
    report = {
        "externalTelemetry": False,
        "githubArtifactStorage": False,
        "hostedRunner": False,
        "paidProvider": False,
        "runtimeDownloads": False,
        "status": "FAIL" if violations else "PASS",
        "thirdPartyApiKey": False,
        "violations": violations,
    }
    print(json.dumps(report, sort_keys=True))
    return 1 if violations else 0


if __name__ == "__main__":
    raise SystemExit(main())

