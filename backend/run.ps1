# Lance le backend en local, borné sur 127.0.0.1 (accessible depuis le PC uniquement).
# Usage : depuis backend\  ->  .\run.ps1
$ErrorActionPreference = "Stop"
Set-Location -Path $PSScriptRoot
& "$PSScriptRoot\.venv\Scripts\Activate.ps1"
uvicorn app.main:app --host 127.0.0.1 --port 8000
