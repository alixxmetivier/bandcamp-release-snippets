"""Setup interactif de l'auth Bandcamp (login navigateur). Cf. spec §15.

Usage (depuis le repo ou backend/, avec un affichage graphique) :
    python backend/setup_bandcamp.py
    # ou, depuis backend/
    python setup_bandcamp.py
"""
from app.services.bandcamp_setup import capture_auth

if __name__ == "__main__":
    print("Ouverture du navigateur — connecte-toi à Bandcamp, je m'occupe du reste…")
    res = capture_auth(verbose=True)
    print(f"OK — auth sauvegardée (chiffrée). fan_id={res['fan_id']} "
          f"| cookies={res['cookie_count']}")
