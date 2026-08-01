"""Configuration centrale (PLAN section 14).

Regles :
- `demo_mode` vaut `true` par defaut ;
- aucun secret n'est stocke dans le code, uniquement dans l'environnement
  (MASTER section 23) ;
- les secrets sont typés `SecretStr` : ils n'apparaissent ni dans un `repr`,
  ni dans un log, ni dans un dump de configuration.
"""

from decimal import Decimal
from functools import lru_cache
from typing import Literal

from pydantic import Field, SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict

from domain.enums import BrokerEnvironment, Environment, TradingMode


class Settings(BaseSettings):
    """Configuration applicative, alimentee par l'environnement ou `.env`."""

    model_config = SettingsConfigDict(
        env_prefix="HERMES_",
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
        frozen=True,
    )

    # --- Application ----------------------------------------------------
    environment: Environment = Environment.DEV
    #: Vide par defaut : chaque service applique son propre nom via la
    #: fabrique commune (apps/common). L'environnement peut forcer la valeur.
    service_name: str = ""
    app_version: str = "0.1.0"
    log_level: Literal["DEBUG", "INFO", "WARNING", "ERROR", "CRITICAL"] = "INFO"
    log_format: Literal["json", "console"] = "json"

    # --- Verrou de securite demo (MASTER section 1.5, PLAN section 150) --
    demo_mode: bool = True
    broker_environment: BrokerEnvironment = BrokerEnvironment.DEMO
    trading_mode: TradingMode = TradingMode.OBSERVE
    live_trading_unlocked: bool = False
    live_trading_confirmation: SecretStr | None = None

    # --- Broker ---------------------------------------------------------
    # Reste vide tant que l'audit broker de la phase 0 n'a pas fixe l'API
    # reelle : ne jamais coder contre une API broker supposee.
    broker_base_url: str = ""
    broker_account_id: str = ""
    broker_api_key: SecretStr | None = None

    # --- Risk Engine ------------------------------------------------------
    # Equity de reference utilisee au reset journalier tant que le broker
    # n'est pas branche (audit phase 0) — backlog P4-001.
    risk_reference_equity: Decimal = Field(default=Decimal(100000), gt=0)
    risk_account_currency: str = Field(default="EUR", pattern=r"^[A-Z]{3}$")

    # --- Execution ------------------------------------------------------
    # Cle HMAC des jetons d'approbation. **Aucune valeur par defaut** :
    # une cle par defaut permettrait de forger une approbation. Absente,
    # le Gateway refuse toute execution (EXEC-018).
    execution_signing_key: SecretStr | None = None

    # --- Base de donnees ------------------------------------------------
    database_url: str = "postgresql+asyncpg://hermes:hermes@localhost:5432/hermes_forex"
    db_pool_size: int = Field(default=5, ge=1, le=50)
    db_echo: bool = False

    # --- Reseau ---------------------------------------------------------
    api_host: str = "0.0.0.0"  # noqa: S104 - conteneur : ecoute sur toutes les interfaces
    api_port: int = Field(default=8000, ge=1, le=65535)
    http_timeout_seconds: float = Field(default=10.0, gt=0)
    health_check_timeout_seconds: float = Field(default=2.0, gt=0)

    @property
    def is_production_like(self) -> bool:
        """Vrai pour les environnements ou le systeme parle a un vrai broker."""
        return self.environment in {Environment.DEMO, Environment.LIVE}


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    """Configuration mise en cache pour la duree du processus.

    Les tests appellent `get_settings.cache_clear()` apres avoir modifie
    l'environnement.
    """
    return Settings()
