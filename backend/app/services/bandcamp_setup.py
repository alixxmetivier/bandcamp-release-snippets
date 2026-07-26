"""Setup de l'auth Bandcamp : login via navigateur piloté (Playwright), puis
sauvegarde chiffrée des cookies + fan_id. Cf. spec §15.

Le cookie de session 'identity' est httpOnly (illisible en JS) : on passe donc par
un vrai navigateur. L'utilisateur se connecte normalement (gère 2FA/captcha) ;
l'outil récupère ensuite les cookies du contexte + le fan_id de la page."""
import time
from .bandcamp import extract_data_blob, fan_id_from_blob
from .secrets_store import save_json

LOGIN_URL = "https://bandcamp.com/login"
HOME_URL = "https://bandcamp.com/"

def _bc_cookies(context):
    return {c["name"]: c["value"] for c in context.cookies()
            if "bandcamp.com" in c["domain"]}

def capture_auth(timeout_sec: int = 300, headless: bool = False):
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
    with sync_playwright() as p:
        browser = p.chromium.launch(headless=headless)
        context = browser.new_context()
        page = context.new_page()
        page.goto(LOGIN_URL)
        deadline = time.time() + timeout_sec
        while time.time() < deadline:
            if "identity" in _bc_cookies(context):        # session établie
                page.goto(HOME_URL)
                fan_id = fan_id_from_blob(extract_data_blob(page.content()))
                if fan_id:
                    break
            time.sleep(2)
        cookies = _bc_cookies(context)
        browser.close()

    if not fan_id or "identity" not in cookies:
        raise RuntimeError("Login non détecté (timeout) — réessaie.")
    save_json("bandcamp_auth.enc", {"fan_id": fan_id, "cookies": cookies})
    return {"fan_id": fan_id, "cookie_count": len(cookies)}
