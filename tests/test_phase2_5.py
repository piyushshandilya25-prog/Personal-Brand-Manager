import io
import json
from datetime import datetime, timedelta

import pytest
from fastapi.testclient import TestClient
from PIL import Image

from app import connectors, content, db, llm, planner, publisher
from app.main import app


@pytest.fixture()
def client():
    with TestClient(app) as c:
        with db.session() as conn:  # clean slate for the tables these tests use
            conn.executescript("""
                DELETE FROM publish_jobs; DELETE FROM approvals; DELETE FROM drafts; DELETE FROM plan_items;
                DELETE FROM plans; DELETE FROM aspirations; DELETE FROM settings; DELETE FROM media;
                DELETE FROM profile_versions; DELETE FROM facts;""")
            conn.execute("INSERT INTO profile_versions (number, body, fact_count) VALUES (1, ?, 3)",
                         (json.dumps({"voice_guide": {"tone": "warm"}}),))
            conn.execute("INSERT INTO facts (pillar, category, content, status, privacy) VALUES "
                         "('professional','project','Led billing migration to AWS','confirmed','public_ok')")
            conn.execute("INSERT INTO facts (pillar, category, content, status, privacy) VALUES "
                         "('personal','other','Lives at 12 Marigold Lane Springfield','confirmed','private')")
        yield c


_counter = [0]


def fake_llm(monkeypatch):
    def structured(system, user, validate, retries=2):
        if "social engagement plan" in system:
            n = _counter[0]
            items = []
            for line in user.split("ITEMS REQUESTED:")[1].split(","):
                p, k = line.strip().split(":")
                for i in range(int(k)):
                    n += 1
                    items.append({"platform": p, "format": "image" if p != "youtube" else "video",
                                  "title": f"{p} idea {n}", "angle": "a", "rationale": "r", "theme": "t"})
            _counter[0] = n
            return validate({"items": items}), {}
        platform = user.split("platform=")[1].split()[0]
        raw = {"linkedin": {"text": "Hello LinkedIn", "hashtags": ["#AI", "ai"]},
               "instagram": {"caption": "Ride day", "hashtags": ["biking"], "alt_text": "a bike"},
               "youtube": {"title": "My ride", "description": "d", "tags": ["x"]}}[platform]
        return validate(raw), {}
    monkeypatch.setattr(llm, "structured", structured)


def seed_plan(client, monkeypatch):
    fake_llm(monkeypatch)
    client.post("/api/aspirations", json={"pillar": "professional", "goal": "Be a voice in data engineering"})
    r = client.post("/api/plan/generate", json={"instruction": ""})
    assert r.status_code == 200, r.text
    return client.get("/api/plan").json()["items"]


def png_with_gps() -> bytes:
    img = Image.new("RGB", (8, 8), "red")
    exif = Image.Exif()
    exif[0x8825] = {1: "N", 2: (12.0, 0.0, 0.0)}  # GPS IFD
    exif[0x010F] = "SecretCamCo"
    buf = io.BytesIO()
    img.save(buf, "JPEG", exif=exif)
    return buf.getvalue()


def test_slots_respect_cadence():
    cad = planner.DEFAULT_SETTINGS["cadence"]
    start = datetime(2027, 1, 4, 8, 0)  # a Monday
    li = planner.slots("linkedin", cad, start, 2)
    assert len(li) == 6 and li[0] == "2027-01-04T09:00"
    assert len(planner.slots("youtube", cad, start, 4)) == 2  # 0.5 per week


def test_plan_generation_edit_reject_lock_reorient(client, monkeypatch):
    assert client.post("/api/plan/generate", json={}).status_code == 400  # needs aspirations
    items = seed_plan(client, monkeypatch)
    assert {i["platform"] for i in items} == {"linkedin", "instagram", "youtube"}
    assert all(i["scheduled_at"] for i in items)

    li = [i for i in items if i["platform"] == "linkedin"]
    client.patch(f"/api/plan/items/{li[0]['id']}", json={"status": "rejected", "reason": "too salesy"})
    client.patch(f"/api/plan/items/{li[1]['id']}", json={"locked": True})
    client.patch(f"/api/plan/items/{li[2]['id']}", json={"status": "accepted"})
    client.patch(f"/api/plan/items/{li[2]['id']}", json={"title": "My edited title"})

    r = client.post("/api/plan/generate", json={"instruction": "focus on speaking gigs"}).json()
    assert r["version"] == 2 and r["carried"] == 2
    new = client.get("/api/plan").json()["items"]
    titles = [i["title"] for i in new]
    assert "My edited title" in titles                      # accepted survives
    assert li[1]["title"] in titles                         # locked survives
    assert li[0]["title"] not in titles                     # rejected is gone
    assert len(client.get("/api/plan").json()["versions"]) == 2

    assert client.post("/api/plan/items/suggest", json={"platform": "instagram", "count": 2}).json()["added"] == 2
    types = {e["type"] for e in client.get("/api/events", params={"limit": 500}).json()}
    assert {"plan_generated", "plan_reoriented", "item_rejected", "item_locked", "item_accepted",
            "item_edited", "items_suggested"} <= types


