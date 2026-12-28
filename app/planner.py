"""Strategy/Plan Agent: settings, scheduling slots, plan generation and revision."""
import json
import sqlite3
from datetime import datetime, timedelta
from typing import Any

from . import ledger, llm

PLATFORMS = ("linkedin", "instagram", "youtube")
FORMATS = {"linkedin": ["text", "image"], "instagram": ["image", "carousel", "reel"],
           "youtube": ["video", "short"]}
DEFAULT_PILLAR = {"linkedin": "professional", "instagram": "personal", "youtube": "personal"}
DAYS = ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"]
CARRY_STATUSES = ("accepted", "drafted", "approved", "scheduled", "posted", "failed")

DEFAULT_SETTINGS: dict[str, Any] = {
    "cadence": {
        "linkedin": {"per_week": 3, "days": ["Mon", "Wed", "Fri"], "time": "09:00"},
        "instagram": {"per_week": 2, "days": ["Sat", "Sun"], "time": "18:00"},
        "youtube": {"per_week": 0.5, "days": ["Sun"], "time": "11:00"},
    },
    "horizon_weeks": 4,
    "time_budget_hours": 5,
    "constraints": "",
    "dry_run": True,       # safe default: publishing is simulated until switched off
    "kill_switch": False,  # pauses all publishing
}


# ---------- settings ----------
def get_settings(c: sqlite3.Connection) -> dict[str, Any]:
    out = json.loads(json.dumps(DEFAULT_SETTINGS))
    for r in c.execute("SELECT key, value FROM settings"):
        out[r["key"]] = json.loads(r["value"])
    return out


def set_setting(c: sqlite3.Connection, key: str, value: Any) -> None:
    c.execute("INSERT INTO settings (key, value) VALUES (?,?) "
              "ON CONFLICT(key) DO UPDATE SET value=excluded.value", (key, json.dumps(value)))


def validate_cadence(cad: Any) -> dict:
    if not isinstance(cad, dict):
        raise ValueError("cadence must be an object")
    out = {}
    for p in PLATFORMS:
        v = cad.get(p)
        if v is None:
            continue
        per_week = float(v.get("per_week", 0))
        days = [d for d in v.get("days", []) if d in DAYS]
        t = str(v.get("time", "09:00"))
        datetime.strptime(t, "%H:%M")
        if per_week < 0 or per_week > 14:
            raise ValueError(f"{p}: per_week must be between 0 and 14")
        if per_week > 0 and not days:
            raise ValueError(f"{p}: choose at least one posting day")
        out[p] = {"per_week": per_week, "days": days, "time": t}
    return out


def capacity_warning(c: sqlite3.Connection) -> str | None:
    """Rough check: ~45 min per post against the weekly time budget."""
    s = get_settings(c)
    posts = sum(v["per_week"] for v in s["cadence"].values())
    hours = posts * 0.75
    if hours > float(s["time_budget_hours"]):
        return (f"Cadence needs about {hours:.1f} h/week (about 45 min per post) but your budget is "
                f"{s['time_budget_hours']} h/week.")
    return None


# ---------- slots ----------
def slots(platform: str, cadence: dict, start: datetime, weeks: int) -> list[str]:
    cfg = cadence.get(platform)
    if not cfg or cfg["per_week"] <= 0:
        return []
    hh, mm = map(int, cfg["time"].split(":"))
    days = sorted(cfg["days"], key=DAYS.index)
    out: list[str] = []
    monday = (start - timedelta(days=start.weekday())).replace(hour=0, minute=0, second=0, microsecond=0)
    per_week = cfg["per_week"]
    carry = 0.0
    for w in range(weeks):
        carry += per_week
        n = int(carry)          # whole posts due this week (handles 0.5/week)
        carry -= n
        for d in days[:n] if n <= len(days) else days:
            dt = monday + timedelta(weeks=w, days=DAYS.index(d), hours=hh, minutes=mm)
            if dt > start:
                out.append(dt.strftime("%Y-%m-%dT%H:%M"))
    return out


