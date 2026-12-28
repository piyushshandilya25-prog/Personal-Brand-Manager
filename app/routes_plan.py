"""Routes: aspirations, settings, plan, drafts, approvals, media, publishing, insights."""
import json
import secrets
from pathlib import Path

from fastapi import APIRouter, File, HTTPException, UploadFile
from fastapi.responses import FileResponse, RedirectResponse
from pydantic import BaseModel

from . import config, connectors, content, db, ledger, llm, planner, publisher

router = APIRouter()
public = APIRouter()  # mounted without the /api prefix (OAuth callback, tunnel media)
STATUSES = {"proposed", "accepted", "rejected", "drafted", "approved", "scheduled", "posted", "failed", "cancelled"}


def _guard(fn):
    """Map domain errors to HTTP errors."""
    try:
        return fn()
    except LookupError as e:
        raise HTTPException(404, str(e))
    except ValueError as e:
        raise HTTPException(400, str(e))
    except llm.LLMError as e:
        raise HTTPException(502, str(e))
    except connectors.PublishError as e:
        raise HTTPException(502, str(e))


# ---------- aspirations ----------
class AspIn(BaseModel):
    pillar: str
    goal: str
    platform: str | None = None
    audience: str | None = None
    priority: int = 2


@router.get("/aspirations")
def list_asp():
    with db.session() as c:
        return [dict(r) for r in c.execute("SELECT * FROM aspirations WHERE status='active' ORDER BY priority, id")]


@router.post("/aspirations")
def add_asp(b: AspIn):
    if b.pillar not in ("professional", "personal"):
        raise HTTPException(400, "invalid pillar")
    if b.platform and b.platform not in planner.PLATFORMS:
        raise HTTPException(400, "invalid platform")
    if not b.goal.strip():
        raise HTTPException(400, "Goal is empty")
    with db.session() as c:
        cur = c.execute("INSERT INTO aspirations (pillar, platform, goal, audience, priority) VALUES (?,?,?,?,?)",
                        (b.pillar, b.platform or None, b.goal.strip(), b.audience, b.priority))
        ledger.log(c, "user", "aspiration_added", "aspiration", cur.lastrowid, b.model_dump())
    return {"id": cur.lastrowid}


@router.delete("/aspirations/{aid}")
def archive_asp(aid: int):
    with db.session() as c:
        if not c.execute("UPDATE aspirations SET status='archived' WHERE id=? AND status='active'", (aid,)).rowcount:
            raise HTTPException(404, "Not found")
        ledger.log(c, "user", "aspiration_archived", "aspiration", aid)
    return {"ok": True}


# ---------- settings / cadence / kill switch ----------
@router.get("/settings")
def get_settings():
    with db.session() as c:
        s = planner.get_settings(c)
        s["capacity_warning"] = planner.capacity_warning(c)
    return s


class SettingsIn(BaseModel):
    cadence: dict | None = None
    horizon_weeks: int | None = None
    time_budget_hours: float | None = None
    constraints: str | None = None
    dry_run: bool | None = None
    kill_switch: bool | None = None


@router.put("/settings")
def put_settings(b: SettingsIn):
    def go():
        with db.session() as c:
            old = planner.get_settings(c)
            for k, v in b.model_dump(exclude_none=True).items():
                if k == "cadence":
                    v = planner.validate_cadence(v)
                    v = {**old["cadence"], **v}
                if k == "horizon_weeks" and not 1 <= v <= 26:
                    raise ValueError("horizon_weeks must be 1-26")
                if v != old[k]:
                    planner.set_setting(c, k, v)
                    ledger.log(c, "user", {"kill_switch": "kill_switch_changed", "dry_run": "dry_run_changed"}
                               .get(k, "settings_changed"), "settings", None, {"key": k, "before": old[k], "after": v})
            return {"warning": planner.capacity_warning(c)}
    return _guard(go)


