"""Fixtures partagees.

Les tests ne doivent jamais dependre du `.env` du poste de travail : chaque
test part d'un environnement explicite.
"""

import os
from collections.abc import Iterator

import pytest

from infrastructure.config import Settings, get_settings

#: Prefixe des variables lues par `Settings`.
_ENV_PREFIX = "HERMES_"


@pytest.fixture(autouse=True)
def _isolated_environment(monkeypatch: pytest.MonkeyPatch) -> Iterator[None]:
    """Neutralise l'environnement hote et le cache de configuration."""
    for key in list(os.environ):
        if key.startswith(_ENV_PREFIX):
            monkeypatch.delenv(key, raising=False)
    get_settings.cache_clear()
    yield
    get_settings.cache_clear()


@pytest.fixture
def settings() -> Settings:
    """Configuration de test : demo, sans fichier .env."""
    return Settings(
        _env_file=None,  # type: ignore[call-arg]
        environment="test",
        service_name="test-api",
        log_format="json",
        database_url="postgresql+asyncpg://test:test@localhost:5432/test",
    )
