"""Setup de l'auth Bandcamp : login via navigateur piloté (Playwright), puis
sauvegarde chiffrée des cookies + fan_id. Cf. spec §15.

Le cookie de session 'identity' est httpOnly (illisible en JS) : on passe donc par
un vrai navigateur. L'utilisateur se connecte normalement (gère 2FA/captcha) ;
l'outil récupère ensuite les cookies du contexte + le fan_id de la page."""
import json
import time
from urllib.parse import unquote

from .bandcamp import fan_id_from_blob, fetch_blob
from .secrets_store import save_json

LOGIN_URL = "https://bandcamp.com/login"
HOME_URL = "https://bandcamp.com/"

def _bc_cookies(context):
    return {c["name"]: c["value"] for c in context.cookies()
            if "bandcamp.com" in c["domain"]}

def _fan_id_from_identity(identity: str):
    raw = unquote(identity or "")
    for part in reversed(raw.split("\t")):
        part = part.strip()
        if not (part.startswith("{") and part.endswith("}")):
            continue
        try:
            data = json.loads(part)
        except json.JSONDecodeError:
            continue
        if data.get("id"):
            return data["id"]
    return None

def _fan_id_from_cookies(cookies: dict):
    fan_id = cookies.get("fan_id")
    if fan_id and str(fan_id).isdigit():
        return int(fan_id)
    identity = cookies.get("identity")
    if identity:
        return _fan_id_from_identity(identity)
    return None

def _fan_id_from_home(cookies: dict):
    return fan_id_from_blob(fetch_blob(HOME_URL, cookies))

def capture_auth(timeout_sec: int = 300, headless: bool = False, verbose: bool = False):
    """Ouvre le navigateur, attend le login, sauvegarde l'auth chiffrée.
    Retourne {fan_id, cookie_count}."""
    try:
        from playwright.sync_api import sync_playwright
    except ImportError as e:
        raise RuntimeError(
            "Playwright non installé. Faire : pip install playwright "
            "&& python -m playwright install chromium"
        ) from e

    fan_id = None
    saw_identity = False
    last_probe_at = 0.0
    with sync_playwright() as p:
        browser = p.chromium.launch(headless=headless)
        context = browser.new_context()
        page = context.new_page()
        page.goto(LOGIN_URL, wait_until="domcontentloaded")
        if verbose:
            print("Attente du login Bandcamp dans le navigateur…", flush=True)
        deadline = time.time() + timeout_sec
        while time.time() < deadline:
            cookies = _bc_cookies(context)
            if "identity" in cookies:                     # session établie
                if not saw_identity and verbose:
                    print("Login détecté, récupération du fan_id…", flush=True)
                saw_identity = True
                fan_id = _fan_id_from_home(cookies)
                if not fan_id:
                    fan_id = _fan_id_from_cookies(cookies)
                if fan_id:
                    break
            elif verbose and time.time() - last_probe_at >= 15:
                print("Toujours en attente du login…", flush=True)
                last_probe_at = time.time()
            time.sleep(2)
        cookies = _bc_cookies(context)
        browser.close()

    if not fan_id or "identity" not in cookies:
        detail = "fan_id introuvable après login" if saw_identity else "login non détecté"
        raise RuntimeError(f"{detail} (timeout) — réessaie.")
    save_json("bandcamp_auth.enc", {"fan_id": fan_id, "cookies": cookies})
    return {"fan_id": fan_id, "cookie_count": len(cookies)}
