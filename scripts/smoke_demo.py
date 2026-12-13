"""End-to-end smoke walkthrough against a throw-away SQLite database.

Run:  python scripts/smoke_demo.py [--log docs/api-walkthrough.log]
Each step prints the real request/response values and also writes the same log
(UTF-8); the script exits non-zero on any mismatch, so the log doubles as
reproducible evidence.
"""
from __future__ import annotations

import argparse
import json
import pathlib
import shutil
import sys
import tempfile

ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from fastapi.testclient import TestClient  # noqa: E402

from app.config import Settings  # noqa: E402
from app.db import build_engine, build_session_factory  # noqa: E402
from app.main import create_app  # noqa: E402
from app.models import Base  # noqa: E402

SALES = {"X-Actor-Id": "sales-rep-014", "X-Actor-Role": "sales_rep"}
SUPERVISOR = {"X-Actor-Id": "duty-supervisor-02", "X-Actor-Role": "supervisor"}
OUT: list[str] = []


def say(text: str = "") -> None:
    print(text)
    OUT.append(text)


def dump(value) -> str:
    return json.dumps(value, ensure_ascii=False)


def expect(condition: bool, message: str) -> None:
    if not condition:
        say("FAIL " + message)
        raise SystemExit(1)


def build_client(database_url: str) -> TestClient:
    settings = Settings(database_url=database_url, org_id="org-demo-space", site_id="site-demo-a")
    engine = build_engine(database_url)
    Base.metadata.create_all(engine)
    app = create_app(settings=settings, session_factory=build_session_factory(engine))
    return TestClient(app)


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--log", default="")
    args = parser.parse_args()

    workdir = pathlib.Path(tempfile.mkdtemp(prefix="sai-dedup-demo-"))
    database_url = "sqlite+pysqlite:///" + (workdir / "demo.db").as_posix()
    client = build_client(database_url)
    say("database_url=" + database_url)

    base_lead = {
        "company_name": "星澜智造科技（昆山）有限公司",
        "credit_code": "91320583MA1XK9L20A",
        "contact_phone": "0512-5700 1234",
        "contact_email": "contact@xinglan-robot.example",
        "website_domain": "xinglan-robot.example",
        "address": "昆山市高新区示例大道 18 号",
        "parent_group_id": "XG-1001",
        "owner_id": "sales-rep-014",
    }

    say("")
    say("STEP 01 create lead, dedup.status expected no_duplicates")
    created = client.post("/api/sai/leads", json=base_lead, headers=SALES)
    expect(created.status_code == 201, "lead create status")
    body = created.json()
    lead_id = body["lead_id"]
    say("  HTTP=" + str(created.status_code) + " lead_id=" + lead_id)
    say("  dedup=" + dump({"status": body["dedup"]["status"], "candidates": body["dedup"]["candidate_count"]}))
    expect(body["dedup"]["status"] == "no_duplicates", "first lead should not recall anything")

    def add_lead(payload: dict) -> dict:
        response = client.post("/api/sai/leads", json=payload, headers=SALES)
        expect(response.status_code == 201, "seed lead create: " + response.text)
        return response.json()

    say("")
    say("STEP 02 seed one fictional lead per recall tier")
    exact = add_lead({**base_lead, "contact_phone": "0512-5700 9999"})
    same_name = add_lead(
        {
            "company_name": "星澜智造科技昆山有限公司",
            "contact_phone": "0512-5700 8001",
            "contact_email": "ops@xinglan-branch.example",
            "website_domain": "xinglan-branch.example",
            "address": "昆山市高新区示例大道 19 号",
        }
    )
    same_phone = add_lead(
        {
            "company_name": "星澜智造设备（昆山）有限公司",
            "contact_phone": "0512-5700 1234",
            "contact_email": "service@xinglan-equip.example",
            "website_domain": "xinglan-equip.example",
        }
    )
    affiliated = add_lead(
        {
            "company_name": "星澜控股（苏州）有限公司",
            "contact_phone": "0512-6500 7788",
            "contact_email": "bd@xinglan-holdings.example",
            "website_domain": "xinglan-holdings.example",
            "parent_group_id": "XG-1001",
        }
    )
    ai_upgrade = add_lead(
        {
            "company_name": "星澜智造科技昆山园区有限公司",
            "contact_phone": "0512-5700 6600",
            "contact_email": "park@xinglan-park.example",
            "website_domain": "xinglan-park.example",
        }
    )
    fuzzy = add_lead(
        {
            "company_name": "星澜智造机械（昆山）有限公司",
            "contact_phone": "0512-5700 3322",
            "contact_email": "sales@xinglan-machine.example",
            "website_domain": "xinglan-machine.example",
        }
    )
    add_lead({"company_name": "星海智造科技有限公司"})
    say("  seeded exact/same_name/same_phone/affiliated/ai_upgrade/fuzzy + one unrelated lead")

    say("")
    say("STEP 03 POST /api/sai/leads/{lead_id}/dedup, AI pass must be queued")
    scan = client.post("/api/sai/leads/" + lead_id + "/dedup", headers=SALES)
    expect(scan.status_code == 200, "scan status")
    scan_body = scan.json()
    say("  HTTP=" + str(scan.status_code) + " status=" + scan_body["status"] + " task_id=" + str(scan_body["task_id"]))
    say("  counts=" + dump({"candidates": scan_body["candidate_count"], "ai_needed": scan_body["ai_needed_count"]}))
    expect(scan_body["status"] == "queued", "fuzzy candidates should queue the AI pass")
    task = client.get("/api/sai/dedup/tasks/" + scan_body["task_id"], headers=SALES).json()
    say("  task=" + dump({"status": task["status"], "attempts": task["attempts"]}))
    expect(task["status"] == "done", "queued lead_dedup task should finish in-process")

    say("")
    say("STEP 04 GET duplicates, tier order exact, same_entity, affiliated, uncertain")
    listed = client.get("/api/sai/leads/" + lead_id + "/duplicates", headers=SALES).json()
    say("  total=" + str(listed["total"]) + " counts=" + dump(listed["counts"]))
    for item in listed["items"]:
        say(
            "  - "
            + item["tier"]
            + " | "
            + item["company_name"]
            + " | ai="
            + str(item["ai_status"])
            + "/",
        )
        say(
            "      ai_relation="
            + str(item["ai_relation"])
            + " conf="
            + str(item["ai_confidence"]),
        )
    tiers = [item["tier"] for item in listed["items"]]
    rank = {"exact": 0, "same_entity": 1, "affiliated": 2, "uncertain": 3}
    expect([rank[tier] for tier in tiers] == sorted(rank[tier] for tier in tiers), "tier order")
    expect(listed["total"] == 6, "six candidates after AI merge")
    expect(listed["counts"] == {"exact": 1, "same_entity": 3, "affiliated": 1, "uncertain": 1}, "tier counts")

    def pair(candidate_lead_id: str) -> dict:
        return next(item for item in listed["items"] if item["candidate_lead_id"] == candidate_lead_id)

    exact_item = pair(exact["lead_id"])
    upgraded = pair(ai_upgrade["lead_id"])
    say("  exact rule_hits=" + dump(exact_item["rule_hits"]))
    say(
        "  ai_upgrade rule="
        + upgraded["rule_relation"]
        + " -> tier="
        + upgraded["tier"]
        + " ai="
        + str(upgraded["ai_relation"]),
    )
    expect(exact_item["tier"] == "exact", "credit code match must rank exact")
    expect(upgraded["tier"] == "same_entity", "AI pass upgrades the 0.92 pair")

    def resolve(candidate_id: str, payload: dict, headers: dict = SALES) -> dict:
        response = client.post(
            "/api/sai/leads/" + lead_id + "/duplicates/" + candidate_id + "/resolve",
            json=payload,
            headers=headers,
        )
        expect(response.status_code == 200, "resolve " + payload["action"] + ": " + response.text)
        return response.json()

    say("")
    say("STEP 05 resolve merge (L1) submits a CRM merge request")
    merged = resolve(pair(same_name["lead_id"])["candidate_id"], {"action": "merge", "note": "同一主体"})
    say("  " + dump({"status": merged["status"], "level": merged["review_level"], "crm": merged["crm_request_id"]}))
    expect(merged["status"] == "resolved" and merged["review_level"] == "L1", "L1 merge")
    expect(merged["crm_request_id"].startswith("crm-mrg-"), "CRM stub request id")

    say("")
    say("STEP 06 resolve link creates an affiliated relation")
    linked = resolve(pair(affiliated["lead_id"])["candidate_id"], {"action": "link", "note": "同一集团"})
    say("  " + dump({"status": linked["status"], "action": linked["action"]}))

    say("")
    say("STEP 07 resolve not_duplicate writes the exclusion pair")
    excluded = resolve(pair(same_phone["lead_id"])["candidate_id"], {"action": "not_duplicate", "note": "同名不同主体"})
    say("  " + dump({"status": excluded["status"], "action": excluded["action"]}))

    say("")
    say("STEP 08 resolve later defers the pair for seven days")
    deferred = resolve(pair(fuzzy["lead_id"])["candidate_id"], {"action": "later"})
    say("  " + dump({"status": deferred["status"], "until": deferred["deferred_until"]}))
    expect(deferred["status"] == "deferred", "later defers")

    say("")
    say("STEP 09 remaining list and audit trail")
    remaining = client.get("/api/sai/leads/" + lead_id + "/duplicates", headers=SALES).json()
    say("  remaining total=" + str(remaining["total"]) + " tiers=" + dump([item["tier"] for item in remaining["items"]]))
    expect(remaining["total"] == 2, "exact pair and AI-upgraded pair remain open")
    audit = client.get("/api/sai/leads/" + lead_id + "/dedup/audit", headers=SALES).json()
    actions = [entry["action"] for entry in audit["items"]]
    say("  audit actions=" + dump(actions))
    for action in ("dedup.scan", "resolve.merge", "resolve.link", "resolve.not_duplicate", "resolve.later"):
        expect(action in actions, "audit action " + action)

    say("")
    say("STEP 10 L2 gate: merge against a signed customer needs supervisor approval")
    signed = add_lead(
        {
            "company_name": "恒益精密部件（苏州）有限公司",
            "credit_code": "91320505MA2YQ7T31B",
            "contact_phone": "0512-6800 2200",
            "contact_email": "qa@hengyi-parts.example",
            "website_domain": "hengyi-parts.example",
            "address": "苏州市吴中区示例路 6 号",
            "customer_status": "signed",
            "parent_group_id": "HY-2001",
        }
    )
    prospect = add_lead(
        {
            "company_name": "恒益精密部件苏州有限公司",
            "contact_phone": "0512-6800 2211",
            "contact_email": "sales@hengyi-suzhou.example",
            "website_domain": "hengyi-suzhou.example",
        }
    )
    prospect_list = client.get("/api/sai/leads/" + prospect["lead_id"] + "/duplicates", headers=SALES).json()
    expect(prospect_list["total"] == 1, "signed customer recalled for the prospect")
    pending = client.post(
        "/api/sai/leads/"
        + prospect["lead_id"]
        + "/duplicates/"
        + prospect_list["items"][0]["candidate_id"]
        + "/resolve",
        json={"action": "merge"},
        headers=SALES,
    ).json()
    say("  merge -> " + dump({"status": pending["status"], "level": pending["review_level"], "task": pending["review_task_id"]}))
    expect(pending["status"] == "pending_review", "signed merge escalates to L2")
    expect(pending["crm_request_id"] is None, "no CRM request before approval")

    say("")
    say("STEP 11 supervisor approves, CRM merge request is submitted")
    decision = client.post(
        "/api/sai/dedup/review-tasks/" + pending["review_task_id"] + "/decision",
        json={"decision": "approve", "note": "主管核验通过"},
        headers=SUPERVISOR,
    )
    expect(decision.status_code == 200, "approve status: " + decision.text)
    decision_body = decision.json()
    say("  " + dump({"status": decision_body["status"], "candidate": decision_body["candidate_status"], "crm": decision_body["crm_request_id"]}))
    expect(decision_body["status"] == "approved", "approval")
    expect(decision_body["crm_request_id"].startswith("crm-mrg-"), "CRM id after approval")
    after = client.get("/api/sai/leads/" + prospect["lead_id"] + "/duplicates", headers=SALES).json()
    say("  prospect duplicates after approval=" + str(after["total"]))
    expect(after["total"] == 0, "resolved pair leaves the list")

    say("")
    say("RESULT=SMOKE_OK")
    if args.log:
        target = ROOT / args.log
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text("\n".join(OUT) + "\n", encoding="utf-8")
        print("log_written=" + args.log)
    shutil.rmtree(workdir, ignore_errors=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
