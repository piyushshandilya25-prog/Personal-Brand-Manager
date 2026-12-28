"""Content Agent + Review checks + approval hashing + media handling."""
import hashlib
import json
import re
import secrets
import sqlite3
from pathlib import Path
from typing import Any

from PIL import Image

from . import config, ledger, llm

LIMITS = {
    "linkedin": {"text": 3000, "hashtags": 5},
    "instagram": {"caption": 2200, "hashtags": 30},
    "youtube": {"title": 100, "description": 5000, "tags_chars": 500},
}
TEXT_FIELDS = {"linkedin": ["text"], "instagram": ["caption", "alt_text"],
               "youtube": ["title", "description"]}

DRAFT_SYSTEM = """You write one social post for a specific person, in THEIR voice.
Rules:
- Use ONLY the supplied facts. Never invent achievements, numbers, places, people or dates.
  If the idea needs a detail you do not have, write around it or add "[ADD: ...]" so the person fills it in.
- Follow the voice guide. Sound human, specific, no corporate filler, no emoji spam.
- Never include anything marked private. Do not reveal real-time location (talk about past trips).
- {platform_rules}
Return JSON exactly: {shape}"""

PLATFORM_RULES = {
    "linkedin": ("LinkedIn professional post: strong first line hook (it is truncated after ~3 lines), short paragraphs, "
                 "one clear takeaway, a question or call to engage at the end. 900-1500 characters. Max 5 hashtags.",
                 '{"text": str, "hashtags": [str]}'),
    "instagram": ("Instagram caption: warm, personal, first line hooks, 150-600 characters, 5-15 relevant hashtags, "
                  "alt_text describing the image/video in one sentence.",
                  '{"caption": str, "hashtags": [str], "alt_text": str}'),
    "youtube": ("YouTube: title under 70 characters, searchable and honest; description with a 2-line summary first, "
                "then details; 5-12 tags.",
                '{"title": str, "description": str, "tags": [str], "visibility": "private"}'),
}


# ---------- payload normalisation, rendering, hashing ----------
def normalise(platform: str, p: dict) -> dict:
    out: dict[str, Any] = {}
    for f in TEXT_FIELDS[platform]:
        out[f] = str(p.get(f, "") or "").strip()
    key = "tags" if platform == "youtube" else "hashtags"
    seen, tags = set(), []
    for t in p.get(key, []) or []:
        t = re.sub(r"[\s#]+", "", str(t))
        if t and t.lower() not in seen:
            seen.add(t.lower())
            tags.append(t)
    out[key] = tags
    if platform == "youtube":
        v = str(p.get("visibility", "private")).lower()
        out["visibility"] = v if v in ("private", "unlisted", "public") else "private"
    out["media_ids"] = [int(m) for m in (p.get("media_ids") or [])]
    return out


def render(platform: str, p: dict) -> dict:
    """The exact text that will go to the platform. Approval hashes this, so keep it deterministic."""
    if platform == "linkedin":
        tags = " ".join("#" + t for t in p["hashtags"])
        return {"text": p["text"] + (f"\n\n{tags}" if tags else "")}
    if platform == "instagram":
        tags = " ".join("#" + t for t in p["hashtags"])
        return {"caption": p["caption"] + (f"\n\n{tags}" if tags else ""), "alt_text": p["alt_text"]}
    return {"title": p["title"], "description": p["description"], "tags": p["tags"],
            "visibility": p["visibility"]}


def media_rows(c: sqlite3.Connection, ids: list[int]) -> list[sqlite3.Row]:
    rows = []
    for i in ids:
        r = c.execute("SELECT * FROM media WHERE id=?", (i,)).fetchone()
        if not r:
            raise ValueError(f"Media #{i} does not exist")
        rows.append(r)
    return rows


def payload_hash(c: sqlite3.Connection, platform: str, payload: dict) -> str:
    p = normalise(platform, payload)
    media = [[m["id"], m["checksum"]] for m in media_rows(c, p["media_ids"])]
    blob = json.dumps({"platform": platform, "content": render(platform, p), "media": media},
                      sort_keys=True, ensure_ascii=False)
    return hashlib.sha256(blob.encode()).hexdigest()