def _free_slots(c, platform: str, cadence: dict, need: int, taken: set[str], start: datetime) -> list[str]:
    got: list[str] = []
    weeks = 4
    while len(got) < need and weeks <= 52:
        got = [s for s in slots(platform, cadence, start, weeks) if s not in taken]
        weeks += 4
    return got[:need]


# ---------- LLM ----------
PLAN_SYSTEM = """You are a personal-brand strategist. Build a social engagement plan for ONE person.
Use ONLY the facts in the profile; never invent achievements, places or numbers.
Platforms: linkedin = professional pillar (thought leadership, project lessons, career insights).
instagram and youtube = personal pillar (singing, biking, travel, hobbies, life beyond work).
Allowed formats: linkedin {li}; instagram {ig}; youtube {yt}.
Rules: vary themes; tie each item to the person's aspirations; respect constraints; do not repeat rejected ideas
or the reasons they were rejected; each item needs a concrete hook in "angle" and a one-sentence "rationale"
that cites which part of the profile it draws on.
Return JSON: {{"items": [{{"platform": str, "pillar": "professional"|"personal", "theme": str, "format": str,
"title": str, "angle": str, "rationale": str}}]}}
Return exactly the requested number of items per platform."""


def _validate_items(data: Any) -> list[dict]:
    if not isinstance(data, dict) or not isinstance(data.get("items"), list):
        raise ValueError("expected {'items': [...]}")
    out = []
    for it in data["items"]:
        if not isinstance(it, dict):
            continue
        p = str(it.get("platform", "")).lower()
        title = str(it.get("title", "")).strip()
        if p not in PLATFORMS or not title:
            continue
        fmt = str(it.get("format", "")).lower()
        pillar = str(it.get("pillar", "")).lower()
        out.append({
            "platform": p,
            "pillar": pillar if pillar in ("professional", "personal") else DEFAULT_PILLAR[p],
            "theme": str(it.get("theme", "")).strip()[:120],
            "format": fmt if fmt in FORMATS[p] else FORMATS[p][0],
            "title": title[:200],
            "angle": str(it.get("angle", "")).strip(),
            "rationale": str(it.get("rationale", "")).strip(),
        })
    if not out:
        raise ValueError("no valid items returned")
    return out


def _context(c: sqlite3.Connection) -> tuple[dict, int, str]:
    prof = c.execute("SELECT * FROM profile_versions ORDER BY number DESC LIMIT 1").fetchone()
    if not prof:
        raise ValueError("Generate a profile first (Profile tab).")
    asp = c.execute("SELECT pillar, platform, goal, audience, priority FROM aspirations "
                    "WHERE status='active' ORDER BY priority, id").fetchall()
    if not asp:
        raise ValueError("Add at least one aspiration first (Aspirations tab).")
    rej = c.execute("SELECT title, rejection_reason FROM plan_items WHERE status='rejected' "
                    "AND rejection_reason IS NOT NULL AND rejection_reason != '' ORDER BY id DESC LIMIT 20").fetchall()
    s = get_settings(c)
    text = (
        "PROFILE (version %d):\n%s\n\nASPIRATIONS:\n%s\n\nCONSTRAINTS: %s\n\nPREVIOUSLY REJECTED (avoid):\n%s"
        % (prof["number"], prof["body"],
           "\n".join(f"- [{a['pillar']}/{a['platform'] or 'any'}] {a['goal']} (audience: {a['audience'] or 'n/a'})" for a in asp),
           s["constraints"] or "none",
           "\n".join(f"- {r['title']}: {r['rejection_reason']}" for r in rej) or "none"))
    return json.loads(prof["body"]), prof["number"], text


