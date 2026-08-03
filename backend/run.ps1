# Lance le backend en local, borné sur 127.0.0.1 (accessible depuis le PC uniquement).
# Au premier lancement : crée l'environnement virtuel .venv et installe les dépendances.
# Usage : depuis backend\  ->  .\run.ps1
$ErrorActionPreference = "Stop"
Set-Location -Path $PSScriptRoot

$venv = Join-Path $PSScriptRoot ".venv"
$py   = Join-Path $venv "Scripts\python.exe"

# Cherche un interpréteur Python stable (évite les pré-versions/alpha du lanceur `py`).
function Resolve-Python {
    foreach ($p in @("C:\Python312\python.exe", "C:\Python311\python.exe")) {
        if (Test-Path $p) { return ,@($p) }
    }
    if (Get-Command py -ErrorAction SilentlyContinue) {
        foreach ($v in @("3.12", "3.11")) {
            & py "-$v" -c "" 2>$null
            if ($LASTEXITCODE -eq 0) { return ,@("py", "-$v") }
        }
    }
    if (Get-Command python -ErrorAction SilentlyContinue) { return ,@("python") }
    if (Get-Command py -ErrorAction SilentlyContinue) { return ,@("py") }
    throw "Aucun interpréteur Python trouvé. Installe Python 3.11+ (https://www.python.org/)."
}

if (-not (Test-Path $py)) {
    $interp = Resolve-Python
    $exe = $interp[0]
    $rest = @(); if ($interp.Count -gt 1) { $rest = $interp[1..($interp.Count - 1)] }
    Write-Host "Premier lancement : création du venv avec '$($interp -join ' ')'…"
    & $exe @rest -m venv $venv
    & $py -m pip install --upgrade pip
    & $py -m pip install -r (Join-Path $PSScriptRoot "requirements.txt")
}

Write-Host "Démarrage sur http://localhost:8000  (Ctrl+C pour arrêter)"
& $py -m uvicorn app.main:app --host 127.0.0.1 --port 8000
