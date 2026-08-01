"""VWAP de session (plan section 9.6).

    Somme(prix typique x volume) / Somme(volume),
    prix typique = (high + low + close) / 3

Le point dur n'est pas la formule, c'est la donnee. Le spot Forex n'a pas de
volume centralise : `Candle.volume` porte un volume broker (tick volume) qui
peut etre absent, nul, ou rigoureusement constant selon la source. Diviser
par un volume constant rend une moyenne arithmetique deguisee en VWAP — un
niveau que personne d'autre ne regarde, donc un faux point d'appui.

Ce module refuse donc de rendre une valeur des que la mesure n'est pas
credible : le statut passe a `MISSING` et la valeur reste `None`. C'est le
`VWAP_UNAVAILABLE` du document, rendu non contournable par le modele.

Rappel du document : « VWAP ne declenche jamais seul. » Ce module ne produit
aucun signal ; il produit un niveau, ou l'absence d'un niveau.
"""

from collections.abc import Sequence
from datetime import date, datetime
from decimal import Decimal

from domain.enums import DataQualityStatus
from domain.models import Candle, Pair, Price
from domain.models.intraday import SessionVwap
from engines.calendar import TradingCalendarService
from engines.intraday.config import IntradayEngineConfig
from engines.intraday.series import prepared, session_bounds, slice_between

#: Code remonte dans les avertissements de la carte quand le VWAP n'a pas pu
#: etre calcule. Repris litteralement du document (section 9.6).
VWAP_UNAVAILABLE = "VWAP_UNAVAILABLE"

_THREE = Decimal(3)


def typical_price(candle: Candle) -> Decimal:
    """(high + low + close) / 3, en Decimal exact."""
    return (candle.high.value + candle.low.value + candle.close.value) / _THREE


def session_vwap(
    candles: Sequence[Candle],
    *,
    pair: Pair,
    trading_date: date,
    calendar: TradingCalendarService,
    config: IntradayEngineConfig,
    at: datetime,
) -> SessionVwap:
    """VWAP de la session en cours a `at`, ou son indisponibilite motivee.

    La fenetre va du debut de la session contenant `at` jusqu'a `at` : le
    VWAP est une moyenne courante, il n'attend pas la fin de session.

    Quatre motifs d'indisponibilite, tous explicites :
    volume absent sur une partie des bougies, somme de volumes nulle, volume
    constant (source synthetique), echantillon trop court.
    """
    start, _ = session_bounds(at, calendar=calendar)
    series = slice_between(prepared(candles, pair=pair, as_of=at), start=start, end=at)

    def unavailable(reason: str, samples: int) -> SessionVwap:
        return SessionVwap(
            pair=pair,
            trading_date=trading_date,
            value=None,
            status=DataQualityStatus.MISSING,
            samples=samples,
            computed_at=at,
            reason=reason,
        )

    if not series:
        return unavailable("aucune bougie cloturee dans la session", 0)

    weighted = [candle for candle in series if candle.volume is not None]
    if len(weighted) < len(series):
        # Ponderer les bougies restantes reviendrait a traiter un volume
        # manquant comme un volume nul, donc a supprimer une partie du prix.
        return unavailable(
            f"volume absent sur {len(series) - len(weighted)} bougie(s) de la session",
            len(weighted),
        )
    if len(weighted) < config.vwap_min_samples:
        return unavailable(
            f"echantillon insuffisant : {len(weighted)} < {config.vwap_min_samples}",
            len(weighted),
        )

    volumes = [candle.volume for candle in weighted if candle.volume is not None]
    total_volume = sum(volumes, Decimal(0))
    if total_volume <= 0:
        return unavailable("volume total nul : ponderation impossible", len(weighted))
    if len(set(volumes)) < config.vwap_min_distinct_volumes:
        return unavailable(
            "volume constant : source synthetique, ponderation sans signification",
            len(weighted),
        )

    numerator = sum(
        (typical_price(candle) * volume for candle, volume in zip(weighted, volumes, strict=True)),
        Decimal(0),
    )
    return SessionVwap(
        pair=pair,
        trading_date=trading_date,
        value=Price(numerator / total_volume),
        status=DataQualityStatus.FRESH,
        samples=len(weighted),
        computed_at=at,
    )


__all__ = [
    "VWAP_UNAVAILABLE",
    "session_vwap",
    "typical_price",
]
