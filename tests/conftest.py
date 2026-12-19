"""Shared fixtures: isolated schema, app, client and seed data.

Database selection:

* ``SAI_DATABASE_URL`` unset (or a non-PostgreSQL URL): every test gets its own
  in-memory SQLite database, exactly as before.
* ``SAI_DATABASE_URL`` set to a ``postgresql+psycopg://`` URL: every test runs
  against that PostgreSQL database.  The schema is dropped and rebuilt from the
  SQLAlchemy metadata before each test and dropped again afterwards, so tests
  stay isolated on the shared database.  The migration tests drive Alembic
  upgrade/downgrade against the same URL (see ``tests/test_migration.py``).
"""
from __future__ import annotations

import os

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, text
from sqlalchemy.engine import make_url
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.config import Settings
from app.main import create_app
from app.models import Base

TEST_DATABASE_URL = os.environ.get("SAI_DATABASE_URL", "").strip()
USING_POSTGRES = TEST_DATABASE_URL.lower().startswith(("postgresql", "postgres"))

SALES_HEADERS = {"X-Actor-Id": "sales-rep-014", "X-Actor-Role": "sales_rep"}
SUPERVISOR_HEADERS = {"X-Actor-Id": "duty-supervisor-02", "X-Actor-Role": "supervisor"}

BASE_LEAD = {
    "company_name": "星澜智造科技（昆山）有限公司",
    "credit_code": "91320583MA1XK9L20A",
    "contact_phone": "0512-5700 1234",
    "contact_email": "contact@xinglan-robot.example",
    "website_domain": "xinglan-robot.example",
    "address": "昆山市高新区示例大道 18 号",
    "parent_group_id": "XG-1001",
    "owner_id": "sales-rep-014",
}

SIGNED_TARGET = {
    "company_name": "恒益精密部件（苏州）有限公司",
    "credit_code": "91320505MA2YQ7T31B",
    "contact_phone": "0512-6800 2200",
    "contact_email": "qa@hengyi-parts.example",
    "website_domain": "hengyi-parts.example",
    "address": "苏州市吴中区示例路 6 号",
    "customer_status": "signed",
    "parent_group_id": "HY-2001",
}


def lead_payload(**overrides) -> dict:
    payload = {
        "company_name": "示例企业（昆山）有限公司",
        "credit_code": None,
        "contact_phone": None,
        "contact_email": None,
        "website_domain": None,
        "address": None,
        "parent_group_id": None,
        "customer_status": "prospect",
        "owner_id": "sales-rep-014",
        "source": "manual",
    }
    payload.update(overrides)
    return payload


_SERVER_VERSION: str | None = None


def _testing_database_url() -> str:
    if USING_POSTGRES:
        return TEST_DATABASE_URL
    return "sqlite+pysqlite:///:memory:"


def _drop_everything(engine) -> None:
    """Remove the business schema and Alembic's bookkeeping table."""
    Base.metadata.drop_all(engine, checkfirst=True)
    with engine.begin() as connection:
        connection.execute(text("DROP TABLE IF EXISTS alembic_version"))


@pytest.fixture(scope="session", autouse=True)
def _database_session_banner():
    """Connect once when PostgreSQL is selected and record its version."""
    global _SERVER_VERSION
    if USING_POSTGRES:
        probe = create_engine(TEST_DATABASE_URL, future=True, pool_pre_ping=True)
        try:
            with probe.connect() as connection:
                _SERVER_VERSION = connection.execute(text("select version()")).scalar_one()
        finally:
            probe.dispose()
    yield


def pytest_terminal_summary(terminalreporter, exitstatus, config) -> None:
    """Make the database backend and server version visible in the test log."""
    if not USING_POSTGRES:
        return
    terminalreporter.write_sep("-", "SAI test database")
    terminalreporter.write_line(
        "backend=postgresql driver=" + make_url(TEST_DATABASE_URL).drivername
    )
    terminalreporter.write_line("select version(): " + str(_SERVER_VERSION))
    terminalreporter.write_line("isolation=drop + create schema per test")


@pytest.fixture()
def settings() -> Settings:
    return Settings(
        database_url=_testing_database_url(),
        org_id="org-test-space",
        site_id="site-test-a",
        defer_days=7,
        fuzzy_threshold=0.72,
    )


