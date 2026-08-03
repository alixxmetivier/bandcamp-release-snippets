# Connexion Bandcamp : ouvre un navigateur pour te connecter, puis chiffre cookies + fan_id
# dans backend\secrets\. A lancer depuis le PC (une vraie fenetre Chromium s'ouvre).
# Utilise le Python du venv (pas le `python` global, qui peut etre une pre-version instable).
# Usage : depuis backend\  ->  .\setup_bandcamp.ps1
$ErrorActionPreference = "Stop"
Set-Location -Path $PSScriptRoot

$py = Join-Path $PSScriptRoot ".venv\Scripts\python.exe"
if (-not (Test-Path $py)) {
    throw "Environnement .venv absent. Lance d'abord .\run.ps1 (il cree le venv et installe les dependances), puis relance ce script."
}

Write-Host "Verification du navigateur Chromium (telecharge au besoin)..."
& $py -m playwright install chromium

Write-Host "Ouverture de la fenetre de connexion Bandcamp - connecte-toi, je m'occupe du reste..."
& $py setup_bandcamp.py