def _ask_items(system: str, body: str, wants: dict[str, int]) -> tuple[list[dict], dict]:
    """One narrow LLM call per platform: smaller outputs are far more reliable on free models."""
    items: list[dict] = []
    usage = {"prompt_tokens": 0, "completion_tokens": 0}
    for p, n in wants.items():
        if n <= 0:
            continue
        got, u = llm.structured(system, f"{body}\n\nITEMS REQUESTED: {p}: {n}", _validate_items)
        items += [i for i in got if i["platform"] == p][:n]
        for k in usage:
            usage[k] += u.get(k, 0)
    return items, usage


def _insert_item(c, plan_id: int, it: dict, scheduled: str | None, origin="agent") -> int:
    cur = c.execute(
        "INSERT INTO plan_items (plan_id, platform, pillar, theme, format, title, angle, rationale, "
        "scheduled_at, origin) VALUES (?,?,?,?,?,?,?,?,?,?)",
        (plan_id, it["platform"], it["pillar"], it.get("theme"), it["format"], it["title"],
         it.get("angle"), it.get("rationale"), scheduled, origin))
    return cur.lastrowid


def current_plan(c) -> sqlite3.Row | None:
    return c.execute("SELECT * FROM plans ORDER BY version DESC LIMIT 1").fetchone()


def generate_plan(c: sqlite3.Connection, instruction: str = "") -> dict:
    """New plan version. Proposed items are replaced; locked/accepted/in-flight items carry over."""
    _, pv, ctx = _context(c)
    s = get_settings(c)
    weeks = int(s["horizon_weeks"])
    start = datetime.now().replace(second=0, microsecond=0)
    old = current_plan(c)
    carried = []
    if old:
        carried = c.execute(
            "SELECT * FROM plan_items WHERE plan_id=? AND (locked=1 OR status IN (%s))"
            % ",".join("?" * len(CARRY_STATUSES)), (old["id"], *CARRY_STATUSES)).fetchall()
    need: dict[str, int] = {}
    free: dict[str, list[str]] = {}
    carried_slots = {r["scheduled_at"] for r in carried if r["scheduled_at"]}
    for p in PLATFORMS:
        all_slots = slots(p, s["cadence"], start, weeks)
        have = sum(1 for r in carried if r["platform"] == p and r["status"] not in ("posted",))
        free[p] = [x for x in all_slots if x not in carried_slots]
        need[p] = max(0, min(len(all_slots) - have, len(free[p])))
    if not any(need.values()):
        raise ValueError("Cadence leaves no open slots. Raise the frequency or horizon in Aspirations.")
    system = PLAN_SYSTEM.format(li="/".join(FORMATS["linkedin"]), ig="/".join(FORMATS["instagram"]),
                                yt="/".join(FORMATS["youtube"]))
    items, usage = _ask_items(system, f"{ctx}\n\nUSER INSTRUCTION: {instruction or 'none'}", need)

    version = (old["version"] + 1) if old else 1
    cur = c.execute("INSERT INTO plans (version, reason, profile_version) VALUES (?,?,?)",
                    (version, instruction or ("Initial plan" if not old else "Regenerated"), pv))
    plan_id = cur.lastrowid
    if old:  # move carried items; supersede the rest
        for r in carried:
            c.execute("UPDATE plan_items SET plan_id=? WHERE id=?", (plan_id, r["id"]))
        c.execute("UPDATE plan_items SET status='cancelled', rejection_reason=COALESCE(rejection_reason,?) "
                  "WHERE plan_id=? AND status='proposed'", (f"superseded by plan v{version}", old["id"]))
    added = 0
    for p in PLATFORMS:
        mine = [i for i in items if i["platform"] == p][: need[p]]
        for it, slot in zip(mine, free[p]):
            iid = _insert_item(c, plan_id, it, slot)
            ledger.log(c, "plan_agent", "item_added", "plan_item", iid, {"title": it["title"], "platform": p})
            added += 1
    ledger.log(c, "plan_agent", "plan_generated" if not old else "plan_reoriented", "plan", plan_id,
               {"version": version, "instruction": instruction, "added": added, "carried": len(carried),
                "usage": usage})
    return {"plan_id": plan_id, "version": version, "added": added, "carried": len(carried)}


