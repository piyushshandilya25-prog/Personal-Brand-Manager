"""Profile Agent: fact extraction (per source) and profile generation (from confirmed facts)."""
from typing import Any

from . import config, ingest, llm

PRO_CATEGORIES = ["role", "project", "accomplishment", "skill", "education", "certification",
                  "opinion", "goal", "other"]
PERSONAL_CATEGORIES = ["hobby", "music", "biking", "travel", "like", "dislike", "value",
                       "story", "personality", "boundary", "other"]
PRIVACY = {"public_ok", "ask_first", "private"}

EXTRACT_SYSTEM = """You extract facts about ONE person (the author) from text they provided, to build \
their personal-brand knowledge bank.
Rules:
- Only state what the text actually says. Never invent or embellish. Keep numbers exactly as written.
- One atomic fact per item, written in third person, starting with the person's name only if given, else "Piyush".
- category must be one of: {categories}.
- privacy: "private" for sensitive items (health, family details, finances, home address, exact live location, \
employer/client confidential info, anything the author says not to share); "ask_first" if unsure; else "public_ok".
- confidence 0.0-1.0: how clearly the text states it.
Return JSON: {{"facts": [{{"category": str, "content": str, "confidence": number, "privacy": str}}]}}
If the text has no facts about the person, return {{"facts": []}}."""

PROFILE_SYSTEM = """You write a person's personal-brand profile from their CONFIRMED facts only.
Never add facts that are not in the list. Where a section has no supporting facts, use an empty list or empty string.
Return JSON with exactly these keys:
{"professional_summary": str,
 "personal_summary": str,
 "skills": [str],
 "signature_stories": [{"title": str, "hook": str, "lesson": str, "pillar": "professional"|"personal"}],
 "content_themes": [{"theme": str, "pillar": "professional"|"personal", "why": str}],
 "voice_guide": {"tone": str, "do": [str], "dont": [str], "sample_phrases": [str]},
 "gaps": [str]}
"gaps" are questions worth asking the person to strengthen the profile (max 6).
Voice guide: infer tone only from how the person's own words read; if unclear, say so."""


def _validate_facts(data: Any, categories: list[str]) -> list[dict]:
    if not isinstance(data, dict) or not isinstance(data.get("facts"), list):
        raise ValueError("expected an object with a 'facts' list")
    out = []
    for f in data["facts"]:
        if not isinstance(f, dict) or not str(f.get("content", "")).strip():
            continue
        cat = str(f.get("category", "other")).lower()
        privacy = str(f.get("privacy", "public_ok")).lower()
        try:
            conf = float(f.get("confidence", 0.7))
        except (TypeError, ValueError):
            conf = 0.7
        out.append({
            "category": cat if cat in categories else "other",
            "content": str(f["content"]).strip(),
            "confidence": max(0.0, min(1.0, conf)),
            "privacy": privacy if privacy in PRIVACY else "ask_first",
        })
    return out


def extract_facts(text: str, pillar: str) -> tuple[list[dict], dict]:
    cats = PRO_CATEGORIES if pillar == "professional" else PERSONAL_CATEGORIES
    system = EXTRACT_SYSTEM.format(categories=", ".join(cats))
    facts: list[dict] = []
    usage = {"prompt_tokens": 0, "completion_tokens": 0}
    seen: set[str] = set()
    for part in ingest.chunk(text, config.CHUNK_CHARS):
        got, u = llm.structured(system, part, lambda d: _validate_facts(d, cats))
        for k in usage:
            usage[k] += u.get(k, 0)
        for f in got:
            key = f["content"].lower()
            if key not in seen:
                seen.add(key)
                facts.append(f)
    return facts, usage


def _validate_profile(d: Any) -> dict:
    if not isinstance(d, dict):
        raise ValueError("expected an object")
    for key in ("professional_summary", "personal_summary", "skills", "signature_stories",
                "content_themes", "voice_guide", "gaps"):
        if key not in d:
            raise ValueError(f"missing key '{key}'")
    if not isinstance(d["voice_guide"], dict):
        raise ValueError("voice_guide must be an object")
    for key in ("skills", "signature_stories", "content_themes", "gaps"):
        if not isinstance(d[key], list):
            raise ValueError(f"'{key}' must be a list")
    return d


def build_profile(facts: list[dict]) -> tuple[dict, dict]:
    """facts: confirmed, non-private rows. Private facts are never sent to the model."""
    lines = [f"- [{f['pillar']}/{f['category']}] {f['content']}" for f in facts]
    return llm.structured(PROFILE_SYSTEM, "CONFIRMED FACTS:\n" + "\n".join(lines), _validate_profile)
