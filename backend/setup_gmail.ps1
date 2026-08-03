# Connexion Gmail : ouvre le consentement Google OAuth, puis ecrit token.json dans
# backend\secrets\. A lancer depuis le PC (une fenetre de consentement s'ouvre).
# Utilise le Python du venv (pas le `python` global, qui peut etre une pre-version instable).
# Usage : depuis backend\  ->  .\setup_gmail.ps1
$ErrorActionPreference = "Stop"
Set-Location -Path $PSScriptRoot

$py = Join-Path $PSScriptRoot ".venv\Scripts\python.exe"
if (-not (Test-Path $py)) {
    throw "Environnement .venv absent. Lance d'abord .\run.ps1 (il cree le venv et installe les dependances), puis relance ce script."
}

Write-Host "Ouverture du consentement Google - autorise l'acces Gmail dans le navigateur..."
& $py setup_gmail.py
