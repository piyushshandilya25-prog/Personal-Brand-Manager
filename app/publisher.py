"""Publisher: executes ONLY approved, hash-verified payloads. No generation happens here."""
import json
import os
import threading
import time
from datetime import datetime, timedelta

from . import config, connectors, content, db, ledger, planner

_lock = threading.Lock()


def _now() -> str:
    return datetime.now().strftime("%Y-%m-%dT%H:%M")


def recover_interrupted() -> None:
    """A job left in 'posting' by a crash is ambiguous: never retry silently."""
    with db.session() as c:
        for j in c.execute("SELECT id FROM publish_jobs WHERE status='posting'").fetchall():
            c.execute("UPDATE publish_jobs SET status='failed', error=? WHERE id=?",
                      ("Interrupted while posting. Check the platform before retrying (it may have gone out).", j["id"]))
            ledger.log(c, "system", "publish_interrupted", "publish_job", j["id"])


def package(c, job) -> dict:
    """Everything needed to post by hand (assisted publish)."""
    a = c.execute("SELECT * FROM approvals WHERE id=?", (job["approval_id"],)).fetchone()
    d = c.execute("SELECT * FROM drafts WHERE id=?", (a["draft_id"],)).fetchone()
    p = json.loads(d["payload"])
    return {"platform": job["platform"], "content": content.render(job["platform"], p),
            "media": [{"id": m["id"], "name": m["name"], "path": m["path"]}
                      for m in content.media_rows(c, p["media_ids"])]}


def _fail(c, job_id: int, msg: str, event: str = "publish_failed") -> dict:
    c.execute("UPDATE publish_jobs SET status='failed', error=? WHERE id=?", (msg[:500], job_id))
    j = c.execute("SELECT item_id FROM publish_jobs WHERE id=?", (job_id,)).fetchone()
    c.execute("UPDATE plan_items SET status='failed' WHERE id=? AND status!='posted'", (j["item_id"],))
    ledger.log(c, "publisher", event, "publish_job", job_id, {"error": msg[:500]})
    return {"status": "failed", "error": msg}


def run_job(job_id: int, force: bool = False) -> dict:
    """Run one job now. force=True is the user's explicit 'post now / retry / confirm late'."""
    with _lock, db.session() as c:
        s = planner.get_settings(c)
        if s["kill_switch"]:
            return {"status": "paused", "error": "Kill switch is on."}
        ok_states = ("queued", "needs_confirm", "failed") if force else ("queued",)
        got = c.execute("UPDATE publish_jobs SET status='posting', attempts=attempts+1, error=NULL "
                        f"WHERE id=? AND status IN ({','.join('?' * len(ok_states))})",
                        (job_id, *ok_states)).rowcount
        if not got:
            return {"status": "skipped", "error": "Job is not in a runnable state."}
        c.commit()  # release the write lock before any network call
        job =c.execute("SELECT * FROM publish_jobs WHERE id=?", (job_id,)).fetchone()
        item = c.execute("SELECT * FROM plan_items WHERE id=?", (job["item_id"],)).fetchone()
        appr = c.execute("SELECT * FROM approvals WHERE id=?", (job["approval_id"],)).fetchone()
        draft = c.execute("SELECT * FROM drafts WHERE id=?", (appr["draft_id"],)).fetchone()
        payload = json.loads(draft["payload"])

        # --- the approval gate: what we send must hash to what was approved ---
        try:
            if content.payload_hash(c, job["platform"], payload) != appr["payload_hash"]:
                return _fail(c, job_id, "Content no longer matches what was approved. Re-approve it.", "hash_mismatch")
            media = content.media_rows(c, content.normalise(job["platform"], payload)["media_ids"])
            if any(not content.media_intact(m) for m in media):
                return _fail(c, job_id, "A media file is missing or changed since approval.", "hash_mismatch")
        except ValueError as e:
            return _fail(c, job_id, str(e))
        latest = c.execute("SELECT MAX(id) FROM drafts WHERE item_id=?", (item["id"],)).fetchone()[0]
        if latest != draft["id"]:
            return _fail(c, job_id, "A newer draft exists; approve that one instead.", "hash_mismatch")

        rendered = content.render(job["platform"], content.normalise(job["platform"], payload))
        conn = connectors.CONNECTORS.get(job["platform"])
        auto = conn is not None and connectors.can_automate(job["platform"], item["format"])

        if s["dry_run"]:
            c.execute("UPDATE publish_jobs SET status='dry_run', mode='dry_run' WHERE id=?", (job_id,))
            ledger.log(c, "publisher", "publish_simulated", "publish_job", job_id,
                       {"platform": job["platform"], "would_post": rendered})
            return {"status": "dry_run"}
        if not (auto and conn.configured()):
            c.execute("UPDATE publish_jobs SET status='manual', mode='manual' WHERE id=?", (job_id,))
            ledger.log(c, "publisher", "assisted_publish_ready", "publish_job", job_id,
                       {"platform": job["platform"], "reason": "not automatable or connector not configured"})
            return {"status": "manual"}

        try:
            ext_id, url = conn.publish(rendered, media)
        except Exception as e:  # noqa: BLE001 - surface any connector failure; never auto-retry a POST
            return _fail(c, job_id, str(e))
        c.execute("UPDATE publish_jobs SET status='posted', mode='live', external_id=?, external_url=?, posted_at=? "
                  "WHERE id=?", (ext_id, url, _now(), job_id))
        c.execute("UPDATE plan_items SET status='posted' WHERE id=?", (item["id"],))
        ledger.log(c, "publisher", "published", "publish_job", job_id, {"url": url, "external_id": ext_id})

        # --- post-publish verification (D13): live content must equal approved content ---
        try:
            live = conn.fetch(ext_id)
        except Exception as e:  # noqa: BLE001
            live, note = None, f"could not read the post back: {e}"[:300]
        else:
            note = "platform does not allow reading the post back with the granted permissions"
        if live is None:
            verdict, note = "unverifiable", note
        else:
            key = "text" if job["platform"] == "linkedin" else "caption"
            same = connectors.norm(live.get(key, "")) == connectors.norm(rendered[key])
            verdict, note = ("match", "live text equals approved text") if same else (
                "mismatch", "live text differs from approved text")
        c.execute("UPDATE publish_jobs SET verified=?, verify_note=? WHERE id=?", (verdict, note, job_id))
        ledger.log(c, "publisher", f"verification_{verdict}", "publish_job", job_id, {"note": note})
        return {"status": "posted", "url": url, "verified": verdict}


