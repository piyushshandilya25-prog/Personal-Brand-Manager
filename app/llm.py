"""Provider-agnostic LLM client (any OpenAI-compatible API: Groq, xAI, etc.).

Every structured call is validated and retried; token usage is returned so callers can ledger it.
"""
import json
import re
import time
from typing import Any, Callable

import httpx

from . import config


class LLMError(RuntimeError):
    pass


class BadJSON(LLMError):
    """The provider itself rejected the model output as invalid JSON (retryable)."""


def _headers() -> dict[str, str]:
    if not config.LLM_API_KEY:
        raise LLMError("No API key configured. Set LLM_API_KEY (or GROQ_API_KEY) in .env.")
    return {"Authorization": f"Bearer {config.LLM_API_KEY}"}


def chat(messages: list[dict], json_mode: bool = False, temperature: float = 0.2,
         model: str | None = None, max_tokens: int = 4000) -> tuple[str, dict]:
    body: dict[str, Any] = {
        "model": model or config.LLM_MODEL,
        "messages": messages,
        "temperature": temperature,
        "max_completion_tokens": max_tokens,
    }
    if json_mode:
        body["response_format"] = {"type": "json_object"}
    for attempt in range(4):
        try:
            r = httpx.post(f"{config.LLM_BASE_URL}/chat/completions", json=body,
                           headers=_headers(), timeout=120)
        except httpx.HTTPError as e:
            raise LLMError(f"Network error calling LLM: {e}") from e
        if r.status_code != 429 or attempt == 3:
            break
        # Free tiers limit tokens per minute: wait as long as the provider asks, then retry.
        m = re.search(r"try again in ([\d.]+)s", r.text)
        time.sleep(min(float(m.group(1)) + 1 if m else 15, 60))
    if r.status_code == 429:
        raise LLMError("Rate limit reached on the LLM provider (free tier). Wait a minute and try again.")
    if r.status_code == 400 and "json_validate_failed" in r.text:
        raise BadJSON(f"LLM could not produce valid JSON: {r.text[:200]}")
    if r.status_code != 200:
        raise LLMError(f"LLM HTTP {r.status_code}: {r.text[:300]}")
    data = r.json()
    return data["choices"][0]["message"]["content"], data.get("usage", {})


def _parse_json(text: str) -> Any:
    text = text.strip()
    text = re.sub(r"^```(?:json)?\s*|\s*```$", "", text)
    return json.loads(text)


def structured(system: str, user: str, validate: Callable[[Any], Any],
               retries: int = 2) -> tuple[Any, dict]:
    """Ask for JSON, validate it, retry with the error fed back. Returns (validated, usage)."""
    messages = [{"role": "system", "content": system}, {"role": "user", "content": user}]
    usage_total = {"prompt_tokens": 0, "completion_tokens": 0}
    last_err = ""
    for _ in range(retries + 1):
        try:
            text, usage = chat(messages, json_mode=True)
        except BadJSON as e:
            last_err = str(e)
            continue
        for k in usage_total:
            usage_total[k] += usage.get(k, 0)
        try:
            return validate(_parse_json(text)), usage_total
        except (ValueError, KeyError, TypeError, json.JSONDecodeError) as e:
            last_err = str(e)
            messages += [
                {"role": "assistant", "content": text},
                {"role": "user", "content": f"That output was invalid ({last_err}). "
                                            "Return only corrected JSON matching the requested shape."},
            ]
    raise LLMError(f"Model did not return valid JSON after retries: {last_err}")


def transcribe(audio: bytes, filename: str) -> str:
    """Speech-to-text via an OpenAI-compatible /audio/transcriptions endpoint (Groq hosts Whisper)."""
    try:
        r = httpx.post(
            f"{config.LLM_BASE_URL}/audio/transcriptions",
            headers=_headers(),
            data={"model": config.STT_MODEL, "language": "en", "response_format": "json"},
            files={"file": (filename, audio)},
            timeout=300,
        )
    except httpx.HTTPError as e:
        raise LLMError(f"Network error during transcription: {e}") from e
    if r.status_code != 200:
        raise LLMError(f"Transcription HTTP {r.status_code}: {r.text[:300]}")
    return r.json().get("text", "").strip()


def describe_image(image_b64: str, mime: str) -> str:
    if not config.VISION_MODEL:
        raise LLMError("VISION_MODEL not set; image understanding is off.")
    text, _ = chat(
        [{"role": "user", "content": [
            {"type": "text", "text": "Describe this image factually in 2-4 sentences: setting, "
                                     "activity, objects, any visible text. No speculation."},
            {"type": "image_url", "image_url": {"url": f"data:{mime};base64,{image_b64}"}},
        ]}],
        model=config.VISION_MODEL,
    )
    return text.strip()
