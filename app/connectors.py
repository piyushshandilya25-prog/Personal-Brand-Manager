"""Platform connectors. Each returns (external_id, url) on publish and the live text on fetch.

IMPORTANT: written against the platforms' public API docs but NOT yet tested against live accounts
(no accounts/apps exist yet). Keep dry-run on until each connector has been tried with a throwaway post.
"""
import json
import re
import secrets
import time
from pathlib import Path
from urllib.parse import quote, urlencode

import httpx

from . import config

TOKENS = config.DATA_DIR / "tokens.json"


class PublishError(RuntimeError):
    pass


def _load_tokens() -> dict:
    return json.loads(TOKENS.read_text()) if TOKENS.exists() else {}


def _save_tokens(d: dict) -> None:
    config.ensure_dirs()
    TOKENS.write_text(json.dumps(d))


def _check(r: httpx.Response, what: str) -> httpx.Response:
    if r.status_code >= 400:
        raise PublishError(f"{what} failed: HTTP {r.status_code} {r.text[:300]}")
    return r


def norm(s: str) -> str:
    return re.sub(r"\s+", " ", s or "").strip()


# ---------------- LinkedIn ----------------
LI_AUTH = "https://www.linkedin.com/oauth/v2/authorization"
LI_TOKEN = "https://www.linkedin.com/oauth/v2/accessToken"
LI_API = "https://api.linkedin.com"
_LI_RESERVED = re.compile(r"([\\|{}@\[\]()<>*_~])")


def li_escape(text: str) -> str:
    """LinkedIn 'little text' format: escape reserved characters, keep #hashtags working."""
    text = _LI_RESERVED.sub(r"\\\1", text)
    return re.sub(r"#(?![A-Za-z0-9])", r"\\#", text)


def li_unescape(text: str) -> str:
    return re.sub(r"\\([\\|{}@\[\]()<>*_~#])", r"\1", text)


class LinkedIn:
    name = "linkedin"
    redirect_uri = f"http://localhost:{config.APP_PORT}/auth/linkedin/callback"

    def configured(self) -> bool:
        t = _load_tokens().get("linkedin", {})
        return bool(t.get("access_token") and t.get("person") and t.get("expires_at", 0) > time.time())

    def status(self) -> str:
        if not (config.LINKEDIN_CLIENT_ID and config.LINKEDIN_CLIENT_SECRET):
            return "LINKEDIN_CLIENT_ID / LINKEDIN_CLIENT_SECRET not set in .env"
        t = _load_tokens().get("linkedin")
        if not t:
            return "not connected"
        return "connected" if self.configured() else "token expired: reconnect"

    def auth_url(self) -> tuple[str, str]:
        state = secrets.token_urlsafe(16)
        q = urlencode({"response_type": "code", "client_id": config.LINKEDIN_CLIENT_ID,
                       "redirect_uri": self.redirect_uri, "state": state,
                       "scope": "openid profile w_member_social"})
        return f"{LI_AUTH}?{q}", state

    def exchange(self, code: str) -> None:
        r = _check(httpx.post(LI_TOKEN, data={
            "grant_type": "authorization_code", "code": code, "redirect_uri": self.redirect_uri,
            "client_id": config.LINKEDIN_CLIENT_ID, "client_secret": config.LINKEDIN_CLIENT_SECRET},
            timeout=30), "LinkedIn token exchange")
        tok = r.json()
        me = _check(httpx.get(f"{LI_API}/v2/userinfo",
                              headers={"Authorization": f"Bearer {tok['access_token']}"}, timeout=30),
                    "LinkedIn userinfo").json()
        d = _load_tokens()
        d["linkedin"] = {"access_token": tok["access_token"], "person": f"urn:li:person:{me['sub']}",
                         "expires_at": time.time() + int(tok.get("expires_in", 5184000)) - 300}
        _save_tokens(d)

    def _h(self, json_body=True) -> dict:
        h = {"Authorization": f"Bearer {_load_tokens()['linkedin']['access_token']}",
             "LinkedIn-Version": config.LINKEDIN_API_VERSION, "X-Restli-Protocol-Version": "2.0.0"}
        if json_body:
            h["Content-Type"] = "application/json"
        return h

    def publish(self, rendered: dict, media: list) -> tuple[str, str]:
        person = _load_tokens()["linkedin"]["person"]
        body: dict = {
            "author": person, "commentary": li_escape(rendered["text"]), "visibility": "PUBLIC",
            "distribution": {"feedDistribution": "MAIN_FEED", "targetEntities": [], "thirdPartyDistributionChannels": []},
            "lifecycleState": "PUBLISHED", "isReshareDisabledByAuthor": False}
        if len(media) > 1:
            raise PublishError("LinkedIn connector supports one image per post for now.")
        if media:
            init = _check(httpx.post(f"{LI_API}/rest/images?action=initializeUpload", headers=self._h(),
                                     json={"initializeUploadRequest": {"owner": person}}, timeout=60),
                          "LinkedIn image init").json()["value"]
            _check(httpx.put(init["uploadUrl"], content=Path(media[0]["path"]).read_bytes(),
                             headers={"Authorization": self._h()["Authorization"]}, timeout=120), "LinkedIn image upload")
            body["content"] = {"media": {"id": init["image"], "altText": rendered.get("alt_text", "")}}
        r = _check(httpx.post(f"{LI_API}/rest/posts", headers=self._h(), json=body, timeout=60), "LinkedIn post")
        urn = r.headers.get("x-restli-id") or r.headers.get("X-RestLi-Id")
        if not urn:
            raise PublishError("LinkedIn accepted the post but returned no id; check your feed manually.")
        return urn, f"https://www.linkedin.com/feed/update/{urn}/"

    def fetch(self, external_id: str) -> dict | None:
        r = httpx.get(f"{LI_API}/rest/posts/{quote(external_id, safe='')}", headers=self._h(False), timeout=30)
        if r.status_code in (401, 403):
            return None  # w_member_social cannot read posts back
        _check(r, "LinkedIn fetch")
        return {"text": li_unescape(r.json().get("commentary", ""))}


