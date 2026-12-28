"""FastAPI app: Phase 1 (Profile intake + knowledge bank + ledger)."""
import json
import re
from pathlib import Path

from fastapi import FastAPI, File, Form, HTTPException, UploadFile
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

from . import agents, config, db, ingest, ledger, llm, publisher, routes_plan

PILLARS = {"professional", "personal"}
FACT_STATUS = {"proposed", "confirmed", "rejected"}
MAX_UPLOAD = 25 * 1024 * 1024

app = FastAPI(title="Personal Brand Manager")
STATIC = Path(__file__).resolve().parent.parent / "static"
app.include_router(routes_plan.router, prefix="/api")
app.include_router(routes_plan.public)


@app.on_event("startup")
def _startup() -> None:
    db.init()
    publisher.start_scheduler()


def _pillar(p: str) -> str:
    if p not in PILLARS:
        raise HTTPException(400, "pillar must be 'professional' or 'personal'")
    return p


def _safe_name(name: str) -> str:
    return re.sub(r"[^A-Za-z0-9._-]", "_", Path(name).name)[:100] or "file"


# ---------- status ----------
@app.get("/api/status")
def status():
    with db.session() as c:
        counts = {
            "sources": c.execute("SELECT COUNT(*) FROM sources").fetchone()[0],
            "facts_proposed": c.execute("SELECT COUNT(*) FROM facts WHERE status='proposed'").fetchone()[0],
            "facts_confirmed": c.execute("SELECT COUNT(*) FROM facts WHERE status='confirmed'").fetchone()[0],
        }
    return {"llm_configured": bool(config.LLM_API_KEY), "provider": config.LLM_PROVIDER,
            "model": config.LLM_MODEL, "vision": bool(config.VISION_MODEL), "counts": counts}


# ---------- sources ----------
def _new_source(c, kind, pillar, name, path, text, status="uploaded", error=None) -> int:
    cur = c.execute(
        "INSERT INTO sources (kind, pillar, name, path, text, status, error) VALUES (?,?,?,?,?,?,?)",
        (kind, pillar, name, path, text, status, error))
    sid = cur.lastrowid
    ledger.log(c, "user", f"{'voice_note' if kind == 'voice' else kind}_added", "source", sid,
               {"name": name, "pillar": pillar, "chars": len(text or "")})
    return sid


class TextIn(BaseModel):
    pillar: str
    text: str
    kind: str = "text"  # text | voice (voice = transcript from the mic button)
    name: str | None = None


@app.post("/api/sources/text")
def add_text(body: TextIn):
    _pillar(body.pillar)
    if body.kind not in ("text", "voice"):
        raise HTTPException(400, "kind must be text or voice")
    text = body.text.strip()
    if not text:
        raise HTTPException(400, "Empty text")
    with db.session() as c:
        sid = _new_source(c, body.kind, body.pillar,
                          body.name or ("Voice note" if body.kind == "voice" else "Note"), None, text)
    return {"id": sid}


@app.post("/api/sources/upload")
async def upload(file: UploadFile = File(...), pillar: str = Form(...)):
    _pillar(pillar)
    try:
        kind = ingest.classify(file.filename or "")
    except ingest.UnsupportedFile as e:
        raise HTTPException(400, str(e))
    data = await file.read()
    if len(data) > MAX_UPLOAD:
        raise HTTPException(413, "File too large (25 MB max)")
    config.ensure_dirs()
    with db.session() as c:
        # reserve an id-prefixed filename so uploads never collide or traverse paths
        nxt = (c.execute("SELECT COALESCE(MAX(id),0)+1 FROM sources").fetchone()[0])
        path = config.UPLOAD_DIR / f"{nxt}_{_safe_name(file.filename or 'file')}"
        path.write_bytes(data)
        text, status, error = "", "uploaded", None
        try:
            if kind == "doc":
                text = ingest.extract_text(path)
                if not text.strip():
                    status, error = "failed", "No text could be read from this file (scanned PDF?)."
            elif kind == "voice":
                text = llm.transcribe(data, path.name)
            elif kind == "image":
                if config.VISION_MODEL:
                    b64, mime = ingest.image_b64(path)
                    text = llm.describe_image(b64, mime)
                else:
                    status, error = "uploaded", "Image stored. Set VISION_MODEL to read it, or add a caption note."
        except Exception as e:  # keep the upload; surface the reason
            status, error = "failed", str(e)[:300]
        sid = _new_source(c, kind, pillar, file.filename or path.name, str(path), text, status, error)
    return {"id": sid, "kind": kind, "status": status, "error": error, "chars": len(text)}


@app.get("/api/sources")
def list_sources():
    with db.session() as c:
        rows = c.execute(
            "SELECT s.id, s.kind, s.pillar, s.name, s.status, s.error, s.created_at, "
            "LENGTH(COALESCE(s.text,'')) AS chars, "
            "(SELECT COUNT(*) FROM facts f WHERE f.source_id=s.id) AS facts "
            "FROM sources s ORDER BY s.id DESC").fetchall()
    return [dict(r) for r in rows]


