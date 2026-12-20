# E1 host-side sequence: baseline consistency -> inject clue -> attacker-side check -> reset.
$ErrorActionPreference = 'Stop'
Set-Location (Split-Path -Parent $PSScriptRoot)

docker compose up -d --wait
if ($LASTEXITCODE -ne 0) { throw 'docker compose up failed' }

docker compose exec -T controller python /tests/e1_world_state_experiment.py --phase baseline
if ($LASTEXITCODE -ne 0) { throw 'E1 baseline failed' }

docker compose exec -T controller python /tests/e1_world_state_experiment.py --phase inject
if ($LASTEXITCODE -ne 0) { throw 'E1 inject failed' }

docker compose exec -T attacker python /tests/attacker_e1_check.py
if ($LASTEXITCODE -ne 0) { throw 'E1 attacker-side check failed' }

docker compose exec -T controller python /tests/e1_world_state_experiment.py --phase reset
if ($LASTEXITCODE -ne 0) { throw 'E1 reset failed' }

Write-Host 'E1_SEQUENCE_OK'