# ---------- plan ----------
@router.get("/plan")
def get_plan(include_inactive: bool = False):
    with db.session() as c:
        plan = planner.current_plan(c)
        if not plan:
            return None
        q = "SELECT * FROM plan_items WHERE plan_id=?"
        if not include_inactive:
            q += " AND status NOT IN ('cancelled')"
        items = [dict(r) for r in c.execute(q + " ORDER BY COALESCE(scheduled_at,'9999'), id", (plan["id"],))]
        for it in items:
            d = c.execute("SELECT id, version, checks FROM drafts WHERE item_id=? ORDER BY version DESC LIMIT 1",
                          (it["id"],)).fetchone()
            it["draft_id"] = d["id"] if d else None
        versions = [dict(r) for r in c.execute("SELECT id, version, reason, created_at FROM plans ORDER BY version DESC")]
        return {"plan": dict(plan), "items": items, "versions": versions}


class GenIn(BaseModel):
    instruction: str = ""


@router.post("/plan/generate")
def gen_plan(b: GenIn):
    def go():
        with db.session() as c:
            return planner.generate_plan(c, b.instruction.strip())
    return _guard(go)


class MoreIn(BaseModel):
    platform: str | None = None
    count: int = 3
    instruction: str = ""


@router.post("/plan/items/suggest")
def suggest(b: MoreIn):
    def go():
        with db.session() as c:
            return {"added": planner.suggest_more(c, b.platform, b.count, b.instruction.strip())}
    return _guard(go)


class ItemIn(BaseModel):
    platform: str
    format: str
    title: str
    pillar: str | None = None
    angle: str | None = None
    scheduled_at: str | None = None


@router.post("/plan/items")
def add_item(b: ItemIn):
    def go():
        if b.platform not in planner.PLATFORMS or b.format not in planner.FORMATS[b.platform]:
            raise ValueError("Invalid platform/format combination.")
        with db.session() as c:
            plan = planner.current_plan(c)
            if not plan:
                cur = c.execute("INSERT INTO plans (version, reason) VALUES (1, 'Manual plan')")
                plan_id = cur.lastrowid
            else:
                plan_id = plan["id"]
            it = {"platform": b.platform, "pillar": b.pillar or planner.DEFAULT_PILLAR[b.platform],
                  "format": b.format, "title": b.title.strip(), "angle": b.angle, "theme": "", "rationale": "Added by you"}
            iid = planner._insert_item(c, plan_id, it, b.scheduled_at, origin="user")
            c.execute("UPDATE plan_items SET status='accepted' WHERE id=?", (iid,))
            ledger.log(c, "user", "item_added", "plan_item", iid, {"title": b.title, "platform": b.platform})
            return {"id": iid}
    return _guard(go)


class ItemPatch(BaseModel):
    title: str | None = None
    angle: str | None = None
    theme: str | None = None
    format: str | None = None
    scheduled_at: str | None = None
    status: str | None = None
    locked: bool | None = None
    reason: str | None = None  # rejection reason


@router.patch("/plan/items/{iid}")
def patch_item(iid: int, b: ItemPatch):
    def go():
        from datetime import datetime
        with db.session() as c:
            old = c.execute("SELECT * FROM plan_items WHERE id=?", (iid,)).fetchone()
            if not old:
                raise LookupError("Item not found")
            ch = {}
            for k in ("title", "angle", "theme"):
                v = getattr(b, k)
                if v is not None and v.strip() != (old[k] or ""):
                    ch[k] = v.strip()
            if b.format is not None and b.format != old["format"]:
                if b.format not in planner.FORMATS[old["platform"]]:
                    raise ValueError("Format not available for this platform.")
                ch["format"] = b.format
            if b.scheduled_at is not None and b.scheduled_at != old["scheduled_at"]:
                datetime.strptime(b.scheduled_at, "%Y-%m-%dT%H:%M")
                ch["scheduled_at"] = b.scheduled_at
            if b.locked is not None and int(b.locked) != old["locked"]:
                ch["locked"] = int(b.locked)
            event = "item_edited"
            if b.status is not None and b.status != old["status"]:
                if b.status not in ("proposed", "accepted", "rejected"):
                    raise ValueError("Status can only be set to proposed, accepted or rejected here.")
                if old["status"] in ("approved", "scheduled", "posted"):
                    raise ValueError(f"Item is {old['status']}; cancel its publish job first.")
                ch["status"] = b.status
                event = {"accepted": "item_accepted", "rejected": "item_rejected"}.get(b.status, "item_reopened")
                if b.status == "rejected":
                    ch["rejection_reason"] = (b.reason or "").strip()
            if not ch:
                return {"changed": False}
            c.execute(f"UPDATE plan_items SET {', '.join(k + '=?' for k in ch)} WHERE id=?", [*ch.values(), iid])
            if "locked" in ch and len(ch) == 1:
                event = "item_locked" if ch["locked"] else "item_unlocked"
            ledger.log(c, "user", event, "plan_item", iid,
                       {"before": {k: old[k] for k in ch if k in old.keys()}, "after": ch})
            return {"changed": True}
    return _guard(go)


