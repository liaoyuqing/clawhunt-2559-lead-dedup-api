"""Repository hygiene scan (same rules as tests/test_hygiene.py).

Run:  python scripts/hygiene_scan.py [--log docs/hygiene-scan.log]
Writes the same report (UTF-8) and exits non-zero when anything is found.
"""
from __future__ import annotations

import argparse
import pathlib
import re

ROOT = pathlib.Path(__file__).resolve().parents[1]
SKIP_DIRS = {".git", ".venv", "venv", "__pycache__", ".pytest_cache", ".mypy_cache", "htmlcov", ".ruff_cache"}
SKIP_FILES = {"docs/hygiene-scan.log", "docs/test-run.log"}
TEXT_SUFFIXES = {
    ".py", ".md", ".txt", ".ini", ".toml", ".cfg", ".json", ".csv",
    ".log", ".mako", ".yaml", ".yml", ".sh",
}

RULES = {
    "credential_prefix": ["cph" + "_", "gho" + "_", "ghp" + "_"],
    "bearer_header": ["Authorization: Bear" + "er"],
    "loopback_host": ["local" + "host", "127.0." + "0.1"],
    "reserved_word": ["place" + "holder", "占" + "位"],
    "todo_marker": ["TO" + "DO"],
    "triple_x": ["x" + "xx"],
}
HEX40 = re.compile(r"\b[0-9a-f]{40}\b")
BARE_IP = re.compile(r"(?<![\d.])(?:\d{1,3}\.){3}\d{1,3}(?![\d.])")


def iter_files():
    for path in sorted(ROOT.rglob("*")):
        if not path.is_file() or any(part in SKIP_DIRS for part in path.parts):
            continue
        relative = path.relative_to(ROOT).as_posix()
        if relative in SKIP_FILES or path.suffix.lower() not in TEXT_SUFFIXES:
            continue
        yield path


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--log", default="")
    args = parser.parse_args()

    findings: list[str] = []
    report: list[str] = []
    scanned = 0
    for path in iter_files():
        scanned += 1
        relative = path.relative_to(ROOT).as_posix()
        text = path.read_text(encoding="utf-8", errors="ignore")
        for rule, tokens in RULES.items():
            for token in tokens:
                if token in text:
                    findings.append(relative + " rule=" + rule)
        if HEX40.search(text):
            findings.append(relative + " rule=long_sha")
        if BARE_IP.search(text):
            findings.append(relative + " rule=bare_ipv4")
    for rule in list(RULES) + ["long_sha", "bare_ipv4"]:
        count = len([item for item in findings if item.endswith("rule=" + rule)])
        report.append("rule=" + rule + " hits=" + str(count))
    report.append("files_scanned=" + str(scanned))
    if findings:
        report.extend("FINDING " + item for item in findings)
        report.append("RESULT=FINDINGS")
    else:
        report.append("RESULT=CLEAN")

    text = "\n".join(report)
    print(text)
    if args.log:
        target = ROOT / args.log
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(text + "\n", encoding="utf-8")
        print("log_written=" + args.log)
    return 1 if findings else 0


if __name__ == "__main__":
    raise SystemExit(main())
