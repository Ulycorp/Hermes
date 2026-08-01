"""Demonstration de bout en bout du Technical Engine, sans base de donnees.

Scenario (PLAN section 1 : chaque phase fournit un scenario de demonstration) :

1. genere des bougies synthetiques deterministes (MockMarketDataProvider) ;
2. construit le snapshot technique multi-timeframes ;
3. reconstruit le meme snapshot et verifie l'egalite **octet pour octet**
   (critere de sortie de la phase 2, PLAN section 34) ;
4. affiche un resume par timeframe (+ JSON complet avec --json).

Usage :
    python scripts/technical_demo.py [--pair EUR_USD] [--seed 42] [--json]
"""

import argparse
import asyncio
import sys
from datetime import UTC, datetime

from domain.enums import Timeframe
from domain.models import Candle, Pair
from engines.technical import TechnicalEngineConfig, build_snapshot
from infrastructure.market_data import GENESIS, MockMarketDataProvider

#: Borne temporelle fixe : la demonstration est reproductible d'un jour a
#: l'autre (aucune horloge murale).
AS_OF = datetime(2026, 6, 1, tzinfo=UTC)


async def _load_series(
    provider: MockMarketDataProvider, pair: Pair, config: TechnicalEngineConfig
) -> dict[Timeframe, list[Candle]]:
    series: dict[Timeframe, list[Candle]] = {}
    for timeframe in config.snapshot_timeframes:
        start = max(GENESIS, AS_OF - timeframe.duration * config.snapshot_candle_count)
        candles = await provider.fetch_candles(pair, timeframe, start=start, end=AS_OF)
        series[timeframe] = candles[-config.snapshot_candle_count :]
    return series


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--pair", default="EUR_USD")
    parser.add_argument("--seed", type=int, default=42)
    parser.add_argument("--json", action="store_true", help="affiche le JSON complet")
    args = parser.parse_args()

    pair = Pair(args.pair)
    config = TechnicalEngineConfig()
    provider = MockMarketDataProvider(seed=args.seed)

    series = asyncio.run(_load_series(provider, pair, config))

    first = build_snapshot(pair, AS_OF, series, config=config)
    second = build_snapshot(pair, AS_OF, series, config=config)
    if first.model_dump_json() != second.model_dump_json():
        print("ECHEC : deux calculs identiques ont produit des snapshots differents")
        return 1

    print(f"pair               : {first.pair}")
    print(f"as_of              : {first.as_of.isoformat()}")
    print(f"engine_version     : {first.engine_version}")
    print(f"config_fingerprint : {first.config_fingerprint[:16]}...")
    print("determinisme       : OK (deux calculs -> JSON identique octet pour octet)")
    print()
    for timeframe, view in first.timeframes.items():
        volatility = (
            view.volatility.state.value if view.volatility and view.volatility.state else "-"
        )
        alignment = view.ema.alignment.value if view.ema and view.ema.alignment else "-"
        dow = view.dow.regime.value if view.dow else "-"
        patterns = ", ".join(p.pattern.value for p in view.patterns) or "-"
        print(
            f"[{timeframe.value:>3}] candles={view.candle_count:<4} "
            f"close={view.last_close} dow={dow:<10} ema={alignment:<13} "
            f"vol={volatility:<7} swings={len(view.swings)} patterns={patterns}"
        )

    if args.json:
        print()
        print(first.model_dump_json(indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