class RegenIn(BaseModel):
    instruction: str = ""


@router.post("/plan/items/{iid}/regenerate")
def regen(iid: int, b: RegenIn):
    def go():
        with db.session() as c:
            planner.regenerate_item(c, iid, b.instruction.strip())
            return {"ok": True}
    return _guard(go)


# ---------- media ----------
@router.post("/media")
async def upload_media(file: UploadFile = File(...)):
    data = await file.read()
    if len(data) > 15 * 1024 * 1024:
        raise HTTPException(413, "Image too large (15 MB max)")

    def go():
        with db.session() as c:
            return {"id": content.save_image(c, file.filename or "image", data)}
    return _guard(go)


@router.get("/media/{mid}/file")
def media_file(mid: int):
    with db.session() as c:
        m = c.execute("SELECT * FROM media WHERE id=?", (mid,)).fetchone()
    if not m or not Path(m["path"]).exists():
        raise HTTPException(404, "Not found")
    return FileResponse(m["path"], media_type=m["mime"])


@public.get("/m/{token}", include_in_schema=False)
def public_media(token: str):
    """Served to Instagram via the tunnel. Unguessable token; only media of an approved, live job."""
    with db.session() as c:
        m = c.execute("SELECT * FROM media WHERE public_token=?", (token,)).fetchone()
        if not m:
            raise HTTPException(404)
        payloads = c.execute(
            "SELECT d.payload FROM publish_jobs j JOIN approvals a ON a.id=j.approval_id JOIN drafts d ON d.id=a.draft_id "
            "WHERE j.status='posting'").fetchall()
    live = any(m["id"] in json.loads(p["payload"]).get("media_ids", []) for p in payloads)
    if not live:
        raise HTTPException(404)
    return FileResponse(m["path"], media_type=m["mime"])


# ---------- drafts ----------
@router.get("/items/{iid}/drafts")
def list_drafts(iid: int):
    with db.session() as c:
        rows = c.execute("SELECT * FROM drafts WHERE item_id=? ORDER BY version DESC", (iid,)).fetchall()
        out = []
        for r in rows:
            d = dict(r)
            d["payload"], d["checks"] = json.loads(d["payload"]), json.loads(d["checks"])
            ap = c.execute("SELECT id, payload_hash, created_at FROM approvals WHERE draft_id=? ORDER BY id DESC LIMIT 1",
                           (r["id"],)).fetchone()
            d["approval"] = dict(ap) if ap else None
            item = c.execute("SELECT platform FROM plan_items WHERE id=?", (iid,)).fetchone()
            d["rendered"] = content.render(item["platform"], content.normalise(item["platform"], d["payload"]))
            out.append(d)
        return out


@router.post("/items/{iid}/drafts/generate")
def gen_draft(iid: int, b: GenIn):
    def go():
        with db.session() as c:
            return {"draft_id": content.generate_draft(c, iid, b.instruction.strip())}
    return _guard(go)


class DraftIn(BaseModel):
    payload: dict


@router.post("/items/{iid}/drafts")
def user_draft(iid: int, b: DraftIn):
    """Your own content, or your edits to a draft. Saved verbatim (normalised whitespace/hashtags only)."""
    def go():
        with db.session() as c:
            return {"draft_id": content.save_draft(c, iid, b.payload, "user")}
    return _guard(go)


class ApproveIn(BaseModel):
    notes: str = ""
    post_now: bool = False
    scheduled_at: str | None = None


@router.post("/drafts/{did}/approve")
def approve(did: int, b: ApproveIn):
    def go():
        with db.session() as c:
            return content.approve(c, did, b.notes, b.post_now, b.scheduled_at)
    return _guard(go)