def mark_posted_manually(job_id: int, url: str) -> None:
    with db.session() as c:
        j = c.execute("SELECT * FROM publish_jobs WHERE id=?", (job_id,)).fetchone()
        if not j:
            raise LookupError("Job not found")
        if j["status"] not in ("manual", "dry_run", "queued", "needs_confirm", "failed"):
            raise ValueError(f"Job is {j['status']}.")
        c.execute("UPDATE publish_jobs SET status='posted', mode='manual', external_url=?, posted_at=?, "
                  "verified='unverifiable', verify_note='posted by hand; not verified by the app', error=NULL WHERE id=?",
                  (url.strip() or None, _now(), job_id))
        c.execute("UPDATE plan_items SET status='posted' WHERE id=?", (j["item_id"],))
        ledger.log(c, "user", "marked_posted_manually", "publish_job", job_id, {"url": url})


def cancel_job(job_id: int) -> None:
    with db.session() as c:
        j = c.execute("SELECT * FROM publish_jobs WHERE id=?", (job_id,)).fetchone()
        if not j or j["status"] not in ("queued", "needs_confirm", "manual", "dry_run", "failed"):
            raise ValueError("Job cannot be cancelled in its current state.")
        c.execute("UPDATE publish_jobs SET status='cancelled' WHERE id=?", (job_id,))
        c.execute("UPDATE plan_items SET status='accepted' WHERE id=? AND status IN ('approved','scheduled','failed')",
                  (j["item_id"],))
        ledger.log(c, "user", "publish_cancelled", "publish_job", job_id)


def tick() -> None:
    """Run due jobs. Jobs that are late (machine was off) wait for the user instead of posting silently."""
    with db.session() as c:
        if planner.get_settings(c)["kill_switch"]:
            return
        due = c.execute("SELECT id, scheduled_at FROM publish_jobs WHERE status='queued' AND scheduled_at<=?",
                        (_now(),)).fetchall()
    cutoff = (datetime.now() - timedelta(minutes=config.GRACE_MINUTES)).strftime("%Y-%m-%dT%H:%M")
    for j in due:
        if j["scheduled_at"] < cutoff:
            with db.session() as c:
                c.execute("UPDATE publish_jobs SET status='needs_confirm' WHERE id=? AND status='queued'", (j["id"],))
                ledger.log(c, "system", "late_job_held", "publish_job", j["id"], {"scheduled_at": j["scheduled_at"]})
        else:
            run_job(j["id"])


def start_scheduler() -> None:
    if os.getenv("DISABLE_SCHEDULER") == "1":
        return
    recover_interrupted()

    def loop():
        while True:
            try:
                tick()
            except Exception as e:  # noqa: BLE001
                print("scheduler error:", e)
            time.sleep(30)

    threading.Thread(target=loop, daemon=True, name="scheduler").start()
