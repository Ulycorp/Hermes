"""Ingestion de bougies simulees dans PostgreSQL (pipeline PLAN section 23).

Alimente `market_candles` avec le MockMarketDataProvider pour developper et
tester le service technical-engine avec une vraie base. Rejouable sans
doublon (idempotence portee par la contrainte d'unicite).

Usage :
    python scripts/ingest_market_data.py --pair EUR_USD --timeframe H1 --days 90
"""

import argparse
import asyncio
import sys
from datetime import timedelta

from domain.clock import utc_now
from domain.enums import Timeframe
from domain.models import Pair
from infrastructure.config import get_settings
from infrastructure.db import create_engine, create_session_factory
from infrastructure.market_data import (
    CandleIngestionService,
    MockMarketDataProvider,
    PostgresCandleRepository,
)


async def run(pair: Pair, timeframe: Timeframe, days: int, seed: int) -> int:
    settings = get_settings()
    engine = create_engine(settings)
    factory = create_session_factory(engine)
    end = utc_now()
    start = end - timedelta(days=days)
    try:
        async with factory() as session:
            service = CandleIngestionService(
                MockMarketDataProvider(seed=seed),
                PostgresCandleRepository(session),
            )
            report = await service.ingest(pair, timeframe, start=start, end=end)
    except Exception as exc:  # noqa: BLE001 - CLI : message clair puis code 1
        print(f"ECHEC d'ingestion ({type(exc).__name__}) : base accessible ?")
        print("Verifier HERMES_DATABASE_URL et `make migrate` (ou `make up`).")
        return 1
    finally:
        await engine.dispose()

    print(report.model_dump_json(indent=2))
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--pair", default="EUR_USD")
    parser.add_argument("--timeframe", default="H1", choices=[tf.value for tf in Timeframe])
    parser.add_argument("--days", type=int, default=90)
    parser.add_argument("--seed", type=int, default=42)
    args = parser.parse_args()
    return asyncio.run(run(Pair(args.pair), Timeframe(args.timeframe), args.days, args.seed))


if __name__ == "__main__":
    sys.exit(main())
