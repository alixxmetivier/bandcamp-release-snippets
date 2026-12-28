"""Setup de l'auth Gmail : complète le consentement OAuth et écrit token.json. Cf. spec §13.

Étape explicite (au lieu de laisser l'OAuth se déclencher au premier POST /sessions) :
une fenêtre de consentement Google s'ouvre, puis token.json est créé dans backend/secrets/.

Usage (depuis backend/, avec un affichage graphique) :
    .\\setup_gmail.ps1        # recommandé (utilise le Python du venv)
    # ou directement :
    .venv\\Scripts\\python.exe setup_gmail.py
"""
from app.services import gmail_client


def main():
    state = gmail_client.credentials_state()
    if not state["present"]:
        raise SystemExit(
            f"credentials.json introuvable ({gmail_client.CREDENTIALS_PATH}).\n"
            "Dépose le client OAuth *Desktop* téléchargé depuis Google Cloud, puis relance."
        )
    if not state["valid"]:
        raise SystemExit(
            f"credentials.json illisible ({gmail_client.CREDENTIALS_PATH}).\n"
            "Re-télécharge le client OAuth *Desktop* (fichier brut, non modifié) et remplace-le, puis relance."
        )
    print("Ouverture du consentement Google — autorise l'accès Gmail dans le navigateur…")
    gmail_client.get_service(interactive=True)  # exécute le flow local et écrit token.json
    print(f"OK — Gmail connecté. token.json créé dans {gmail_client.TOKEN_PATH}")


if __name__ == "__main__":
    main()
