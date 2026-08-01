"""Horloge de reference lue en base (PLAN section 126).

Le systeme date tout en UTC et refuse les datetimes naifs, mais rien dans le
code ne protege d'une horloge locale fausse. Or une derive de quelques
minutes suffit a casser des garanties silencieusement :

- la barriere anti-look-ahead ferme les bougies sur `close_time <= as_of` ;
- `confirmed_at` interdit d'utiliser un swing avant sa confirmation ;
- les approbations d'execution et les setups expirent sur une duree.

PostgreSQL fournit une seconde horloge deja disponible. `now()` est ecarte au
profit de `clock_timestamp()` : le premier rend l'heure de **debut de
transaction**, ce qui mesurerait la duree de la transaction autant que la
derive reelle.

Limite assumee : si PostgreSQL tourne sur le meme hote que le service, les
deux horloges sont la meme et la comparaison ne prouve rien. La garantie NTP
reelle reste au niveau systeme (`deploy/systemd/hermes-ntp-check.service`,
`docs/runbooks/vps-operations.md`) ; cette sonde detecte la derive **entre
machines**, pas l'absence de NTP sur une machine unique.
"""

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncEngine

from apps.bootstrap.sequence import ClockReading
from domain.clock import ensure_utc

SOURCE = "postgresql.clock_timestamp"


class PostgresReferenceClock:
    """Lit l'heure du serveur PostgreSQL."""

    def __init__(self, engine: AsyncEngine) -> None:
        self._engine = engine

    async def read(self) -> ClockReading:
        async with self._engine.connect() as connection:
            value = (await connection.execute(text("SELECT clock_timestamp()"))).scalar_one()
        return ClockReading(source=SOURCE, at=ensure_utc(value))


__all__ = ["SOURCE", "PostgresReferenceClock"]
