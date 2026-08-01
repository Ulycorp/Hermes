"""Recalcule et persiste la carte des zones d'une paire.

Les zones sont recalculables a volonte ; leur persistance sert le Watcher
(phase 9, evaluation de `PRICE_IN_ZONE`) et la reconstruction post-trade
(phase 11). L'ecriture est un upsert sur `zone_id` : rejouer le script ne
cree jamais de doublon.

Usage :
    python scripts/refresh_zones.py --pair EUR_USD
"""

import argparse
import asyncio
import sys

from domain.clock import utc_now
from domain.enums import Timeframe
from domain.models import Pair
from engines.zones import ZoneEngineConfig, build_zone_map
from infrastructure.config import get_settings
from infrastructure.db import create_engine, create_session_factory
from infrastructure.market_data import PostgresCandleRepository
from infrastructure.zones import PostgresZoneRepository


async def run(pair: Pair) -> int:
    settings = get_settings()
    config = ZoneEngineConfig()
    engine = create_engine(settings)
    factory = create_session_factory(engine)
    as_of = utc_now()

    try:
        async with factory() as session:
            candles = PostgresCandleRepository(session)
            series: dict[Timeframe, list[object]] = {}
            for timeframe in config.zone_timeframes:
                series[timeframe] = await candles.fetch_latest(  # type: ignore[assignment]
                    pair, timeframe, as_of=as_of, limit=config.candle_count
                )
            if all(not values for values in series.values()):
                print(f"Aucune bougie pour {pair} : lancer d'abord scripts/ingest_market_data.py")
                return 1

            zone_map = build_zone_map(pair, as_of, series, config=config)  # type: ignore[arg-type]
            written = await PostgresZoneRepository(session).save_map(zone_map)
    except Exception as exc:  # noqa: BLE001 - CLI : message clair puis code 1
        print(f"ECHEC ({type(exc).__name__}) : base accessible ?")
        print("Verifier HERMES_DATABASE_URL et `make migrate` (ou `make up`).")
        return 1
    finally:
        await engine.dispose()

    print(f"{written} zones ecrites pour {pair} (as_of {as_of.isoformat()})")
    for timeframe, view in zone_map.timeframes.items():
        statuses = ", ".join(f"{zone.status.value}:{zone.score.total}" for zone in view.zones[:4])
        print(f"  {timeframe.value:>3} : {len(view.zones)} zones  {statuses}")
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--pair", default="EUR_USD")
    args = parser.parse_args()
    return asyncio.run(run(Pair(args.pair)))


if __name__ == "__main__":
    sys.exit(main())
