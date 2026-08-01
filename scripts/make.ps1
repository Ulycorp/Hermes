# Equivalent PowerShell du Makefile, pour les postes Windows sans `make`.
#
#   .\scripts\make.ps1 setup
#   .\scripts\make.ps1 ci

[CmdletBinding()]
param(
    [Parameter(Position = 0)]
    [ValidateSet('help', 'setup', 'test', 'test-unit', 'test-integration', 'lint',
        'format', 'typecheck', 'schemas', 'schemas-check', 'safety', 'mcp', 'hermes', 'docs-check',
        'up', 'down', 'logs', 'ps', 'migrate', 'migration', 'downgrade', 'ci', 'clean')]
    [string]$Target = 'help',

    [Parameter(Position = 1)]
    [string]$Message = ''
)

$ErrorActionPreference = 'Stop'
$root = Split-Path -Parent $PSScriptRoot
Set-Location $root

$py = Join-Path $root '.venv\Scripts\python.exe'

function Invoke-Step {
    param([string[]]$Arguments)
    Write-Host "> $py $($Arguments -join ' ')" -ForegroundColor DarkGray
    & $py @Arguments
    if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }
}

function Assert-Venv {
    if (-not (Test-Path $py)) {
        Write-Error "Environnement virtuel absent. Lancer d'abord : .\scripts\make.ps1 setup"
        exit 1
    }
}

switch ($Target) {
    'help' {
        Write-Host 'Cibles : setup, test, test-unit, test-integration, lint, format,'
        Write-Host '         typecheck, schemas, schemas-check, safety, mcp, docs-check, up,'
        Write-Host '         down, logs,'
        Write-Host '         ps, migrate, migration, downgrade, ci, clean'
    }
    'setup' {
        python -m venv .venv
        Invoke-Step @('-m', 'pip', 'install', '--upgrade', 'pip')
        Invoke-Step @('-m', 'pip', 'install', '-e', '.[dev]')
        Invoke-Step @('-m', 'pre_commit', 'install')
        Write-Host 'Copier .env.example vers .env puis adapter la configuration.'
    }
    'test' { Assert-Venv; Invoke-Step @('-m', 'pytest') }
    'test-unit' { Assert-Venv; Invoke-Step @('-m', 'pytest', 'tests/unit') }
    'test-integration' { Assert-Venv; Invoke-Step @('-m', 'pytest', 'tests/integration') }
    'lint' {
        Assert-Venv
        Invoke-Step @('-m', 'ruff', 'check', '.')
        Invoke-Step @('-m', 'ruff', 'format', '--check', '.')
    }
    'format' {
        Assert-Venv
        Invoke-Step @('-m', 'ruff', 'check', '--fix', '.')
        Invoke-Step @('-m', 'ruff', 'format', '.')
    }
    'typecheck' {
        Assert-Venv
        Invoke-Step @('-m', 'mypy', 'domain', 'infrastructure', 'apps', 'engines', 'gateways', 'mcp', 'agents', 'scripts')
    }
    'schemas' {
        Assert-Venv
        Invoke-Step @('scripts/export_schemas.py')
        Invoke-Step @('scripts/export_mcp_catalogue.py')
        Invoke-Step @('scripts/export_hermes_config.py')
    }
    'schemas-check' {
        Assert-Venv
        Invoke-Step @('scripts/export_schemas.py', '--check')
        Invoke-Step @('scripts/export_mcp_catalogue.py', '--check')
        Invoke-Step @('scripts/export_hermes_config.py', '--check')
    }
    'safety' { Assert-Venv; Invoke-Step @('scripts/check_safety.py') }
    'mcp' { Assert-Venv; Invoke-Step @('scripts/mcp_demo.py') }
    'hermes' { Assert-Venv; Invoke-Step @('scripts/hermes_demo.py') }
    'docs-check' { Assert-Venv; Invoke-Step @('scripts/check_source_documents.py') }
    'migrate' { Assert-Venv; Invoke-Step @('-m', 'alembic', 'upgrade', 'head') }
    'migration' {
        Assert-Venv
        if (-not $Message) { Write-Error 'Usage : .\scripts\make.ps1 migration "message"'; exit 1 }
        Invoke-Step @('-m', 'alembic', 'revision', '--autogenerate', '-m', $Message)
    }
    'downgrade' { Assert-Venv; Invoke-Step @('-m', 'alembic', 'downgrade', '-1') }
    'up' { docker compose up -d --build }
    'down' { docker compose down }
    'logs' { docker compose logs -f }
    'ps' { docker compose ps }
    'ci' {
        Assert-Venv
        Invoke-Step @('-m', 'ruff', 'check', '.')
        Invoke-Step @('-m', 'ruff', 'format', '--check', '.')
        Invoke-Step @('-m', 'mypy', 'domain', 'infrastructure', 'apps', 'engines', 'gateways', 'mcp', 'agents', 'scripts')
        Invoke-Step @('scripts/export_schemas.py', '--check')
        Invoke-Step @('scripts/export_mcp_catalogue.py', '--check')
        Invoke-Step @('scripts/export_hermes_config.py', '--check')
        Invoke-Step @('scripts/check_source_documents.py')
        Invoke-Step @('-m', 'pytest')
    }
    'clean' {
        foreach ($path in '.pytest_cache', '.mypy_cache', '.ruff_cache', 'htmlcov', 'build', 'dist') {
            if (Test-Path $path) { Remove-Item -Recurse -Force $path }
        }
    }
}
