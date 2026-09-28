"""Auth, RBAC, tickets and the closed-loop KB workflow. Uses a temp workspace DB and temp KB-additions file."""
import csv
import time

import pytest
from fastapi.testclient import TestClient

from app.core.config import get_settings
from app.workspace import deps, service
from app.workspace.auth import hash_password, jwt_decode, jwt_encode, verify_password
from app.workspace.store import WorkspaceStore

PW = get_settings().demo_engineer_password.get_secret_value()
ADMIN_PW = get_settings().demo_admin_password.get_secret_value()


def test_password_hashing():
    h = hash_password("s3cret-pass")
    assert h.startswith("pbkdf2_sha256$") and verify_password("s3cret-pass", h) and not verify_password("nope", h)
    assert hash_password("same") != hash_password("same")  # salted


def test_jwt_roundtrip_tamper_and_expiry():
    tok = jwt_encode({"sub": "u", "role": "engineer"}, "k", ttl_s=60)
    assert jwt_decode(tok, "k")["sub"] == "u"
    assert jwt_decode(tok, "other-key") is None
    head, pay, sig = tok.split(".")
    assert jwt_decode(f"{head}.{pay}x.{sig}", "k") is None
    assert jwt_decode(jwt_encode({"sub": "u"}, "k", ttl_s=-1), "k") is None


@pytest.fixture(scope="module")
def client(engine, tmp_path_factory):
    tmp = tmp_path_factory.mktemp("ws")
    ws = WorkspaceStore(tmp / "workspace.db")
    ws.ensure_user("admin", ADMIN_PW, "admin", "KB Admin", "KM")
    ws.ensure_user("l1.engineer", PW, "engineer", "L1", "Service Desk (L1)", "L1")
    ws.ensure_user("l2.engineer", PW, "engineer", "L2", "SRE", "L2")
    ws.ensure_user("l3.engineer", PW, "engineer", "L3", "Engineering", "L3")
    deps._ws = ws
    from app.main import app
    with TestClient(app) as c:
        yield c
    deps._ws = None


def login(c, user, pw):
    r = c.post("/auth/login", json={"username": user, "password": pw})
    assert r.status_code == 200, r.text
    return {"Authorization": f"Bearer {r.json()['access_token']}"}


def test_login_rbac_and_throttle(client):
    assert client.post("/auth/login", json={"username": "l1.engineer", "password": "wrong"}).status_code == 401
    eng = login(client, "l1.engineer", PW)
    assert client.get("/auth/me", headers=eng).json()["role"] == "engineer"
    assert client.get("/api/v1/admin/overview", headers=eng).status_code == 403
    assert client.get("/api/v1/feedback/summary", headers=eng).status_code == 403
    assert client.post("/api/v1/search", headers=eng, json={"query": "db timeout"}).status_code == 200
    assert client.post("/api/v1/search", headers={"Authorization": "Bearer forged.token.value"}, json={"query": "x"}).status_code == 401
    for _ in range(5):
        client.post("/auth/login", json={"username": "ghost", "password": "bad"})
    assert client.post("/auth/login", json={"username": "ghost", "password": "bad"}).status_code == 429