# ---------- publishing ----------
@router.get("/jobs")
def jobs():
    with db.session() as c:
        out = []
        for j in c.execute("SELECT j.*, i.title, i.format FROM publish_jobs j JOIN plan_items i ON i.id=j.item_id "
                           "ORDER BY j.scheduled_at DESC, j.id DESC LIMIT 200"):
            d = dict(j)
            if j["status"] in ("manual", "dry_run", "failed", "needs_confirm", "queued"):
                d["package"] = publisher.package(c, j)
            out.append(d)
        return out


@router.post("/jobs/{jid}/run")
def run_job(jid: int):
    """Explicit user action: post now / retry / confirm a late job. Still gated by the approval hash."""
    return _guard(lambda: publisher.run_job(jid, force=True))


class PostedIn(BaseModel):
    url: str = ""


@router.post("/jobs/{jid}/mark-posted")
def mark_posted(jid: int, b: PostedIn):
    return _guard(lambda: (publisher.mark_posted_manually(jid, b.url), {"ok": True})[1])


@router.post("/jobs/{jid}/cancel")
def cancel(jid: int):
    return _guard(lambda: (publisher.cancel_job(jid), {"ok": True})[1])


@router.get("/connections")
def connections():
    return {"linkedin": connectors.LINKEDIN.status(), "instagram": connectors.INSTAGRAM.status(),
            "youtube": "manual (video upload is not automated yet)"}


_oauth_state: dict[str, str] = {}


@public.get("/auth/linkedin/start", include_in_schema=False)
def li_start():
    if not (config.LINKEDIN_CLIENT_ID and config.LINKEDIN_CLIENT_SECRET):
        raise HTTPException(400, "Set LINKEDIN_CLIENT_ID and LINKEDIN_CLIENT_SECRET in .env first.")
    url, state = connectors.LINKEDIN.auth_url()
    _oauth_state["linkedin"] = state
    return RedirectResponse(url)


@public.get("/auth/linkedin/callback", include_in_schema=False)
def li_callback(code: str = "", state: str = "", error: str = ""):
    if error or not code:
        raise HTTPException(400, f"LinkedIn authorisation failed: {error or 'no code'}")
    if not secrets.compare_digest(state, _oauth_state.pop("linkedin", "")):
        raise HTTPException(400, "State mismatch; start the connection again.")
    _guard(lambda: connectors.LINKEDIN.exchange(code))
    with db.session() as c:
        ledger.log(c, "user", "account_connected", "connection", None, {"platform": "linkedin"})
    return RedirectResponse("/#publishing")


# ---------- insights ----------
@router.get("/insights")
def insights():
    with db.session() as c:
        funnel = {s: c.execute("SELECT COUNT(*) FROM plan_items WHERE status=?", (s,)).fetchone()[0] for s in STATUSES}
        ever = lambda t: c.execute("SELECT COUNT(DISTINCT entity_id) FROM events WHERE type=?", (t,)).fetchone()[0]  # noqa: E731
        reasons = [dict(r) for r in c.execute(
            "SELECT i.title, i.platform, i.rejection_reason AS reason FROM plan_items i WHERE i.status='rejected' "
            "ORDER BY i.id DESC LIMIT 30")]
        by_platform = [dict(r) for r in c.execute(
            "SELECT platform, status, COUNT(*) n FROM publish_jobs GROUP BY platform, status")]
        ver = {r["verified"]: r["n"] for r in c.execute(
            "SELECT COALESCE(verified,'n/a') verified, COUNT(*) n FROM publish_jobs WHERE status='posted' GROUP BY 1")}
        return {"funnel_now": funnel,
                "ever": {"ideas_proposed": ever("item_added"), "rejected": ever("item_rejected"),
                         "drafted": c.execute("SELECT COUNT(DISTINCT item_id) FROM drafts").fetchone()[0],
                         "approved": ever("approved"), "posted": c.execute(
                             "SELECT COUNT(*) FROM publish_jobs WHERE status='posted'").fetchone()[0]},
                "rejections": reasons, "jobs_by_platform": by_platform, "verification": ver}
