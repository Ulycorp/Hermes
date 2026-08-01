"""Persistance des zones (MASTER section 12).

Les zones sont recalculables a volonte, mais leur persistance sert deux
besoins reels des phases suivantes :

- le Watcher (phase 9) evalue `PRICE_IN_ZONE` sans recalculer toute la carte ;
- le post-trade (phase 11) doit reconstituer les zones **telles qu'elles
  etaient** au moment de la decision.

L'ecriture est un upsert sur `zone_id` : un recalcul met a jour la ligne
existante, il ne cree jamais de doublon.
"""

from datetime import datetime
from typing import Any, Protocol

from sqlalchemy import func, select
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.ext.asyncio import AsyncSession

from domain.enums import Timeframe, ZoneStatus, ZoneType
from domain.models import Pair, Price, Zone, ZoneConfluence, ZoneMap, ZoneScore
from infrastructure.db.models import ZoneRow


class ZoneRepository(Protocol):
    """Contrat de persistance des zones."""

    async def save_map(self, zone_map: ZoneMap) -> int:
        """Enregistre toutes les zones d'une carte. Retourne le nombre ecrit."""
        ...

    async def fetch_zones(
        self, pair: Pair, *, statuses: tuple[ZoneStatus, ...] | None = None
    ) -> list[Zone]:
        """Zones connues d'une paire, triees par score decroissant."""
        ...


def _to_values(zone: Zone, *, zone_map: ZoneMap) -> dict[str, Any]:
    return {
        "id": zone.zone_id,
        "pair": str(zone.pair),
        "timeframe": zone.timeframe.value,
        "type": zone.type.value,
        "status": zone.status.value,
        "lower_bound": zone.lower_bound.value,
        "upper_bound": zone.upper_bound.value,
        "score": zone.score.total,
        "score_components": zone.score.model_dump(mode="json"),
        "touch_count": zone.touch_count,
        "reaction_count": zone.reaction_count,
        "max_reaction_atr": zone.max_reaction_atr,
        "role_flipped": zone.role_flipped,
        "level_count": zone.level_count,
        "origins": {"values": [origin.value for origin in zone.origins]},
        "confluence": {"links": [link.model_dump(mode="json") for link in zone.confluence]},
        "first_seen_at": zone.first_seen_at,
        "confirmed_at": zone.confirmed_at,
        "last_touch_at": zone.last_touch_at,
        "last_reaction_at": zone.last_reaction_at,
        "broken_at": zone.broken_at,
        "flipped_at": zone.flipped_at,
        "computed_as_of": zone_map.as_of,
        "algorithm_version": zone.algorithm_version,
        "engine_version": zone_map.engine_version,
        "config_fingerprint": zone_map.config_fingerprint,
    }


def _to_domain(row: ZoneRow) -> Zone:
    components = dict(row.score_components)
    links = row.confluence.get("links", []) if isinstance(row.confluence, dict) else []
    origins = row.origins.get("values", []) if isinstance(row.origins, dict) else []
    return Zone(
        zone_id=row.id,
        pair=Pair(row.pair),
        timeframe=Timeframe(row.timeframe),
        type=ZoneType(row.type),
        lower_bound=Price(row.lower_bound),
        upper_bound=Price(row.upper_bound),
        status=ZoneStatus(row.status),
        score=ZoneScore(**components),
        touch_count=row.touch_count,
        reaction_count=row.reaction_count,
        max_reaction_atr=row.max_reaction_atr,
        role_flipped=row.role_flipped,
        level_count=row.level_count,
        origins=origins,
        confluence=[ZoneConfluence(**link) for link in links],
        first_seen_at=row.first_seen_at,
        confirmed_at=row.confirmed_at,
        last_touch_at=row.last_touch_at,
        last_reaction_at=row.last_reaction_at,
        broken_at=row.broken_at,
        flipped_at=row.flipped_at,
        algorithm_version=row.algorithm_version,
    )


class PostgresZoneRepository:
    """Implementation PostgreSQL de `ZoneRepository`."""

    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def save_map(self, zone_map: ZoneMap) -> int:
        zones = zone_map.all_zones()
        if not zones:
            return 0
        values = [_to_values(zone, zone_map=zone_map) for zone in zones]
        statement = pg_insert(ZoneRow).values(values)
        # Un recalcul rafraichit toutes les colonnes de la zone existante ;
        # `id` reste la cle d'identite et n'est jamais reecrit.
        updatable: dict[str, Any] = {
            column: statement.excluded[column] for column in values[0] if column != "id"
        }
        updatable["updated_at"] = func.now()
        statement = statement.on_conflict_do_update(index_elements=[ZoneRow.id], set_=updatable)
        await self._session.execute(statement)
        await self._session.commit()
        return len(values)

    async def fetch_zones(
        self, pair: Pair, *, statuses: tuple[ZoneStatus, ...] | None = None
    ) -> list[Zone]:
        statement = select(ZoneRow).where(ZoneRow.pair == str(pair))
        if statuses:
            statement = statement.where(ZoneRow.status.in_([status.value for status in statuses]))
        statement = statement.order_by(ZoneRow.score.desc(), ZoneRow.lower_bound)
        rows = (await self._session.scalars(statement)).all()
        return [_to_domain(row) for row in rows]


class InMemoryZoneRepository:
    """Implementation en memoire, meme contrat (tests, scripts)."""

    def __init__(self) -> None:
        self._store: dict[str, tuple[Zone, datetime]] = {}

    async def save_map(self, zone_map: ZoneMap) -> int:
        zones = zone_map.all_zones()
        for zone in zones:
            self._store[str(zone.zone_id)] = (zone, zone_map.as_of)
        return len(zones)

    async def fetch_zones(
        self, pair: Pair, *, statuses: tuple[ZoneStatus, ...] | None = None
    ) -> list[Zone]:
        allowed = set(statuses) if statuses else None
        selected = [
            zone
            for zone, _ in self._store.values()
            if zone.pair == pair and (allowed is None or zone.status in allowed)
        ]
        selected.sort(key=lambda zone: (-zone.score.total, zone.lower_bound.value))
        return selected

    def __len__(self) -> int:
        return len(self._store)
