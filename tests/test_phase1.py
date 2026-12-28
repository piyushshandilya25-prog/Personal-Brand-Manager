import os
import sqlite3
import tempfile

os.environ["DATA_DIR"] = tempfile.mkdtemp()
os.environ["LLM_API_KEY"] = "test-key"

import pytest
from fastapi.testclient import TestClient

from app import agents, db, llm
from app.main import app


@pytest.fixture()
def client(monkeypatch):
    with TestClient(app) as c:
        yield c


def fake_structured(system, user, validate, retries=2):
    if "extract facts" in system.lower():
        raw = {"facts": [
            {"category": "project", "content": "Led a cloud migration for 12 engineers.", "confidence": 0.9, "privacy": "public_ok"},
            {"category": "weird", "content": "Has a health condition.", "confidence": 0.8, "privacy": "private"},
            {"category": "skill", "content": "   ", "confidence": 1},
        ]}
        return validate(raw), {"prompt_tokens": 5, "completion_tokens": 5}
    raw = {"professional_summary": "x", "personal_summary": "y", "skills": [], "signature_stories": [],
           "content_themes": [], "voice_guide": {}, "gaps": [], "_seen": user}
    return validate(raw), {}


def test_end_to_end_flow(client, monkeypatch):
    monkeypatch.setattr(llm, "structured", fake_structured)

    sid = client.post("/api/sources/text", json={"pillar": "professional", "text": "I led a migration."}).json()["id"]
    r = client.post(f"/api/sources/{sid}/extract").json()
    assert r["facts"] == 2  # blank fact dropped

    facts = client.get("/api/facts", params={"status": "proposed"}).json()
    by_cat = {f["category"]: f for f in facts}
    assert "other" in by_cat  # unknown category normalised
    assert by_cat["project"]["privacy"] == "public_ok"

    # no confirmed facts -> cannot generate
    assert client.post("/api/profile/generate").status_code == 400

    for f in facts:
        client.patch(f"/api/facts/{f['id']}", json={"status": "confirmed"})
    seen = {}

    def spy(system, user, validate, retries=2):
        seen["user"] = user
        return fake_structured(system, user, validate)
    monkeypatch.setattr(llm, "structured", spy)

    g = client.post("/api/profile/generate").json()
    assert g["facts_used"] == 1 and g["facts_held_back"] == 1
    assert "health condition" not in seen["user"]  # private fact never sent to the model
    assert client.get("/api/profile").json()["number"] == 1

    types = [e["type"] for e in client.get("/api/events").json()]
    for t in ("text_added", "fact_proposed", "extraction_done", "fact_confirmed", "profile_version_created"):
        assert t in types


def test_video_rejected(client):
    r = client.post("/api/sources/upload", data={"pillar": "personal"}, files={"file": ("ride.mp4", b"x")})
    assert r.status_code == 400


def test_text_upload_parsed(client):
    r = client.post("/api/sources/upload", data={"pillar": "personal"},
                    files={"file": ("../evil/notes.md", b"I love biking in the Himalayas.")}).json()
    assert r["kind"] == "doc" and r["chars"] > 0
    assert ".." not in os.listdir(os.environ["DATA_DIR"] + "/uploads")[-1]


def test_ledger_is_append_only(client):
    client.post("/api/sources/text", json={"pillar": "personal", "text": "hello"})
    conn = sqlite3.connect(db.config.DB_PATH)
    try:
        with pytest.raises(sqlite3.DatabaseError):
            conn.execute("UPDATE events SET type='x'")
        with pytest.raises(sqlite3.DatabaseError):
            conn.execute("DELETE FROM events")
    finally:
        conn.rollback()
        conn.close()


def test_fact_edit_logs_before_after(client):
    fid = client.post("/api/facts", json={"pillar": "personal", "content": "Likes singing"}).json()["id"]
    client.patch(f"/api/facts/{fid}", json={"content": "Loves singing ghazals"})
    ev = [e for e in client.get("/api/events").json() if e["type"] == "fact_edited" and e["entity_id"] == fid][0]
    assert ev["detail"]["before"]["content"] == "Likes singing"


def test_validate_facts_defaults():
    out = agents._validate_facts({"facts": [{"content": "a", "privacy": "nonsense"}]}, ["other"])
    assert out[0]["privacy"] == "ask_first"
