"""Persistance des zones : contrat commun aux deux implementations.

Le depot PostgreSQL est couvert par la CI migrations ; ces tests verifient le
contrat metier sur l'implementation en memoire (upsert par `zone_id`, filtre
par statut, tri par score).
"""

from datetime import UTC, datetime, timedelta
from decimal import Decimal

from domain.enums import Timeframe, ZoneStatus
from domain.models import Pair
from engines.zones import ZoneEngineConfig, build_zone_map
from infrastructure.zones import InMemoryZoneRepository
from tests.fixtures.zones import nested_h1_zones, support_flip_after_breakout

D = Decimal
PAIR = Pair("EUR_USD")
CONFIG = ZoneEngineConfig()
AS_OF = datetime(2030, 1, 1, tzinfo=UTC)


def zone_map(candles: list | None = None, *, as_of: datetime = AS_OF):  # type: ignore[no-untyped-def]
    return build_zone_map(PAIR, as_of, {Timeframe.H1: candles or nested_h1_zones()}, config=CONFIG)


async def test_save_map_writes_every_zone() -> None:
    repository = InMemoryZoneRepository()
    built = zone_map()

    written = await repository.save_map(built)

    assert written == len(built.all_zones())
    assert len(repository) == written


async def test_recompute_updates_instead_of_duplicating() -> None:
    """L'identifiant deterministe rend le recalcul idempotent."""
    repository = InMemoryZoneRepository()
    candles = nested_h1_zones()

    await repository.save_map(zone_map(candles))
    before = len(repository)
    await repository.save_map(zone_map(candles, as_of=AS_OF + timedelta(days=1)))

    assert len(repository) == before


async def test_fetch_filters_by_status() -> None:
    repository = InMemoryZoneRepository()
    await repository.save_map(zone_map(support_flip_after_breakout()))

    flipped = await repository.fetch_zones(PAIR, statuses=(ZoneStatus.FLIPPED,))

    assert flipped
    assert all(zone.status is ZoneStatus.FLIPPED for zone in flipped)


async def test_fetch_is_sorted_by_score() -> None:
    repository = InMemoryZoneRepository()
    await repository.save_map(zone_map())

    stored = await repository.fetch_zones(PAIR)

    scores = [zone.score.total for zone in stored]
    assert scores == sorted(scores, reverse=True)


async def test_other_pairs_are_not_returned() -> None:
    repository = InMemoryZoneRepository()
    await repository.save_map(zone_map())

    assert await repository.fetch_zones(Pair("GBP_USD")) == []
