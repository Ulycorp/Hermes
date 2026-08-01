"""Validation visuelle des zones (PLAN section 43).

    « Creer script exportant candles + zones vers HTML/PNG pour inspection
      humaine pendant le developpement. Ce rendu sert au debug, pas a la
      logique runtime. »

Genere un fichier HTML autonome (SVG en ligne, aucune dependance externe) :
bougies + rectangles de zones colores par statut, avec leur score.

Usage :
    python scripts/zones_chart.py --pair EUR_USD --timeframe H4 --out zones.html
"""

import argparse
import asyncio
import html
import sys
from datetime import UTC, datetime
from decimal import Decimal
from pathlib import Path

from domain.enums import Timeframe, ZoneStatus
from domain.models import Candle, Pair, TimeframeZones
from engines.zones import ZoneEngineConfig, build_zone_map
from infrastructure.market_data import GENESIS, MockMarketDataProvider

#: Borne fixe : le rendu est reproductible d'un jour a l'autre.
AS_OF = datetime(2026, 6, 1, tzinfo=UTC)

WIDTH = 1400
HEIGHT = 700
MARGIN = 60

_STATUS_COLOURS = {
    ZoneStatus.ACTIVE: ("#2f6f4f", 0.28),
    ZoneStatus.FLIPPED: ("#7a5cad", 0.28),
    ZoneStatus.CANDIDATE: ("#8a8a3f", 0.18),
    ZoneStatus.BROKEN: ("#8a4a3f", 0.14),
    ZoneStatus.EXPIRED: ("#5a5a5a", 0.10),
}


async def _load(pair: Pair, timeframe: Timeframe, seed: int, count: int) -> list[Candle]:
    provider = MockMarketDataProvider(seed=seed)
    start = max(GENESIS, AS_OF - timeframe.duration * count)
    candles = await provider.fetch_candles(pair, timeframe, start=start, end=AS_OF)
    return candles[-count:]


def _render(candles: list[Candle], view: TimeframeZones, pair: Pair) -> str:
    highs = [candle.high.value for candle in candles]
    lows = [candle.low.value for candle in candles]
    zone_lows = [zone.lower_bound.value for zone in view.zones]
    zone_highs = [zone.upper_bound.value for zone in view.zones]
    top = max(highs + zone_highs)
    bottom = min(lows + zone_lows)
    span = top - bottom or Decimal(1)

    def y_of(price: Decimal) -> float:
        ratio = (top - price) / span
        return float(MARGIN + ratio * (HEIGHT - 2 * MARGIN))

    step = (WIDTH - 2 * MARGIN) / max(len(candles), 1)
    body_width = max(step * 0.6, 1.0)

    parts: list[str] = [
        f'<svg viewBox="0 0 {WIDTH} {HEIGHT}" width="100%" role="img" '
        f'aria-label="zones {html.escape(str(pair))}">',
        f'<rect width="{WIDTH}" height="{HEIGHT}" fill="#12161c"/>',
    ]

    for zone in reversed(view.zones):
        colour, opacity = _STATUS_COLOURS[zone.status]
        y_top = y_of(zone.upper_bound.value)
        y_bottom = y_of(zone.lower_bound.value)
        parts.append(
            f'<rect x="{MARGIN}" y="{y_top:.1f}" width="{WIDTH - 2 * MARGIN}" '
            f'height="{max(y_bottom - y_top, 1.0):.1f}" fill="{colour}" '
            f'fill-opacity="{opacity}" stroke="{colour}" stroke-opacity="0.7"/>'
        )
        label = f"{zone.timeframe.value} {zone.status.value} {zone.score.total}"
        parts.append(
            f'<text x="{MARGIN + 6}" y="{y_top + 14:.1f}" fill="#d8dee9" '
            f'font-size="11" font-family="monospace">{html.escape(label)}</text>'
        )

    for index, candle in enumerate(candles):
        x = MARGIN + index * step + step / 2
        colour = "#4caf7d" if candle.is_bullish else "#d1655c"
        parts.append(
            f'<line x1="{x:.1f}" y1="{y_of(candle.high.value):.1f}" x2="{x:.1f}" '
            f'y2="{y_of(candle.low.value):.1f}" stroke="{colour}" stroke-width="1"/>'
        )
        body_top = y_of(max(candle.open.value, candle.close.value))
        body_bottom = y_of(min(candle.open.value, candle.close.value))
        parts.append(
            f'<rect x="{x - body_width / 2:.1f}" y="{body_top:.1f}" '
            f'width="{body_width:.1f}" height="{max(body_bottom - body_top, 1.0):.1f}" '
            f'fill="{colour}"/>'
        )

    parts.append("</svg>")
    return "".join(parts)


