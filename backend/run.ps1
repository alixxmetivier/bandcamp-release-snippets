# Lance le backend borné sur 127.0.0.1 (accès distant via `tailscale serve`, cf. README).
# Usage : depuis backend\  ->  .\run.ps1
# Cible identique pour un lancement manuel et pour une tâche du Planificateur Windows.
$ErrorActionPreference = "Stop"
Set-Location -Path $PSScriptRoot
& "$PSScriptRoot\.venv\Scripts\Activate.ps1"
uvicorn app.main:app --host 127.0.0.1 --port 8000
