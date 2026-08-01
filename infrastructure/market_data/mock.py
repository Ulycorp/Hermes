"""Fournisseur de donnees simule et deterministe (PLAN section 23).

Chaque bougie est une fonction pure de `(seed, pair, timeframe, index)` sur
une grille temporelle absolue : deux appels — quels que soient le processus,
la machine ou la fenetre demandee — produisent exactement les memes bougies.
Le prix suit un cycle en zigzag (pour produire de vrais swings) plus un bruit
pseudo-aleatoire seede par bougie, avec continuite open = close precedent.

Usage : developpement, tests, demonstration. Jamais une source de verite.
"""

import random
from datetime import UTC, datetime
from decimal import Decimal

from domain.enums import Timeframe
from domain.models import Candle, Pair, Price

#: Origine de la grille (un lundi, pour un decoupage W1 naturel).
GENESIS = datetime(2020, 1, 6, tzinfo=UTC)

#: Cycle de fond en unites d'amplitude, concu pour creer des vagues et des
#: retournements exploitables par la detection de swings.
_WAVE: tuple[int, ...] = (
    0,
    5,
    9,
    12,
    14,
    15,
    14,
    12,
    9,
    5,
    0,
    -5,
    -9,
    -12,
    -14,
    -15,
    -14,
    -12,
    -9,
    -5,
)

_BASE_PRICES: dict[str, Decimal] = {
    "EUR_USD": Decimal("1.1000"),
    "GBP_USD": Decimal("1.2700"),
    "AUD_USD": Decimal("0.6600"),
    "USD_CHF": Decimal("0.8800"),
    "USD_JPY": Decimal("150.00"),
    "EUR_JPY": Decimal("162.00"),
}


def _pip(pair: Pair) -> Decimal:
    return Decimal("0.01") if pair.quote == "JPY" else Decimal("0.0001")


def _base_price(pair: Pair) -> Decimal:
    default = Decimal("150.00") if pair.quote == "JPY" else Decimal("1.1000")
    return _BASE_PRICES.get(str(pair), default)


class MockMarketDataProvider:
    """Bougies synthetiques reproductibles.

    Args:
        seed: graine globale ; la changer produit un autre marche.
        wave_amplitude_pips: amplitude du cycle de fond, en pips.
        trend_pips_per_candle: derive lineaire par bougie (0 = marche neutre).
        noise_pips: borne du bruit pseudo-aleatoire par bougie.
    """

    def __init__(
        self,
        *,
        seed: int = 42,
        wave_amplitude_pips: int = 40,
        trend_pips_per_candle: Decimal = Decimal(0),
        noise_pips: int = 4,
    ) -> None:
        self._seed = seed
        self._amplitude = wave_amplitude_pips
        self._trend = trend_pips_per_candle
        self._noise = noise_pips

    @property
    def name(self) -> str:
        return f"mock:{self._seed}"

    def _close_at(self, pair: Pair, timeframe: Timeframe, index: int) -> Decimal:
        pip = _pip(pair)
        wave = Decimal(_WAVE[index % len(_WAVE)] * self._amplitude) / len(_WAVE)
        noise = Decimal(0)
        if self._noise > 0:
            rng = random.Random(  # noqa: S311 - simulation, pas de cryptographie
                f"{self._seed}:{pair}:{timeframe.value}:{index}"
            )
            noise = Decimal(rng.randint(-self._noise, self._noise))
        drift = self._trend * index
        return _base_price(pair) + (wave + noise + drift) * pip

    def _candle_at(
        self, pair: Pair, timeframe: Timeframe, index: int, *, is_closed: bool
    ) -> Candle:
        pip = _pip(pair)
        rng = random.Random(  # noqa: S311 - simulation, pas de cryptographie
            f"{self._seed}:margins:{pair}:{timeframe.value}:{index}"
        )
        open_price = self._close_at(pair, timeframe, index - 1)
        close_price = self._close_at(pair, timeframe, index)
        high = max(open_price, close_price) + Decimal(rng.randint(1, 6)) * pip
        low = min(open_price, close_price) - Decimal(rng.randint(1, 6)) * pip
        open_time = GENESIS + timeframe.duration * index
        return Candle(
            pair=pair,
            timeframe=timeframe,
            open_time=open_time,
            close_time=open_time + timeframe.duration,
            open=Price(open_price),
            high=Price(high),
            low=Price(low),
            close=Price(close_price),
            volume=Decimal(rng.randint(100, 5000)),
            source=self.name,
            is_closed=is_closed,
        )

    async def fetch_candles(
        self,
        pair: Pair,
        timeframe: Timeframe,
        *,
        start: datetime,
        end: datetime,
        include_incomplete: bool = False,
    ) -> list[Candle]:
        if end <= start:
            return []
        duration = timeframe.duration
        # Premier index de grille dont l'open_time est >= start
        # (division entiere plafonnee : ceil(a/b) == -((-a)//b)).
        index = -((GENESIS - start) // duration)
        candles: list[Candle] = []
        while True:
            open_time = GENESIS + duration * index
            if open_time >= end:
                break
            close_time = open_time + duration
            if close_time <= end:
                candles.append(self._candle_at(pair, timeframe, index, is_closed=True))
            elif include_incomplete:
                candles.append(self._candle_at(pair, timeframe, index, is_closed=False))
            index += 1
        return candles