def media_intact(m: sqlite3.Row) -> bool:
    path = Path(m["path"])
    return path.exists() and hashlib.sha256(path.read_bytes()).hexdigest() == m["checksum"]


# ---------- checks ----------
EMAIL = re.compile(r"[\w.+-]+@[\w-]+\.[\w.-]+")
PHONE = re.compile(r"(?<!\d)(?:\+?\d[\d\s().-]{8,}\d)(?!\d)")


def run_checks(c: sqlite3.Connection, platform: str, item_format: str, payload: dict) -> list[dict]:
    p = normalise(platform, payload)
    out: list[dict] = []
    err = lambda m: out.append({"level": "error", "msg": m})  # noqa: E731
    warn = lambda m: out.append({"level": "warn", "msg": m})  # noqa: E731
    lim = LIMITS[platform]
    if platform == "linkedin":
        if not p["text"]:
            err("Post text is empty.")
        if len(render(platform, p)["text"]) > lim["text"]:
            err(f"Post is {len(render(platform, p)['text'])} characters; LinkedIn allows {lim['text']}.")
        if len(p["hashtags"]) > lim["hashtags"]:
            warn(f"{len(p['hashtags'])} hashtags; 3-5 works best on LinkedIn.")
        if item_format == "image" and not p["media_ids"]:
            warn("This item is planned as an image post but has no image attached.")
    elif platform == "instagram":
        if not p["caption"]:
            err("Caption is empty.")
        if len(render(platform, p)["caption"]) > lim["caption"]:
            err(f"Caption exceeds {lim['caption']} characters.")
        if len(p["hashtags"]) > lim["hashtags"]:
            err(f"Instagram allows at most {lim['hashtags']} hashtags.")
        if not p["media_ids"]:
            err("Instagram needs at least one image.")
        if not p["alt_text"]:
            warn("No alt text for accessibility.")
    else:
        if not p["title"]:
            err("Title is empty.")
        if len(p["title"]) > lim["title"]:
            err(f"Title exceeds {lim['title']} characters.")
        if len(p["description"]) > lim["description"]:
            err(f"Description exceeds {lim['description']} characters.")
        warn("YouTube is published manually (video upload is not automated yet).")
    text = " ".join(str(v) for v in render(platform, p).values())
    if "[ADD:" in text:
        err("Draft still contains an [ADD: ...] placeholder to fill in.")
    if EMAIL.search(text):
        warn("Contains an email address.")
    if PHONE.search(text):
        warn("Contains something that looks like a phone number.")
    # numbers in the draft that appear nowhere in your confirmed facts or the plan item are suspect
    known = " ".join(r["content"] for r in c.execute(
        "SELECT content FROM facts WHERE status='confirmed' AND privacy='public_ok'"))
    known += " ".join(f"{r['title']} {r['angle'] or ''}" for r in c.execute(
        "SELECT title, angle FROM plan_items WHERE platform=?", (platform,)))
    known_nums = set(re.findall(r"\d+(?:[.,]\d+)?", known))
    odd = sorted({n for n in re.findall(r"(?<![#\w])\d+(?:[.,]\d+)?", text) if n not in known_nums})
    if odd:
        warn("Numbers not found in your facts, please verify they are true: " + ", ".join(odd[:8]))
    # private / ask-first facts: flag if several distinctive tokens from one appear in the draft
    low = text.lower()
    for f in c.execute("SELECT content FROM facts WHERE status!='rejected' AND privacy IN ('private','ask_first')"):
        toks = {t for t in re.findall(r"[A-Za-z0-9]{5,}", f["content"].lower())}
        hits = [t for t in toks if t in low]
        if toks and len(hits) >= max(2, len(toks) // 2):
            warn(f"May reveal a fact you marked private/ask-first: \"{f['content'][:70]}\"")
    for m in media_rows(c, p["media_ids"]):
        if not media_intact(m):
            err(f"Media '{m['name']}' is missing or changed on disk.")
    return out


# ---------- drafting ----------
def _validate_payload(platform: str):
    def v(d: Any) -> dict:
        if not isinstance(d, dict):
            raise ValueError("expected an object")
        n = normalise(platform, d)
        if not any(n[f] for f in TEXT_FIELDS[platform][:1]):
            raise ValueError(f"missing '{TEXT_FIELDS[platform][0]}'")
        return n
    return v


def _facts_text(c: sqlite3.Connection) -> str:
    rows = c.execute("SELECT pillar, category, content FROM facts WHERE status='confirmed' "
                     "AND privacy='public_ok' ORDER BY id DESC LIMIT 80").fetchall()
    return "\n".join(f"- [{r['pillar']}/{r['category']}] {r['content']}" for r in rows)


def save_draft(c: sqlite3.Connection, item_id: int, payload: dict, author: str, extra: dict | None = None) -> int:
    item = c.execute("SELECT * FROM plan_items WHERE id=?", (item_id,)).fetchone()
    if not item:
        raise LookupError("Item not found")
    if item["status"] in ("posted", "rejected", "cancelled"):
        raise ValueError(f"Item is {item['status']}; it cannot be drafted.")
    p = normalise(item["platform"], payload)
    media_rows(c, p["media_ids"])  # validates ids
    checks = run_checks(c, item["platform"], item["format"], p)
    ver = c.execute("SELECT COALESCE(MAX(version),0)+1 FROM drafts WHERE item_id=?", (item_id,)).fetchone()[0]
    cur = c.execute("INSERT INTO drafts (item_id, version, payload, author, checks) VALUES (?,?,?,?,?)",
                    (item_id, ver, json.dumps(p), author, json.dumps(checks)))
    did = cur.lastrowid
    if item["status"] in ("approved", "scheduled"):  # editing after approval voids the approval
        c.execute("UPDATE publish_jobs SET status='cancelled', error='draft edited after approval' "
                  "WHERE item_id=? AND status IN ('queued','needs_confirm')", (item_id,))
        ledger.log(c, "system", "approval_invalidated", "plan_item", item_id, {"new_draft": did})
    c.execute("UPDATE plan_items SET status='drafted' WHERE id=?", (item_id,))
    ledger.log(c, "content_agent" if author == "agent" else "user",
               "draft_created" if author == "agent" else "user_content_supplied", "draft", did,
               {"item_id": item_id, "version": ver, "errors": sum(x["level"] == "error" for x in checks),
                **(extra or {})})
    return did


def generate_draft(c: sqlite3.Connection, item_id: int, instruction: str = "") -> int:
    item = c.execute("SELECT * FROM plan_items WHERE id=?", (item_id,)).fetchone()
    if not item:
        raise LookupError("Item not found")
    prof = c.execute("SELECT body FROM profile_versions ORDER BY number DESC LIMIT 1").fetchone()
    if not prof:
        raise ValueError("Generate a profile first.")
    voice = json.loads(prof["body"]).get("voice_guide", {})
    rules, shape = PLATFORM_RULES[item["platform"]]
    system = DRAFT_SYSTEM.format(platform_rules=rules, shape=shape)
    prev = c.execute("SELECT payload FROM drafts WHERE item_id=? ORDER BY version DESC LIMIT 1", (item_id,)).fetchone()
    user = (f"VOICE GUIDE: {json.dumps(voice)}\n\nFACTS YOU MAY USE:\n{_facts_text(c)}\n\n"
            f"POST TO WRITE: platform={item['platform']} format={item['format']} theme={item['theme']}\n"
            f"Title: {item['title']}\nAngle: {item['angle']}\n"
            + (f"\nPREVIOUS DRAFT (revise it):\n{prev['payload']}\n" if prev and instruction else "")
            + f"\nUSER INSTRUCTION: {instruction or 'none'}")
    payload, usage = llm.structured(system, user, _validate_payload(item["platform"]))
    return save_draft(c, item_id, payload, "agent", {"usage": usage, "instruction": instruction})


# ---------- approval ----------
def approve(c: sqlite3.Connection, draft_id: int, notes: str = "", post_now: bool = False,
            scheduled_at: str | None = None) -> dict:
    from datetime import datetime
    d = c.execute("SELECT * FROM drafts WHERE id=?", (draft_id,)).fetchone()
    if not d:
        raise LookupError("Draft not found")
    item = c.execute("SELECT * FROM plan_items WHERE id=?", (d["item_id"],)).fetchone()
    latest = c.execute("SELECT MAX(id) FROM drafts WHERE item_id=?", (d["item_id"],)).fetchone()[0]
    if d["id"] != latest:
        raise ValueError("Only the latest draft of an item can be approved.")
    if item["status"] in ("posted", "rejected", "cancelled"):
        raise ValueError(f"Item is {item['status']}.")
    checks = run_checks(c, item["platform"], item["format"], json.loads(d["payload"]))  # re-run: media may have changed
    errors = [x["msg"] for x in checks if x["level"] == "error"]
    if errors:
        raise ValueError("Fix these before approving: " + "; ".join(errors))
    when = datetime.now().strftime("%Y-%m-%dT%H:%M") if post_now else (
        scheduled_at or item["scheduled_at"] or datetime.now().strftime("%Y-%m-%dT%H:%M"))
    datetime.strptime(when, "%Y-%m-%dT%H:%M")
    h = payload_hash(c, item["platform"], json.loads(d["payload"]))
    cur = c.execute("INSERT INTO approvals (draft_id, payload_hash, notes) VALUES (?,?,?)", (draft_id, h, notes))
    c.execute("UPDATE publish_jobs SET status='cancelled', error='superseded by a newer approval' "
              "WHERE item_id=? AND status IN ('queued','needs_confirm')", (item["id"],))
    job = c.execute("INSERT INTO publish_jobs (approval_id, item_id, platform, scheduled_at) VALUES (?,?,?,?)",
                    (cur.lastrowid, item["id"], item["platform"], when))
    c.execute("UPDATE plan_items SET status='approved', scheduled_at=? WHERE id=?", (when, item["id"]))
    ledger.log(c, "user", "approved", "draft", draft_id,
               {"item_id": item["id"], "hash": h, "scheduled_at": when, "notes": notes})
    ledger.log(c, "system", "scheduled", "publish_job", job.lastrowid, {"item_id": item["id"], "at": when})
    return {"approval_id": cur.lastrowid, "job_id": job.lastrowid, "scheduled_at": when, "hash": h}


# ---------- media ----------
def save_image(c: sqlite3.Connection, name: str, data: bytes) -> int:
    """Re-encode the image, dropping EXIF (GPS/location and device data)."""
    import io
    try:
        img = Image.open(io.BytesIO(data))
        img.load()
    except Exception as e:
        raise ValueError(f"Not a readable image: {e}") from e
    fmt = "PNG" if img.format == "PNG" else "JPEG"
    if fmt == "JPEG" and img.mode not in ("RGB", "L"):
        img = img.convert("RGB")
    # Pillow only writes EXIF/metadata when asked to, so a plain re-save drops GPS and device data.
    clean = img
    config.ensure_dirs()
    token = secrets.token_urlsafe(16)
    ext = ".png" if fmt == "PNG" else ".jpg"
    path = config.UPLOAD_DIR / f"media_{token}{ext}"
    clean.save(path, fmt, **({"quality": 92} if fmt == "JPEG" else {}))
    checksum = hashlib.sha256(path.read_bytes()).hexdigest()
    cur = c.execute("INSERT INTO media (name, path, mime, checksum, public_token) VALUES (?,?,?,?,?)",
                    (re.sub(r"[^A-Za-z0-9._-]", "_", name)[:100], str(path),
                     "image/png" if fmt == "PNG" else "image/jpeg", checksum, token))
    ledger.log(c, "user", "media_added", "media", cur.lastrowid, {"name": name, "exif_stripped": True})
    return cur.lastrowid
