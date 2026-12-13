"""Alembic migrations build the schema from an empty database."""
from __future__ import annotations

import os
import pathlib
import subprocess
import sys

from sqlalchemy import create_engine
from sqlalchemy import inspect as sa_inspect

REPO_ROOT = pathlib.Path(__file__).resolve().parents[1]
EXPECTED_TABLES = {
    "sai_lead",
    "sai_dedup_run",
    "sai_dedup_candidate",
    "sai_dedup_exclusion",
    "sai_dedup_task",
    "sai_dedup_review_task",
    "sai_merge_request",
    "sai_lead_relation",
    "sai_audit_log",
}


def _alembic(tmp_path, *args):
    url = "sqlite+pysqlite:///" + (tmp_path / "migration.db").as_posix()
    env = {**os.environ, "SAI_DATABASE_URL": url, "PYTHONPATH": str(REPO_ROOT)}
    result = subprocess.run(
        [sys.executable, "-m", "alembic", *args],
        cwd=str(REPO_ROOT),
        env=env,
        capture_output=True,
        text=True,
        timeout=120,
    )
    return result, url


def test_upgrade_head_creates_the_schema(tmp_path) -> None:
    result, url = _alembic(tmp_path, "upgrade", "head")
    assert result.returncode == 0, result.stderr
    engine = create_engine(url)
    try:
        inspector = sa_inspect(engine)
        tables = set(inspector.get_table_names())
        assert EXPECTED_TABLES <= tables
        columns = {column["name"] for column in inspector.get_columns("sai_dedup_exclusion")}
        assert {
            "id",
            "org_id",
            "site_id",
            "lead_id_a",
            "lead_id_b",
            "reason",
            "created_at",
            "created_by",
            "updated_at",
            "deleted_at",
        } <= columns
        unique = {item["name"] for item in inspector.get_unique_constraints("sai_dedup_exclusion")}
        assert "uq_sai_dedup_exclusion_pair" in unique
        candidate_unique = {
            item["name"] for item in inspector.get_unique_constraints("sai_dedup_candidate")
        }
        assert "uq_sai_dedup_candidate_pair" in candidate_unique
    finally:
        engine.dispose()


def test_downgrade_to_base_drops_dedup_tables(tmp_path) -> None:
    result, url = _alembic(tmp_path, "upgrade", "head")
    assert result.returncode == 0, result.stderr
    result, _ = _alembic(tmp_path, "downgrade", "base")
    assert result.returncode == 0, result.stderr
    engine = create_engine(url)
    try:
        tables = set(sa_inspect(engine).get_table_names())
        assert "sai_lead" not in tables
        assert "sai_dedup_candidate" not in tables
    finally:
        engine.dispose()


def test_single_head_revision(tmp_path) -> None:
    result, _ = _alembic(tmp_path, "heads")
    assert result.returncode == 0, result.stderr
    assert "0002_dedup_core" in result.stdout
    assert result.stdout.count("(head)") == 1