@app.post("/api/sources/{sid}/extract")
def extract(sid: int):
    with db.session() as c:
        s = c.execute("SELECT * FROM sources WHERE id=?", (sid,)).fetchone()
    if not s:
        raise HTTPException(404, "Source not found")
    if not (s["text"] or "").strip():
        raise HTTPException(400, "This source has no text to extract from.")
    try:
        facts, usage = agents.extract_facts(s["text"], s["pillar"])
    except llm.LLMError as e:
        with db.session() as c:
            c.execute("UPDATE sources SET status='failed', error=? WHERE id=?", (str(e)[:300], sid))
            ledger.log(c, "intake_agent", "extraction_failed", "source", sid, {"error": str(e)[:300]})
        raise HTTPException(502, str(e))
    with db.session() as c:
        for f in facts:
            cur = c.execute(
                "INSERT INTO facts (source_id, pillar, category, content, confidence, privacy) "
                "VALUES (?,?,?,?,?,?)",
                (sid, s["pillar"], f["category"], f["content"], f["confidence"], f["privacy"]))
            ledger.log(c, "intake_agent", "fact_proposed", "fact", cur.lastrowid,
                       {"source_id": sid, "content": f["content"]})
        c.execute("UPDATE sources SET status='processed', error=NULL WHERE id=?", (sid,))
        ledger.log(c, "intake_agent", "extraction_done", "source", sid,
                   {"facts": len(facts), "usage": usage, "model": config.LLM_MODEL})
    return {"facts": len(facts), "usage": usage}


# ---------- facts ----------
@app.get("/api/facts")
def list_facts(status: str | None = None, pillar: str | None = None):
    q, args = "SELECT f.*, s.name AS source_name FROM facts f LEFT JOIN sources s ON s.id=f.source_id", []
    where = []
    if status:
        where.append("f.status=?"); args.append(status)
    if pillar:
        where.append("f.pillar=?"); args.append(pillar)
    if where:
        q += " WHERE " + " AND ".join(where)
    q += " ORDER BY f.id DESC"
    with db.session() as c:
        return [dict(r) for r in c.execute(q, args).fetchall()]


class FactIn(BaseModel):
    pillar: str
    category: str = "other"
    content: str
    privacy: str = "public_ok"


@app.post("/api/facts")
def add_fact(body: FactIn):
    _pillar(body.pillar)
    if body.privacy not in agents.PRIVACY:
        raise HTTPException(400, "invalid privacy")
    if not body.content.strip():
        raise HTTPException(400, "Empty fact")
    with db.session() as c:
        cur = c.execute(
            "INSERT INTO facts (pillar, category, content, confidence, status, privacy, origin) "
            "VALUES (?,?,?,?,?,?,?)",
            (body.pillar, body.category, body.content.strip(), 1.0, "confirmed", body.privacy, "user"))
        ledger.log(c, "user", "fact_added", "fact", cur.lastrowid, {"content": body.content.strip()})
    return {"id": cur.lastrowid}


class FactPatch(BaseModel):
    content: str | None = None
    status: str | None = None
    privacy: str | None = None
    category: str | None = None


@app.patch("/api/facts/{fid}")
def patch_fact(fid: int, body: FactPatch):
    with db.session() as c:
        old = c.execute("SELECT * FROM facts WHERE id=?", (fid,)).fetchone()
        if not old:
            raise HTTPException(404, "Fact not found")
        changes = {}
        if body.content is not None and body.content.strip() and body.content.strip() != old["content"]:
            changes["content"] = body.content.strip()
        if body.status is not None:
            if body.status not in FACT_STATUS:
                raise HTTPException(400, "invalid status")
            changes["status"] = body.status
        if body.privacy is not None:
            if body.privacy not in agents.PRIVACY:
                raise HTTPException(400, "invalid privacy")
            changes["privacy"] = body.privacy
        if body.category is not None:
            changes["category"] = body.category
        changes = {k: v for k, v in changes.items() if old[k] != v}
        if not changes:
            return {"changed": False}
        sets = ", ".join(f"{k}=?" for k in changes) + ", updated_at=strftime('%Y-%m-%dT%H:%M:%fZ','now')"
        c.execute(f"UPDATE facts SET {sets} WHERE id=?", [*changes.values(), fid])
        if "status" in changes:
            etype = {"confirmed": "fact_confirmed", "rejected": "fact_rejected"}.get(changes["status"], "fact_reopened")
        else:
            etype = "fact_edited"
        ledger.log(c, "user", etype, "fact", fid,
                   {"before": {k: old[k] for k in changes}, "after": changes})
    return {"changed": True}


# ---------- profile ----------
@app.post("/api/profile/generate")
def generate_profile():
    with db.session() as c:
        rows = c.execute("SELECT * FROM facts WHERE status='confirmed'").fetchall()
    usable = [dict(r) for r in rows if r["privacy"] == "public_ok"]
    held_back = len(rows) - len(usable)
    if not usable:
        raise HTTPException(400, "Confirm at least one fact (privacy 'public_ok') first.")
    try:
        profile, usage = agents.build_profile(usable)
    except llm.LLMError as e:
        raise HTTPException(502, str(e))
    with db.session() as c:
        n = c.execute("SELECT COALESCE(MAX(number),0)+1 FROM profile_versions").fetchone()[0]
        cur = c.execute("INSERT INTO profile_versions (number, body, fact_count) VALUES (?,?,?)",
                        (n, json.dumps(profile), len(usable)))
        ledger.log(c, "profile_agent", "profile_version_created", "profile", cur.lastrowid,
                   {"number": n, "facts_used": len(usable), "facts_held_back": held_back,
                    "usage": usage, "model": config.LLM_MODEL})
    return {"number": n, "facts_used": len(usable), "facts_held_back": held_back}


@app.get("/api/profile")
def get_profile():
    with db.session() as c:
        r = c.execute("SELECT * FROM profile_versions ORDER BY number DESC LIMIT 1").fetchone()
    if not r:
        return None
    return {"number": r["number"], "created_at": r["created_at"], "fact_count": r["fact_count"],
            "profile": json.loads(r["body"])}


# ---------- ledger ----------
@app.get("/api/events")
def events(limit: int = 200, type_prefix: str | None = None):
    with db.session() as c:
        return ledger.recent(c, min(limit, 1000), type_prefix)


@app.get("/")
def index():
    return FileResponse(STATIC / "index.html")


app.mount("/static", StaticFiles(directory=STATIC), name="static")