# ---------------- Instagram ----------------
class Instagram:
    name = "instagram"

    def configured(self) -> bool:
        return bool(config.INSTAGRAM_USER_ID and config.INSTAGRAM_ACCESS_TOKEN and config.PUBLIC_BASE_URL)

    def status(self) -> str:
        missing = [n for n, v in (("INSTAGRAM_USER_ID", config.INSTAGRAM_USER_ID),
                                  ("INSTAGRAM_ACCESS_TOKEN", config.INSTAGRAM_ACCESS_TOKEN),
                                  ("PUBLIC_BASE_URL (tunnel to this app)", config.PUBLIC_BASE_URL)) if not v]
        return "configured" if not missing else "missing in .env: " + ", ".join(missing)

    def _u(self, path: str) -> str:
        return f"https://graph.facebook.com/{config.GRAPH_VERSION}/{path}"

    def publish(self, rendered: dict, media: list) -> tuple[str, str]:
        if len(media) != 1:
            raise PublishError("Instagram connector publishes exactly one image per post for now.")
        img_url = f"{config.PUBLIC_BASE_URL}/m/{media[0]['public_token']}"
        tok = config.INSTAGRAM_ACCESS_TOKEN
        data = {"image_url": img_url, "caption": rendered["caption"], "access_token": tok}
        if rendered.get("alt_text"):
            data["alt_text"] = rendered["alt_text"]
        cid = _check(httpx.post(self._u(f"{config.INSTAGRAM_USER_ID}/media"), data=data, timeout=60),
                     "Instagram container").json()["id"]
        for _ in range(10):  # wait until the container is ready
            st = httpx.get(self._u(cid), params={"fields": "status_code", "access_token": tok}, timeout=30).json()
            if st.get("status_code") in ("FINISHED", None):
                break
            if st.get("status_code") == "ERROR":
                raise PublishError("Instagram could not process the image (is PUBLIC_BASE_URL reachable?).")
            time.sleep(3)
        mid = _check(httpx.post(self._u(f"{config.INSTAGRAM_USER_ID}/media_publish"),
                                data={"creation_id": cid, "access_token": tok}, timeout=60),
                     "Instagram publish").json()["id"]
        link = httpx.get(self._u(mid), params={"fields": "permalink", "access_token": tok}, timeout=30).json()
        return mid, link.get("permalink", "")

    def fetch(self, external_id: str) -> dict | None:
        r = httpx.get(self._u(external_id), params={"fields": "caption", "access_token": config.INSTAGRAM_ACCESS_TOKEN},
                      timeout=30)
        _check(r, "Instagram fetch")
        return {"caption": r.json().get("caption", "")}


LINKEDIN, INSTAGRAM = LinkedIn(), Instagram()
CONNECTORS = {"linkedin": LINKEDIN, "instagram": INSTAGRAM}  # youtube: manual until video support


def can_automate(platform: str, item_format: str) -> bool:
    if platform == "linkedin":
        return item_format in ("text", "image")
    if platform == "instagram":
        return item_format == "image"
    return False
