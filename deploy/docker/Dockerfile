# syntax=docker/dockerfile:1
#
# Image commune a tous les services Python du systeme.
# Le service demarre est choisi par la commande, pas par l'image.
#
# Aucun secret n'est integre a l'image (PLAN section 127) : tout passe par
# l'environnement au demarrage du conteneur.

FROM python:3.12-slim AS base

ENV PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1 \
    PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1

WORKDIR /app

# curl sert au HEALTHCHECK ; aucune dependance de build inutile n'est laissee.
RUN apt-get update \
    && apt-get install --no-install-recommends -y curl \
    && rm -rf /var/lib/apt/lists/*

# Couche de dependances separee : le cache n'est invalide que si les
# dependances changent, pas a chaque modification de code.
COPY pyproject.toml README.md ./
RUN python -m pip install --upgrade pip setuptools wheel \
    && python -m pip install .

COPY alembic.ini ./
COPY domain ./domain
COPY infrastructure ./infrastructure
COPY apps ./apps
COPY engines ./engines
COPY gateways ./gateways
COPY mcp ./mcp
COPY agents ./agents
COPY db ./db
COPY scripts ./scripts

# Utilisateur non privilegie.
RUN useradd --create-home --uid 10001 hermes \
    && chown -R hermes:hermes /app
USER hermes

EXPOSE 8000

HEALTHCHECK --interval=30s --timeout=5s --start-period=20s --retries=3 \
    CMD curl --fail --silent http://localhost:8000/health/live || exit 1

CMD ["uvicorn", "apps.control_api.main:app", "--host", "0.0.0.0", "--port", "8000"]
