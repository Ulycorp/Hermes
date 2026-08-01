"""Journalisation structuree JSON (PLAN section 17).

Champs minimum garantis sur chaque ligne :
    timestamp, level, service, message, correlation_id, event_id,
    decision_id, pair

Interdictions (MASTER section 23) : ne jamais journaliser une cle d'API, un
token ou un identifiant de connexion. La redaction est appliquee par un
processeur, donc elle ne depend pas de la discipline de l'appelant.
"""

import logging
import sys
from collections.abc import MutableMapping
from typing import Any, Literal
from uuid import UUID

import structlog
from pydantic import SecretStr
from structlog.contextvars import bind_contextvars, clear_contextvars
from structlog.typing import EventDict, Processor, WrappedLogger

#: Champs de correlation toujours presents (a None si non renseignes).
CONTEXT_FIELDS: tuple[str, ...] = ("correlation_id", "event_id", "decision_id", "pair")

#: Fragments de cle declenchant une redaction. La comparaison est faite en
#: minuscules sur la cle complete, pour attraper `broker_api_key` comme
#: `authorization`.
SECRET_KEY_FRAGMENTS: tuple[str, ...] = (
    "api_key",
    "apikey",
    "authorization",
    "credential",
    "password",
    "passwd",
    "private_key",
    "secret",
    "token",
)

REDACTED = "***REDACTED***"


def _is_secret(key: object, value: object) -> bool:
    """Vrai si la cle evoque un secret ou si la valeur est un `SecretStr`."""
    lowered = str(key).lower()
    if any(fragment in lowered for fragment in SECRET_KEY_FRAGMENTS):
        return True
    return isinstance(value, SecretStr)


def _redact_secrets(_logger: WrappedLogger, _name: str, event_dict: EventDict) -> EventDict:
    """Masque toute valeur sensible avant le rendu."""
    for key, value in list(event_dict.items()):
        if _is_secret(key, value):
            event_dict[key] = REDACTED
        elif isinstance(value, MutableMapping):
            event_dict[key] = _redact_mapping(value)
    return event_dict


def _redact_mapping(mapping: MutableMapping[str, Any]) -> dict[str, Any]:
    """Applique la redaction recursivement dans un dictionnaire imbrique."""
    redacted: dict[str, Any] = {}
    for key, value in mapping.items():
        if _is_secret(key, value):
            redacted[key] = REDACTED
        elif isinstance(value, MutableMapping):
            redacted[key] = _redact_mapping(value)
        else:
            redacted[key] = value
    return redacted


def _ensure_context_fields(_logger: WrappedLogger, _name: str, event_dict: EventDict) -> EventDict:
    """Garantit la presence des champs de correlation, meme vides.

    Un champ toujours present permet d'ecrire des requetes d'observabilite
    stables (MASTER section 25).
    """
    for field in CONTEXT_FIELDS:
        value = event_dict.get(field)
        if isinstance(value, UUID):
            event_dict[field] = str(value)
        elif field not in event_dict:
            event_dict[field] = None
    return event_dict


def _add_service(service: str) -> Processor:
    def processor(_logger: WrappedLogger, _name: str, event_dict: EventDict) -> EventDict:
        event_dict.setdefault("service", service)
        return event_dict

    return processor


def configure_logging(
    *,
    service: str,
    level: str = "INFO",
    output: Literal["json", "console"] = "json",
) -> None:
    """Configure structlog et la stdlib pour ecrire du JSON sur stdout.

    Idempotent : peut etre appele plusieurs fois (tests, workers).
    """
    numeric_level = logging.getLevelNamesMapping().get(level.upper(), logging.INFO)

    renderer: Processor = (
        structlog.processors.JSONRenderer()
        if output == "json"
        else structlog.dev.ConsoleRenderer(colors=False)
    )

    structlog.configure(
        processors=[
            structlog.contextvars.merge_contextvars,
            structlog.processors.add_log_level,
            structlog.processors.TimeStamper(fmt="iso", utc=True, key="timestamp"),
            _add_service(service),
            _ensure_context_fields,
            _redact_secrets,
            structlog.processors.StackInfoRenderer(),
            structlog.processors.format_exc_info,
            structlog.processors.EventRenamer("message"),
            renderer,
        ],
        wrapper_class=structlog.make_filtering_bound_logger(numeric_level),
        logger_factory=structlog.PrintLoggerFactory(file=sys.stdout),
        cache_logger_on_first_use=False,
    )

    # Les logs stdlib (uvicorn, sqlalchemy) passent par le meme rendu.
    logging.basicConfig(format="%(message)s", stream=sys.stdout, level=numeric_level, force=True)


def get_logger(name: str | None = None) -> structlog.stdlib.BoundLogger:
    """Retourne un logger structure."""
    logger: structlog.stdlib.BoundLogger = structlog.get_logger(name)
    return logger


def bind_log_context(
    *,
    correlation_id: str | UUID | None = None,
    event_id: str | UUID | None = None,
    decision_id: str | UUID | None = None,
    pair: str | None = None,
) -> None:
    """Attache les identifiants de correlation au contexte de la tache courante.

    Permet de reconstruire la chaine evenement -> analyse -> decision -> risk
    -> execution -> position -> cloture -> post-trade (PLAN section 4).
    """
    context: dict[str, Any] = {}
    if correlation_id is not None:
        context["correlation_id"] = str(correlation_id)
    if event_id is not None:
        context["event_id"] = str(event_id)
    if decision_id is not None:
        context["decision_id"] = str(decision_id)
    if pair is not None:
        context["pair"] = pair
    if context:
        bind_contextvars(**context)


def clear_log_context() -> None:
    """Vide le contexte de journalisation (fin de requete ou de tache)."""
    clear_contextvars()