def test_checks_and_approval_gate(client, monkeypatch):
    items = seed_plan(client, monkeypatch)
    ig = next(i for i in items if i["platform"] == "instagram")
    d = client.post(f"/api/items/{ig['id']}/drafts/generate", json={}).json()["draft_id"]
    drafts = client.get(f"/api/items/{ig['id']}/drafts").json()
    assert any(c["level"] == "error" and "image" in c["msg"] for c in drafts[0]["checks"])
    assert client.post(f"/api/drafts/{d}/approve", json={}).status_code == 400  # error blocks approval

    mid = client.post("/api/media", files={"file": ("a.jpg", png_with_gps(), "image/jpeg")}).json()["id"]
    p = drafts[0]["payload"]
    p["media_ids"] = [mid]
    d2 = client.post(f"/api/items/{ig['id']}/drafts", json={"payload": p}).json()["draft_id"]
    assert client.post(f"/api/drafts/{d}/approve", json={}).status_code == 400  # old draft is not latest
    assert client.post(f"/api/drafts/{d2}/approve", json={}).status_code == 200


def test_exif_stripped(client):
    mid = client.post("/api/media", files={"file": ("a.jpg", png_with_gps(), "image/jpeg")}).json()["id"]
    img = Image.open(io.BytesIO(client.get(f"/api/media/{mid}/file").content))
    assert not img.getexif().get(0x8825) and not img.getexif().get(0x010F)


def approved_linkedin_job(client, monkeypatch, post_now=True):
    items = seed_plan(client, monkeypatch)
    li = next(i for i in items if i["platform"] == "linkedin")
    did = client.post(f"/api/items/{li['id']}/drafts/generate", json={}).json()["draft_id"]
    r = client.post(f"/api/drafts/{did}/approve", json={"post_now": post_now}).json()
    return li, did, r["job_id"]


class FakeLI:
    posted = None
    live_text = None

    def configured(self): return True

    def publish(self, rendered, media):
        FakeLI.posted = rendered
        return "urn:li:share:1", "https://example.test/1"

    def fetch(self, ext):
        return {"text": FakeLI.live_text if FakeLI.live_text is not None else FakeLI.posted["text"]}


def go_live(client, monkeypatch):
    client.put("/api/settings", json={"dry_run": False})
    monkeypatch.setitem(connectors.CONNECTORS, "linkedin", FakeLI())
    FakeLI.posted, FakeLI.live_text = None, None


def test_dry_run_is_default_and_posts_nothing(client, monkeypatch):
    li, did, jid = approved_linkedin_job(client, monkeypatch)
    monkeypatch.setitem(connectors.CONNECTORS, "linkedin", FakeLI())
    FakeLI.posted = None
    assert publisher.run_job(jid)["status"] == "dry_run"
    assert FakeLI.posted is None


def test_live_publish_posts_exactly_the_approved_content_and_verifies(client, monkeypatch):
    li, did, jid = approved_linkedin_job(client, monkeypatch)
    go_live(client, monkeypatch)
    out = publisher.run_job(jid)
    assert out["status"] == "posted" and out["verified"] == "match"
    approved = client.get(f"/api/items/{li['id']}/drafts").json()[0]["rendered"]
    assert FakeLI.posted == approved and FakeLI.posted["text"].endswith("#AI")  # hashtags deduped, '#' normalised
    assert client.get("/api/plan").json()["items"][0] is not None
    assert [i for i in client.get("/api/plan").json()["items"] if i["id"] == li["id"]][0]["status"] == "posted"
    assert publisher.run_job(jid)["status"] == "skipped"   # no double post


