"""Horloge du systeme.

Convention non negociable (PLAN section 4) : tout est stocke et manipule en
UTC, avec des datetime timezone-aware. `datetime.utcnow()` est interdit
(il renvoie un datetime naif) et le lint le refuse via la regle DTZ.
"""

from datetime import UTC, datetime


def utc_now() -> datetime:
    """Instant courant, timezone-aware, en UTC."""
    return datetime.now(UTC)


def ensure_utc(value: datetime) -> datetime:
    """Normalise un datetime en UTC.

    Raises:
        ValueError: si le datetime est naif. Un datetime sans fuseau est une
            donnee ambigue : le systeme refuse de deviner.
    """
    if value.tzinfo is None:
        msg = "datetime naif refuse : fournir un datetime timezone-aware (UTC)"
        raise ValueError(msg)
    return value.astimezone(UTC)