def test_ticket_lifecycle_and_kb_learning(client, tmp_path, monkeypatch):
    kb_copy = tmp_path / "incident_kb_1000.csv"
    kb_copy.write_text("")  # only its folder matters: kb_additions.csv is written next to it
    s = get_settings().model_copy(update={"kb_path": kb_copy})
    monkeypatch.setattr(service, "get_settings", lambda: s)
    started = []
    monkeypatch.setattr(service.reindex_job, "start", lambda trigger, force=False: started.append(trigger) or {"state": "running"})

    eng = login(client, "l1.engineer", PW)
    t = client.post("/api/v1/tickets", headers=eng, json={"title": "VPN users denied from home",
                    "description": "Remote staff cannot connect to the VPN although their credentials are correct."}).json()
    assert t["number"].startswith("TCK-") and t["priority"] in ("P1", "P2", "P3", "P4")
    assert t["suggested_resolution"]["steps"] and t["similar_incidents"]
    assert [e["kind"] for e in t["events"]][:2] == ["created", "triage"]
    dup = client.post("/api/v1/tickets", headers=eng, json={"title": "VPN users are denied when working from home",
                      "description": "Remote staff cannot connect to VPN even with correct credentials."}).json()
    assert dup["duplicate_of"] == t["number"]

    assert t["support_tier"] == "L1" and t["assignee"] == "l1.engineer"          # tickets enter at the service desk
    esc = client.post(f"/api/v1/tickets/{t['id']}/escalate", headers=eng, json={"reason": "VPN group fix did not help"}).json()
    assert esc["status"] == "escalated" and esc["support_tier"] == "L2" and esc["assignee"] == "l2.engineer"
    assert esc["handoff"]["packet"]["handoff"] == "L1 -> L2" and esc["handoff"]["rca"]
    l2 = login(client, "l2.engineer", PW)
    assert any(x["id"] == t["id"] for x in client.get("/api/v1/tickets?scope=queue", headers=l2).json())
    esc2 = client.post(f"/api/v1/tickets/{t['id']}/escalate", headers=l2, json={"reason": "needs code change"}).json()
    assert esc2["support_tier"] == "L3" and esc2["assignee"] == "l3.engineer" and esc2["handoff"]["problem_record"]
    assert len(esc2["handoff"]["history"]) == 2
    assert client.post(f"/api/v1/tickets/{t['id']}/escalate", headers=l2).status_code == 400   # nothing above L3

    res = client.post(f"/api/v1/tickets/{t['id']}/resolve", headers=eng, json={
        "resolution_notes": "VPN group was removed in AD cleanup; re-added users.", "root_cause": "Users removed from VPN access group",
        "steps": ["Check AD group membership", "Re-add users to VPN-access group"], "fix_worked": "yes", "propose_to_kb": True}).json()
    assert res["status"] == "resolved" and res["events"][-1]["kind"] == "kb_proposed"

    admin = login(client, "admin", ADMIN_PW)
    pending = client.get("/api/v1/admin/kb/candidates?status=pending", headers=admin).json()
    assert pending and pending[0]["payload"]["incident_id"].startswith("INC-L")
    assert pending[0]["payload"]["_curator"]["recommendation"] in ("approve", "review carefully", "merge with existing article")
    ap = client.post(f"/api/v1/admin/kb/candidates/{pending[0]['id']}/approve", headers=admin,
                     json={"note": "ok", "edits": {"incident_title": "VPN access denied after AD group cleanup"}}).json()
    assert ap["status"] == "approved" and started
    rows = list(csv.DictReader(open(s.kb_additions_path, encoding="utf-8")))
    assert rows[-1]["incident_title"] == "VPN access denied after AD group cleanup" and rows[-1]["source"] == "ticket_learned"
    assert "_curator" not in rows[-1]                                           # agent metadata never enters the KB
    from app.ingestion.pipeline import load_kb  # published rows must pass ingestion validation
    ing = load_kb(get_settings().kb_path, s.kb_additions_path)
    assert not ing.rejected and (ing.df["incident_title"] == "VPN access denied after AD group cleanup").any()

    # engineers propose; admins publish directly
    prop = client.post("/api/v1/kb/proposals", headers=eng, json={"title": "Grafana panels empty after Prometheus 3 upgrade",
        "description": "All Grafana dashboards show no data since Prometheus was upgraded to version 3.",
        "root_cause": "Datasource uses legacy metric-name escaping", "steps": ["Switch datasource query mode", "Reload dashboards"],
        "category": "Application"}).json()
    assert prop["status"] == "pending" and prop["curator"]["checks"]
    assert client.post("/api/v1/admin/kb/articles", headers=eng, json={}).status_code in (403, 422)
    art = client.post("/api/v1/admin/kb/articles", headers=admin, json={"title": "Printer queue stuck after driver update",
        "description": "Jobs stay in the print queue forever after the latest driver update on office printers.",
        "root_cause": "Spooler service holds a corrupted job", "steps": ["Stop spooler", "Clear queue", "Start spooler"],
        "category": "Hardware"}).json()
    assert art["status"] == "approved" and art["published_incident_id"].startswith("INC-A")
    actions = [a["action"] for a in client.get("/api/v1/admin/audit", headers=admin).json()]
    assert {"ticket_created", "ticket_escalated", "ticket_resolved", "kb_approved"} <= set(actions)


def test_admin_user_management(client):
    admin = login(client, "admin", ADMIN_PW)
    u = client.post("/api/v1/admin/users", headers=admin, json={"username": f"new.eng{int(time.time())}", "password": "Str0ngPass!",
                                                                 "role": "engineer", "full_name": "New"}).json()
    assert u["role"] == "engineer"
    assert client.patch(f"/api/v1/admin/users/{u['username']}", headers=admin, json={"active": False}).json()["active"] == 0
    assert client.post("/auth/login", json={"username": u["username"], "password": "Str0ngPass!"}).status_code == 401
    assert client.patch("/api/v1/admin/users/admin", headers=admin, json={"active": False}).status_code == 400
    sysinfo = client.get("/api/v1/admin/system", headers=admin).json()
    assert "openrouter_key_configured" in sysinfo["config"] and "api_key" not in str(sysinfo["config"]).replace("key_configured", "")
