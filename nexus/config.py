"""NEXUS provider compatibility backed exclusively by AllanVA's encrypted BYOK vault."""
import ipaddress
import os
from urllib.parse import urlparse

ENV_FILE = os.path.expanduser("~/.nexus/.env")
_BYOK = {}
_BYOK_PROFILES = {}
_ACTIVE_BYOK = ""
MAIN_MODEL = ""
FAST_MODEL = ""
API_URL = ""


def _clean_profile(profile: dict) -> dict:
    if not isinstance(profile, dict):
        raise ValueError("AllanVA provider profile is invalid.")
    base_url = str(profile.get("base_url") or "").strip().rstrip("/")
    model = str(profile.get("model") or "").strip()
    api_key = str(profile.get("api_key") or "").strip()
    kind = str(profile.get("kind") or "openai_compat").strip().lower()
    if kind not in {"openai_compat", "anthropic", "gemini"}:
        raise ValueError("AllanVA provider type is unsupported.")
    parsed = urlparse(base_url)
    host = (parsed.hostname or "").lower()
    try:
        loopback = host == "localhost" or ipaddress.ip_address(host).is_loopback
    except ValueError:
        loopback = False
    if parsed.username or parsed.password or not (
        parsed.scheme == "https" or (
            kind == "openai_compat" and parsed.scheme == "http" and loopback
        )
    ):
        raise ValueError("Provider endpoint must use HTTPS; HTTP is allowed only for localhost/loopback OpenAI-compatible providers.")
    if not model or (not api_key and not loopback):
        raise ValueError("AllanVA BYOK provider configuration is incomplete.")
    raw_limit = profile.get("daily_token_limit", 0)
    if isinstance(raw_limit, bool):
        raise ValueError("Daily token limit must be an integer.")
    try:
        daily_limit = int(raw_limit)
    except (TypeError, ValueError):
        raise ValueError("Daily token limit must be an integer.") from None
    if daily_limit < 0 or daily_limit > 10_000_000:
        raise ValueError("Daily token limit must be between 0 and 10000000.")
    return {
        "label": str(profile.get("label") or "BYOK").strip()[:80],
        "base_url": base_url,
        "model": model,
        "vision_model": str(profile.get("vision_model") or "").strip()[:160],
        "api_key": api_key,
        "kind": kind,
        "daily_token_limit": daily_limit,
    }


def _activate(name: str) -> None:
    global _BYOK, _ACTIVE_BYOK, MAIN_MODEL, FAST_MODEL, API_URL
    if name not in _BYOK_PROFILES:
        raise ValueError("The requested BYOK provider is not configured.")
    _ACTIVE_BYOK = name
    _BYOK = dict(_BYOK_PROFILES[name])
    MAIN_MODEL = _BYOK["model"]
    FAST_MODEL = MAIN_MODEL
    API_URL = _BYOK["base_url"] + (
        "/messages" if _BYOK["kind"] == "anthropic" else
        f"/models/{_BYOK['model']}:generateContent" if _BYOK["kind"] == "gemini" else
        "/chat/completions"
    )


def configure_byok(provider: dict, profiles: dict | None = None,
                   active: str | None = None) -> None:
    global _BYOK_PROFILES
    cleaned = {}
    if isinstance(profiles, dict):
        for name, profile in profiles.items():
            slug = str(name).strip().lower()
            if not slug or len(slug) > 60:
                raise ValueError("BYOK provider profile name is invalid.")
            cleaned[slug] = _clean_profile(profile)
    if not cleaned:
        cleaned["byok"] = _clean_profile(provider)
    requested = str(active or "").strip().lower()
    if requested not in cleaned:
        active_profile = _clean_profile(provider)
        match = next((key for key, value in cleaned.items()
                      if value["base_url"] == active_profile["base_url"]
                      and value["model"] == active_profile["model"]
                      and value["kind"] == active_profile["kind"]), None)
        requested = match or next(iter(cleaned))
        cleaned.setdefault(requested, active_profile)
    _BYOK_PROFILES = cleaned
    _activate(requested)


def get_byok_config() -> dict:
    return dict(_BYOK)


def get_byok_profiles() -> dict:
    return {name: dict(profile) for name, profile in _BYOK_PROFILES.items()}


def get_active_byok_name() -> str:
    return _ACTIVE_BYOK


def set_active_byok(name: str) -> dict:
    slug = str(name or "").strip().lower()
    _activate(slug)
    return dict(_BYOK)


def get_key() -> str:
    return str(_BYOK.get("api_key") or "")
