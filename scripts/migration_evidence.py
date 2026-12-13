"""Run the migrations against a throw-away SQLite file and record the evidence.

Run:  python scripts/migration_evidence.py
Writes docs/migration.log (UTF-8) and exits non-zero when alembic fails.
"""
from __future__ import annotations

import os
import pathlib
import subprocess
import sys
import tempfile

ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from sqlalchemy import create_engine, inspect  # noqa: E402


def _run(url: str, *args: str) -> tuple[int, str]:
    env = {**os.environ, "SAI_DATABASE_URL": url}
    result = subprocess.run(
        [sys.executable, "-m", "alembic", *args],
        cwd=str(ROOT),
        env=env,
        capture_output=True,
        text=True,
        timeout=180,
    )
    output = (result.stdout + result.stderr).strip()
    return result.returncode, output


def main() -> int:
    workdir = pathlib.Path(tempfile.mkdtemp(prefix="sai-mig-"))
    database_path = workdir / "migration.db"
    url = "sqlite+pysqlite:///" + database_path.as_posix()
    lines: list[str] = ["database_url=" + url]
    failures = 0

    for title, args in (
        ("alembic upgrade head", ("upgrade", "head")),
        ("alembic current", ("current",)),
        ("alembic heads", ("heads",)),
    ):
        code, output = _run(url, *args)
        lines.append("## " + title)
        lines.extend(output.splitlines())
        lines.append(title.split()[1] + "_exit=" + str(code))
        failures += code

    engine = create_engine(url)
    try:
        tables = sorted(inspect(engine).get_table_names())
    finally:
        engine.dispose()
    lines.append("## schema check")
    lines.append("tables=" + str(len(tables)))
    lines.append(",".join(tables))
    lines.append("business_tables=" + str(len([name for name in tables if name.startswith("sai_")])))

    target = ROOT / "docs" / "migration.log"
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text("\n".join(lines) + "\n", encoding="utf-8")
    print("\n".join(lines))
    print("log_written=" + target.relative_to(ROOT).as_posix())
    return 1 if failures else 0


if __name__ == "__main__":
    raise SystemExit(main())
