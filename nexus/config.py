"""NEXUS compatibility configuration backed by AllanVA's encrypted BYOK vault.

No plaintext credential file or developer-owned key is used. ENV_FILE is retained only for legacy non-secret preferences such as VISION_MODEL.
"""
import os

ENV_FILE = os.path.expanduser("~/.nexus/.env")
_BYOK = {}
MAIN_MODEL = ""
FAST_MODEL = ""
API_URL = ""


def configure_byok(provider: dict) -> None:
    global _BYOK, MAIN_MODEL, FAST_MODEL, API_URL
    if not isinstance(provider, dict):
        raise ValueError("AllanVA provider configuration is invalid.")
    base_url = str(provider.get("base_url") or "").strip().rstrip("/")
    model = str(provider.get("model") or "").strip()
    api_key = str(provider.get("api_key") or "").strip()
    if not base_url.startswith("https://") or not model or not api_key:
        raise ValueError("AllanVA BYOK provider configuration is incomplete.")
    _BYOK = {"base_url": base_url, "model": model, "api_key": api_key}
    MAIN_MODEL = model
    FAST_MODEL = model
    API_URL = base_url + "/chat/completions"


def get_byok_config() -> dict:
    return dict(_BYOK)


def get_key() -> str:
    return str(_BYOK.get("api_key") or "")