def suggest_more(c: sqlite3.Connection, platform: str | None, count: int, instruction: str) -> int:
    """Append extra proposed items to the current plan (the 'ask for more items' path)."""
    plan = current_plan(c)
    if not plan:
        raise ValueError("Generate a plan first.")
    _, _, ctx = _context(c)
    s = get_settings(c)
    platforms = [platform] if platform else list(PLATFORMS)
    count = max(1, min(int(count), 10))
    taken = {r["scheduled_at"] for r in c.execute(
        "SELECT scheduled_at FROM plan_items WHERE plan_id=? AND status NOT IN ('rejected','cancelled')",
        (plan["id"],)) if r["scheduled_at"]}
    start = datetime.now().replace(second=0, microsecond=0)
    system = PLAN_SYSTEM.format(li="/".join(FORMATS["linkedin"]), ig="/".join(FORMATS["instagram"]),
                                yt="/".join(FORMATS["youtube"]))
    existing = [r["title"] for r in c.execute(
        "SELECT title FROM plan_items WHERE plan_id=? AND status NOT IN ('rejected','cancelled')", (plan["id"],))]
    body = (f"{ctx}\n\nALREADY IN PLAN (do not duplicate):\n" + "\n".join(f"- {t}" for t in existing) +
            f"\n\nUSER INSTRUCTION: {instruction or 'more ideas'}")
    items, usage = _ask_items(system, body, {p: count for p in platforms})
    added = 0
    for p in platforms:
        mine = [i for i in items if i["platform"] == p][:count]
        sl = _free_slots(c, p, s["cadence"], len(mine), taken, start)
        for i, it in enumerate(mine):
            slot = sl[i] if i < len(sl) else None
            if slot:
                taken.add(slot)
            iid = _insert_item(c, plan["id"], it, slot)
            ledger.log(c, "plan_agent", "item_added", "plan_item", iid,
                       {"title": it["title"], "platform": p, "instruction": instruction})
            added += 1
    ledger.log(c, "plan_agent", "items_suggested", "plan", plan["id"],
               {"added": added, "instruction": instruction, "usage": usage})
    return added


def regenerate_item(c: sqlite3.Connection, item_id: int, instruction: str) -> None:
    """Same slot, new angle. Locked items and anything past 'accepted' are not regenerated."""
    it = c.execute("SELECT * FROM plan_items WHERE id=?", (item_id,)).fetchone()
    if not it:
        raise LookupError("Item not found")
    if it["locked"] or it["status"] not in ("proposed", "accepted"):
        raise ValueError("Only unlocked proposed/accepted items can be regenerated.")
    _, _, ctx = _context(c)
    system = PLAN_SYSTEM.format(li="/".join(FORMATS["linkedin"]), ig="/".join(FORMATS["instagram"]),
                                yt="/".join(FORMATS["youtube"]))
    user = (f"{ctx}\n\nREPLACE THIS ITEM with a clearly different idea for {it['platform']}:\n"
            f"{it['title']} / {it['angle']}\nUSER INSTRUCTION: {instruction or 'fresh angle'}\n\n"
            f"ITEMS REQUESTED: {it['platform']}: 1")
    items, usage = llm.structured(system, user, _validate_items)
    new = next((i for i in items if i["platform"] == it["platform"]), items[0])
    c.execute("UPDATE plan_items SET theme=?, format=?, title=?, angle=?, rationale=?, pillar=?, "
              "status='proposed' WHERE id=?",
              (new["theme"], new["format"], new["title"], new["angle"], new["rationale"],
               new["pillar"] if new["platform"] == it["platform"] else it["pillar"], item_id))
    ledger.log(c, "plan_agent", "item_regenerated", "plan_item", item_id,
               {"before": {"title": it["title"], "angle": it["angle"]}, "after": {"title": new["title"]},
                "instruction": instruction, "usage": usage})