def test_live_mismatch_is_flagged(client, monkeypatch):
    li, did, jid = approved_linkedin_job(client, monkeypatch)
    go_live(client, monkeypatch)
    FakeLI.live_text = "Something else entirely"
    assert publisher.run_job(jid)["verified"] == "mismatch"


def test_tampered_draft_is_refused(client, monkeypatch):
    li, did, jid = approved_linkedin_job(client, monkeypatch)
    go_live(client, monkeypatch)
    with db.session() as c:  # simulate content changing behind the approval
        c.execute("UPDATE drafts SET payload=? WHERE id=?", (json.dumps({"text": "EVIL", "hashtags": [], "media_ids": []}), did))
    out = publisher.run_job(jid)
    assert out["status"] == "failed" and FakeLI.posted is None
    assert "hash_mismatch" in {e["type"] for e in client.get("/api/events").json()}


def test_edit_after_approval_voids_it(client, monkeypatch):
    li, did, jid = approved_linkedin_job(client, monkeypatch)
    p = client.get(f"/api/items/{li['id']}/drafts").json()[0]["payload"]
    p["text"] = "Edited after approval"
    client.post(f"/api/items/{li['id']}/drafts", json={"payload": p})
    job = next(j for j in client.get("/api/jobs").json() if j["id"] == jid)
    assert job["status"] == "cancelled"
    go_live(client, monkeypatch)
    assert publisher.run_job(jid, force=True)["status"] == "skipped"


def test_kill_switch_and_late_jobs(client, monkeypatch):
    li, did, jid = approved_linkedin_job(client, monkeypatch, post_now=False)
    old = (datetime.now() - timedelta(hours=3)).strftime("%Y-%m-%dT%H:%M")
    with db.session() as c:
        c.execute("UPDATE publish_jobs SET scheduled_at=? WHERE id=?", (old, jid))
    go_live(client, monkeypatch)
    client.put("/api/settings", json={"kill_switch": True})
    publisher.tick()
    assert next(j for j in client.get("/api/jobs").json() if j["id"] == jid)["status"] == "queued"
    client.put("/api/settings", json={"kill_switch": False})
    publisher.tick()  # 3h late: held for confirmation, not posted
    assert next(j for j in client.get("/api/jobs").json() if j["id"] == jid)["status"] == "needs_confirm"
    assert FakeLI.posted is None
    assert client.post(f"/api/jobs/{jid}/run").json()["status"] == "posted"  # explicit confirmation


def test_youtube_goes_manual(client, monkeypatch):
    items = seed_plan(client, monkeypatch)
    yt = next(i for i in items if i["platform"] == "youtube")
    did = client.post(f"/api/items/{yt['id']}/drafts/generate", json={}).json()["draft_id"]
    jid = client.post(f"/api/drafts/{did}/approve", json={"post_now": True}).json()["job_id"]
    client.put("/api/settings", json={"dry_run": False})
    assert publisher.run_job(jid)["status"] == "manual"
    assert client.post(f"/api/jobs/{jid}/mark-posted", json={"url": "https://youtu.be/x"}).status_code == 200
    ins = client.get("/api/insights").json()
    assert ins["ever"]["posted"] == 1 and ins["verification"]["unverifiable"] == 1


def test_private_fact_leak_warning(client, monkeypatch):
    items = seed_plan(client, monkeypatch)
    li = next(i for i in items if i["platform"] == "linkedin")
    client.post(f"/api/items/{li['id']}/drafts", json={"payload": {"text": "I live at 12 Marigold Lane Springfield, come by"}})
    checks = client.get(f"/api/items/{li['id']}/drafts").json()[0]["checks"]
    assert any("private" in c["msg"] for c in checks)


def test_unverified_numbers_flagged(client, monkeypatch):
    items = seed_plan(client, monkeypatch)
    li = next(i for i in items if i["platform"] == "linkedin")
    client.post(f"/api/items/{li['id']}/drafts", json={"payload": {"text": "We saved 47% and moved to AWS in 2019"}})
    checks = client.get(f"/api/items/{li['id']}/drafts").json()[0]["checks"]
    assert any("47" in c["msg"] and "2019" in c["msg"] for c in checks)


def test_linkedin_escaping_roundtrip():
    s = "Cost (30%) *bold* _x_ #AI #"
    esc = connectors.li_escape(s)
    assert "\\(" in esc and "#AI" in esc and "\\#" in esc
    assert connectors.li_unescape(esc) == s