def _document(pair: Pair, timeframe: Timeframe, view: TimeframeZones, chart: str) -> str:
    rows = "".join(
        "<tr>"
        f"<td>{zone.status.value}</td><td>{zone.type.value}</td>"
        f"<td>{zone.lower_bound}</td><td>{zone.upper_bound}</td>"
        f"<td>{zone.score.total}</td><td>{zone.touch_count}</td>"
        f"<td>{zone.reaction_count}</td><td>{len(zone.confluence)}</td>"
        f"<td>{', '.join(origin.value for origin in zone.origins)}</td>"
        "</tr>"
        for zone in view.zones
    )
    warnings = ", ".join(view.warnings) or "aucun"
    return f"""<!doctype html>
<html lang="fr"><head><meta charset="utf-8">
<title>Zones {html.escape(str(pair))} {timeframe.value}</title>
<style>
 body {{ background:#0d1117; color:#d8dee9; font-family:system-ui,sans-serif; margin:24px; }}
 table {{ border-collapse:collapse; margin-top:20px; font-size:13px; }}
 th,td {{ border:1px solid #30363d; padding:4px 10px; text-align:left; }}
 th {{ background:#161b22; }}
 .meta {{ color:#8b949e; font-size:13px; }}
</style></head>
<body>
<h1>Zones {html.escape(str(pair))} — {timeframe.value}</h1>
<p class="meta">as_of {AS_OF.isoformat()} · {view.candle_count} bougies ·
{view.level_count} niveaux · ATR {view.atr} · warnings : {html.escape(warnings)}</p>
<p class="meta">Rendu de debug (PLAN §43) — ne fait partie d'aucune logique runtime.</p>
{chart}
<table><thead><tr><th>Statut</th><th>Type</th><th>Bas</th><th>Haut</th><th>Score</th>
<th>Touches</th><th>Reactions</th><th>Confluences</th><th>Origines</th></tr></thead>
<tbody>{rows}</tbody></table>
</body></html>
"""


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--pair", default="EUR_USD")
    parser.add_argument("--timeframe", default="H4", choices=[tf.value for tf in Timeframe])
    parser.add_argument("--seed", type=int, default=42)
    parser.add_argument("--count", type=int, default=300)
    parser.add_argument("--out", default="zones.html")
    args = parser.parse_args()

    pair = Pair(args.pair)
    timeframe = Timeframe(args.timeframe)
    config = ZoneEngineConfig()

    candles = asyncio.run(_load(pair, timeframe, args.seed, args.count))
    if not candles:
        print("Aucune bougie generee : elargir --count.")
        return 1

    zone_map = build_zone_map(pair, AS_OF, {timeframe: candles}, config=config)
    view = zone_map.timeframes[timeframe]

    destination = Path(args.out)
    destination.write_text(
        _document(pair, timeframe, view, _render(candles, view, pair)), encoding="utf-8"
    )
    print(f"{len(view.zones)} zones ecrites dans {destination.resolve()}")
    for zone in view.zones[:5]:
        print(
            f"  {zone.status.value:<9} {zone.type.value:<10} "
            f"[{zone.lower_bound} .. {zone.upper_bound}] score={zone.score.total}"
        )
    return 0


if __name__ == "__main__":
    sys.exit(main())
