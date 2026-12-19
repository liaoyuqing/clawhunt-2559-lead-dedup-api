"""Record Alembic migration evidence on PostgreSQL 16 or a throw-away SQLite file.

Run:  python scripts/migration_evidence.py [--log docs/migration.log]

* ``SAI_DATABASE_URL`` set to a PostgreSQL URL: the migrations run against that
  database (the dedicated test database) and ``select version()`` is recorded.
* otherwise a throw-away SQLite file is created, as in the first delivery.

The log covers: upgrade head, current, heads, schema and unique constraints,
downgrade base, the empty schema after the downgrade, and a repeat upgrade.
Exits non-zero when any alembic step fails.
"""
from __future__ import annotations

import argparse
import os
import pathlib
import subprocess
import sys
import tempfile

ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from sqlalchemy import create_engine, inspect, text  # noqa: E402
from sqlalchemy.engine import make_url  # noqa: E402

from app.models import Base  # noqa: E402

UNIQUE_CONSTRAINTS = (
    ("sai_dedup_exclusion", "uq_sai_dedup_exclusion_pair"),
    ("sai_dedup_candidate", "uq_sai_dedup_candidate_pair"),
)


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


def _schema_lines(url: str) -> list[str]:
    engine = create_engine(url)
    try:
        inspector = inspect(engine)
        tables = sorted(inspector.get_table_names())
        lines = ["tables=" + str(len(tables)), ",".join(tables)]
        lines.append("business_tables=" + str(len([name for name in tables if name.startswith("sai_")])))
        for table, expected in UNIQUE_CONSTRAINTS:
            if table not in tables:
                lines.append("unique_constraint=" + table + ":" + expected + ":absent")
                continue
            found = {item["name"]: item["column_names"] for item in inspector.get_unique_constraints(table)}
            columns = found.get(expected)
            if columns is None:
                lines.append("unique_constraint=" + table + ":" + expected + ":missing")
            else:
                lines.append("unique_constraint=" + table + ":" + expected + "(" + ",".join(columns) + ")")
        if "sai_lead" in tables:
            for item in inspector.get_indexes("sai_lead"):
                if "normalized_name" in item["column_names"]:
                    lines.append("index=sai_lead:" + item["name"] + "(" + ",".join(item["column_names"]) + ")")
        return lines
    finally:
        engine.dispose()


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--log", default="docs/migration.log")
    args = parser.parse_args()

    override = os.environ.get("SAI_DATABASE_URL", "").strip()
    using_postgres = override.lower().startswith(("postgresql", "postgres"))
    if using_postgres:
        url = override
        backend = "postgresql"
    else:
        workdir = pathlib.Path(tempfile.mkdtemp(prefix="sai-mig-"))
        url = "sqlite+pysqlite:///" + (workdir / "migration.db").as_posix()
        backend = "sqlite"

    lines: list[str] = ["backend=" + backend]
    database = make_url(url).database or ""
    lines.append("database=" + (database if using_postgres else "<throw-away sqlite file>"))
    failures = 0

    engine = create_engine(url)
    try:
        if using_postgres:
            with engine.connect() as connection:
                lines.append("select version(): " + connection.execute(text("select version()")).scalar_one())
        # Deterministic start: remove the known tables and Alembic bookkeeping first.
        Base.metadata.drop_all(engine, checkfirst=True)
        with engine.begin() as connection:
            connection.execute(text("DROP TABLE IF EXISTS alembic_version"))
    finally:
        engine.dispose()

    for title, argv, label in (
        ("alembic upgrade head", ("upgrade", "head"), "upgrade_exit"),
        ("alembic current", ("current",), "current_exit"),
        ("alembic heads", ("heads",), "heads_exit"),
    ):
        code, output = _run(url, *argv)
        lines.append("## " + title)
        lines.extend(output.splitlines())
        lines.append(label + "=" + str(code))
        failures += code

    lines.append("## schema check (after upgrade head)")
    lines.extend(_schema_lines(url))

    code, output = _run(url, "downgrade", "base")
    lines.append("## alembic downgrade base")
    lines.extend(output.splitlines())
    lines.append("downgrade_exit=" + str(code))
    failures += code

    lines.append("## schema check (after downgrade base)")
    lines.extend(_schema_lines(url))

    code, output = _run(url, "upgrade", "head")
    lines.append("## alembic upgrade head (repeat after downgrade)")
    lines.extend(output.splitlines())
    lines.append("repeat_upgrade_exit=" + str(code))
    failures += code

    code, output = _run(url, "current")
    lines.append("## alembic current (after repeat upgrade)")
    lines.extend(output.splitlines())
    lines.append("final_current_exit=" + str(code))
    failures += code

    target = ROOT / args.log
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text("\n".join(lines) + "\n", encoding="utf-8")
    print("\n".join(lines))
    print("log_written=" + args.log)
    return 1 if failures else 0


if __name__ == "__main__":
    raise SystemExit(main())