@pytest.fixture()
def engine():
    if USING_POSTGRES:
        eng = create_engine(TEST_DATABASE_URL, future=True, pool_pre_ping=True)
        _drop_everything(eng)
        Base.metadata.create_all(eng)
        try:
            yield eng
        finally:
            try:
                _drop_everything(eng)
            finally:
                eng.dispose()
        return
    eng = create_engine(
        "sqlite+pysqlite:///:memory:",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
        future=True,
    )
    Base.metadata.create_all(eng)
    yield eng
    eng.dispose()


@pytest.fixture()
def session_factory(engine):
    return sessionmaker(bind=engine, expire_on_commit=False, autoflush=False, future=True)


@pytest.fixture()
def app(settings, session_factory):
    return create_app(settings=settings, session_factory=session_factory)


@pytest.fixture()
def client(app):
    with TestClient(app) as test_client:
        yield test_client


@pytest.fixture()
def db(session_factory):
    session = session_factory()
    try:
        yield session
    finally:
        session.close()


def create(client: TestClient, payload: dict, headers: dict | None = None) -> dict:
    response = client.post("/api/sai/leads", json=payload, headers=headers or SALES_HEADERS)
    assert response.status_code == 201, response.text
    return response.json()


def seed_duplicate_pool(client: TestClient) -> dict:
    """Create the baseline lead plus one candidate per tier (all fictional)."""
    base = create(client, lead_payload(**BASE_LEAD))
    base_id = base["lead_id"]

    exact = create(
        client,
        lead_payload(**{**BASE_LEAD, "contact_phone": "0512-5700 9999"}),
    )
    same_name = create(
        client,
        lead_payload(
            company_name="星澜智造科技昆山有限公司",
            contact_phone="0512-5700 8001",
            contact_email="ops@xinglan-branch.example",
            website_domain="xinglan-branch.example",
            address="昆山市高新区示例大道 19 号",
        ),
    )
    same_phone = create(
        client,
        lead_payload(
            company_name="星澜智造设备（昆山）有限公司",
            contact_phone="0512-5700 1234",
            contact_email="service@xinglan-equip.example",
            website_domain="xinglan-equip.example",
        ),
    )
    affiliated = create(
        client,
        lead_payload(
            company_name="星澜控股（苏州）有限公司",
            contact_phone="0512-6500 7788",
            contact_email="bd@xinglan-holdings.example",
            website_domain="xinglan-holdings.example",
            parent_group_id="XG-1001",
        ),
    )
    ai_upgrade = create(
        client,
        lead_payload(
            company_name="星澜智造科技昆山园区有限公司",
            contact_phone="0512-5700 6600",
            contact_email="park@xinglan-park.example",
            website_domain="xinglan-park.example",
        ),
    )
    fuzzy = create(
        client,
        lead_payload(
            company_name="星澜智造机械（昆山）有限公司",
            contact_phone="0512-5700 3322",
            contact_email="sales@xinglan-machine.example",
            website_domain="xinglan-machine.example",
        ),
    )
    unrelated = create(client, lead_payload(company_name="星海智造科技有限公司"))
    return {
        "base_id": base_id,
        "base": base,
        "exact_id": exact["lead_id"],
        "same_name_id": same_name["lead_id"],
        "same_phone_id": same_phone["lead_id"],
        "affiliated_id": affiliated["lead_id"],
        "ai_upgrade_id": ai_upgrade["lead_id"],
        "fuzzy_id": fuzzy["lead_id"],
        "unrelated_id": unrelated["lead_id"],
    }


def scan(client: TestClient, lead_id: str, headers: dict | None = None) -> dict:
    response = client.post("/api/sai/leads/" + lead_id + "/dedup", headers=headers or SALES_HEADERS)
    assert response.status_code == 200, response.text
    return response.json()


def duplicates(client: TestClient, lead_id: str, headers: dict | None = None) -> dict:
    response = client.get("/api/sai/leads/" + lead_id + "/duplicates", headers=headers or SALES_HEADERS)
    assert response.status_code == 200, response.text
    return response.json()
