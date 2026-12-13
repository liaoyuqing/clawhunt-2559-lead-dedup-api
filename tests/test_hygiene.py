"""Repository hygiene: forbidden tokens, credentials and reserved text."""
from __future__ import annotations

import re
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
SKIP_DIRS = {".git", ".venv", "venv", "__pycache__", ".pytest_cache", ".mypy_cache", "htmlcov", ".ruff_cache"}
SKIP_FILES = {"docs/hygiene-scan.log", "docs/test-run.log"}
TEXT_SUFFIXES = {
    ".py",
    ".md",
    ".txt",
    ".ini",
    ".toml",
    ".cfg",
    ".json",
    ".csv",
    ".log",
    ".mako",
    ".yaml",
    ".yml",
    ".sh",
}
BANNED_TOKENS = [
    "cph" + "_",
    "gho" + "_",
    "ghp" + "_",
    "Authorization: Bear" + "er",
    "local" + "host",
    "127.0." + "0.1",
    "place" + "holder",
    "占" + "位",
    "TO" + "DO",
    "x" + "xx",
]
HEX40 = re.compile(r"\b[0-9a-f]{40}\b")
BARE_IP = re.compile(r"(?<![\d.])(?:\d{1,3}\.){3}\d{1,3}(?![\d.])")


def _iter_files():
    for path in sorted(REPO_ROOT.rglob("*")):
        if not path.is_file():
            continue
        if any(part in SKIP_DIRS for part in path.parts):
            continue
        if path.relative_to(REPO_ROOT).as_posix() in SKIP_FILES:
            continue
        if path.suffix.lower() in TEXT_SUFFIXES:
            yield path


def test_no_forbidden_tokens_in_repository() -> None:
    findings = []
    for path in _iter_files():
        relative = path.relative_to(REPO_ROOT).as_posix()
        text = path.read_text(encoding="utf-8", errors="ignore")
        for token in BANNED_TOKENS:
            if token in text:
                findings.append(relative + " -> " + token)
        for match in HEX40.finditer(text):
            findings.append(relative + " -> 40-hex:" + match.group(0)[:8])
        for match in BARE_IP.finditer(text):
            findings.append(relative + " -> ip:" + match.group(0))
    assert findings == [], "\n".join(findings)


def test_no_env_file_is_committed() -> None:
    assert not (REPO_ROOT / ".env").exists()


def test_readme_documents_the_integration_points() -> None:
    readme = (REPO_ROOT / "README.md").read_text(encoding="utf-8")
    for marker in ("S2-CRM", "S2-IAM", "S2-AUDIT", "S5-GW"):
        assert marker in readme
    for endpoint in (
        "POST /api/sai/leads/{lead_id}/dedup",
        "GET /api/sai/leads/{lead_id}/duplicates",
        "POST /api/sai/leads/{lead_id}/duplicates/{candidate_id}/resolve",
    ):
        assert endpoint in readme
    assert "sai_dedup_exclusion" in readme
    assert "SAI_DATABASE_URL" in readme


def test_evidence_files_are_present() -> None:
    expected = [
        "docs/openapi.json",
        "docs/api-walkthrough.log",
        "docs/migration.log",
        "docs/hygiene-scan.log",
        "docs/evidence/ac-matrix.csv",
        "docs/clean-run.log",
    ]
    missing = [relative for relative in expected if not (REPO_ROOT / relative).exists()]
    assert missing == []
