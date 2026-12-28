"""Settings loaded from .env. The LLM is a provider-agnostic slot (any OpenAI-compatible API)."""
import os
from pathlib import Path

from dotenv import load_dotenv

ROOT = Path(__file__).resolve().parent.parent
load_dotenv(ROOT / ".env")

DATA_DIR = Path(os.getenv("DATA_DIR", ROOT / "data"))
UPLOAD_DIR = DATA_DIR / "uploads"
DB_PATH = DATA_DIR / "brand.db"


def _env(*names: str, default: str = "") -> str:
    # Env var names are case-insensitive here (the existing .env uses lower-case).
    lowered = {k.lower(): v for k, v in os.environ.items()}
    for n in names:
        v = lowered.get(n.lower())
        if v:
            return v.strip().strip('"').strip("'")
    return default


LLM_PROVIDER = _env("LLM_PROVIDER", default="groq").lower()
_PROVIDERS = {  # provider -> (default base url, default model, key env names)
    "groq": ("https://api.groq.com/openai/v1", "openai/gpt-oss-120b", ["GROQ_API_KEY"]),
    "xai": ("https://api.x.ai/v1", "grok-4", ["XAI_API_KEY", "GROK_API_KEY"]),
}
_d = _PROVIDERS.get(LLM_PROVIDER, ("", "", []))
LLM_BASE_URL = _env("LLM_BASE_URL", default=_d[0])
LLM_MODEL = _env("LLM_MODEL", default=_d[1])
LLM_API_KEY = _env("LLM_API_KEY", *_d[2])

# --- Publishing (all optional; without them jobs fall back to dry-run / assisted publish) ---
APP_PORT = int(_env("APP_PORT", default="8000"))
LINKEDIN_CLIENT_ID = _env("LINKEDIN_CLIENT_ID")
LINKEDIN_CLIENT_SECRET = _env("LINKEDIN_CLIENT_SECRET")
LINKEDIN_API_VERSION = _env("LINKEDIN_API_VERSION", default="202511")  # YYYYMM; LinkedIn sunsets old ones
INSTAGRAM_USER_ID = _env("INSTAGRAM_USER_ID")
INSTAGRAM_ACCESS_TOKEN = _env("INSTAGRAM_ACCESS_TOKEN")
GRAPH_VERSION = _env("GRAPH_API_VERSION", default="v21.0")
# Public https base URL (tunnel) that reaches this app. Instagram must download images from a public URL.
PUBLIC_BASE_URL = _env("PUBLIC_BASE_URL").rstrip("/")
GRACE_MINUTES = int(_env("LATE_GRACE_MINUTES", default="15"))
STT_MODEL = _env("STT_MODEL", default="whisper-large-v3-turbo")
VISION_MODEL = _env("VISION_MODEL", default="")

# Max characters of a document sent to the model per call (keeps free-tier calls small).
CHUNK_CHARS = 6000


def ensure_dirs() -> None:
    UPLOAD_DIR.mkdir(parents=True, exist_ok=True)
