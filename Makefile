# Commandes standard du projet (PLAN section 13).
#
# Sous Windows sans `make`, utiliser l'equivalent PowerShell :
#     .\scripts\make.ps1 <cible>

PYTHON ?= python
VENV := .venv
ifeq ($(OS),Windows_NT)
	VENV_BIN := $(VENV)/Scripts
else
	VENV_BIN := $(VENV)/bin
endif
PY := $(VENV_BIN)/python
COMPOSE ?= docker compose

.DEFAULT_GOAL := help
.PHONY: help setup test test-unit test-integration lint format typecheck schemas \
        schemas-check safety mcp hermes docs-check up down logs ps migrate migration downgrade \
        ci clean

help: ## Liste les cibles disponibles
	@grep -E '^[a-zA-Z_-]+:.*?## .*$$' $(MAKEFILE_LIST) \
		| awk 'BEGIN {FS = ":.*?## "}; {printf "  %-18s %s\n", $$1, $$2}'

setup: ## Cree le venv, installe les dependances et les hooks pre-commit
	$(PYTHON) -m venv $(VENV)
	$(PY) -m pip install --upgrade pip
	$(PY) -m pip install -e ".[dev]"
	$(PY) -m pre_commit install
	@echo "Copier .env.example vers .env puis adapter la configuration."

test: ## Lance toute la suite de tests
	$(PY) -m pytest

test-unit: ## Tests unitaires uniquement
	$(PY) -m pytest tests/unit

test-integration: ## Tests d'integration uniquement
	$(PY) -m pytest tests/integration

lint: ## Verifie le style et le formatage
	$(PY) -m ruff check .
	$(PY) -m ruff format --check .

format: ## Applique le formatage et les corrections automatiques
	$(PY) -m ruff check --fix .
	$(PY) -m ruff format .

typecheck: ## Verification statique des types
	$(PY) -m mypy domain infrastructure apps engines gateways mcp agents scripts

schemas: ## Regenere les contrats JSON, le catalogue MCP et les configs Hermes
	$(PY) scripts/export_schemas.py
	$(PY) scripts/export_mcp_catalogue.py
	$(PY) scripts/export_hermes_config.py

schemas-check: ## Echoue si contrats, catalogue MCP ou configs Hermes sont desynchronises
	$(PY) scripts/export_schemas.py --check
	$(PY) scripts/export_mcp_catalogue.py --check
	$(PY) scripts/export_hermes_config.py --check

safety: ## Affiche le verrou de securite demo de la configuration courante
	$(PY) scripts/check_safety.py

docs-check: ## Echoue si un document metier a change sans mise a jour de l'inventaire
	$(PY) scripts/check_source_documents.py

mcp: ## Affiche la matrice de permissions des outils MCP
	$(PY) scripts/mcp_demo.py

hermes: ## Rejoue le scenario complet WAIT -> reveil -> TRADE (PLAN §80)
	$(PY) scripts/hermes_demo.py

up: ## Demarre la stack (postgres, migrations, control-api)
	$(COMPOSE) up -d --build

down: ## Arrete la stack (les donnees sont conservees)
	$(COMPOSE) down

logs: ## Suit les logs de la stack
	$(COMPOSE) logs -f

ps: ## Etat des services
	$(COMPOSE) ps

migrate: ## Applique les migrations jusqu'a head
	$(PY) -m alembic upgrade head

migration: ## Cree une migration : make migration m="message"
	$(PY) -m alembic revision --autogenerate -m "$(m)"

downgrade: ## Revient d'une revision
	$(PY) -m alembic downgrade -1

ci: lint typecheck schemas-check docs-check test ## Chaine de verification complete

clean: ## Supprime les artefacts de build et de cache
	rm -rf .pytest_cache .mypy_cache .ruff_cache htmlcov .coverage build dist *.egg-info
