"""Carte des niveaux intraday et filtres techniques (plan sections 9.1 a 9.6).

Le moteur intraday **decrit** : il dit ou sont les niveaux et ce que la nuit
leur a fait. Il ne rend aucun verdict. Ce fichier verifie donc surtout des
refus de conclure : un range encore en construction n'est pas un bord, une
meche n'est pas une cassure, un volume absent n'est pas un VWAP.

S'y ajoutent les trois filtres techniques de l'enrichissement qui alimentent
la meme carte : Quality Score decorrele (« ameliorations §8.9 »), hard gate de
regime de range (§8.6), filtre de distance au stop en ATR(H1) (§8.5) et son
test de plateau (§8.10).
"""

from collections.abc import Sequence
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from uuid import UUID, uuid4

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st

from domain.enums import (
    DataQualityStatus,
    DowRegime,
    IntradayLevelType,
    NoTradeReason,
    OvernightZoneStatus,
    Timeframe,
    ZoneStatus,
    ZoneType,
)
from domain.models import Candle, Pair, Price, Zone
from domain.models.intraday import IntradayMap, SessionVwap
from domain.models.technical import QualityScore
from domain.models.zones import ZoneScore
from engines.calendar import TradingCalendarService
from engines.intraday import (
    DEFAULT_INTRADAY_CONFIG,
    asia_range,
    asia_range_levels,
    build_intraday_map,
    overnight_zone_outcomes,
    previous_day_high_low,
    session_high_low,
    session_vwap,
)
from engines.technical import (
    QUALITY_COMPONENT_ITEMS,
    QualityConfig,
    QualityInputs,
    RangeRegimeConfig,
    StopDistanceConfig,
    assess_range_regime,
    band_width_percentile,
    bollinger_band_width,
    check_parameter_plateau,
    evaluate_stop_distance,
    score_quality,
)

D = Decimal
PAIR = Pair("EUR_USD")
CALENDAR = TradingCalendarService()
CONFIG = DEFAULT_INTRADAY_CONFIG

#: Lundi 3 aout 2026 : la journee ouvree precedente est le **vendredi** 31
#: juillet, samedi et dimanche sautes.
TRADING_DATE = date(2026, 8, 3)
TRADING_DAY_ID = UUID("11111111-2222-3333-4444-555555555555")

#: 12h00 Paris ce lundi-la : le range asiatique est clos depuis 08h00 et la
#: session de Londres est ouverte depuis 09h00.
NOW = datetime(2026, 8, 3, 10, 0, tzinfo=UTC)

ASIA_START, ASIA_END = CALENDAR.asia_range_bounds(TRADING_DATE)
FRIDAY_START, _ = CALENDAR.trading_day_bounds(CALENDAR.previous_trading_day(TRADING_DATE))


def bar(
    start: datetime,
    index: int,
    open_: str,
    high: str,
    low: str,
    close: str,
    *,
    timeframe: Timeframe = Timeframe.H1,
    volume: str | None = None,
) -> Candle:
    """Bougie entierement explicite, posee sur une grille reguliere."""
    open_time = start + timeframe.duration * index
    return Candle(
        pair=PAIR,
        timeframe=timeframe,
        open_time=open_time,
        close_time=open_time + timeframe.duration,
        open=Price(D(open_)),
        high=Price(D(high)),
        low=Price(D(low)),
        close=Price(D(close)),
        volume=None if volume is None else D(volume),
        source="fixture",
    )


def walk(
    start: datetime,
    closes: Sequence[str],
    *,
    timeframe: Timeframe = Timeframe.M15,
    margin: str = "0.0004",
    volumes: Sequence[str] | None = None,
) -> list[Candle]:
    """Serie continue : `open[i] = close[i-1]`, meches symetriques.

    Aucune detection de swing ne tourne ici — contrairement aux fixtures de
    zones, les marges n'ont donc pas besoin d'etre asymetriques.
    """
    edge = D(margin)
    candles: list[Candle] = []
    previous = D(closes[0])
    for index, raw in enumerate(closes):
        close = D(raw)
        open_time = start + timeframe.duration * index
        candles.append(
            Candle(
                pair=PAIR,
                timeframe=timeframe,
                open_time=open_time,
                close_time=open_time + timeframe.duration,
                open=Price(previous),
                high=Price(max(previous, close) + edge),
                low=Price(min(previous, close) - edge),
                close=Price(close),
                volume=None if volumes is None else D(volumes[index]),
                source="fixture",
            )
        )
        previous = close
    return candles


def h4_zone(lower: str, upper: str, *, kind: ZoneType = ZoneType.SUPPORT) -> Zone:
    """Zone H4 heritee de la veille, vivante a l'entree de la nuit."""
    return Zone(
        zone_id=uuid4(),
        pair=PAIR,
        timeframe=Timeframe.H4,
        type=kind,
        lower_bound=Price(D(lower)),
        upper_bound=Price(D(upper)),
        status=ZoneStatus.ACTIVE,
        score=ZoneScore(
            total=70,
            timeframe_weight=D("0.8"),
            touch_count=D("0.5"),
            reaction_amplitude=D("0.5"),
            recency=D("0.5"),
            confluence=D("0.5"),
            role_flip=D(0),
        ),
        touch_count=3,
        reaction_count=2,
        level_count=3,
        first_seen_at=NOW - timedelta(days=14),
        confirmed_at=NOW - timedelta(days=13),
        algorithm_version="1.0.0",
    )


#: Vendredi 31 juillet, journee logique [jeudi 23h00, vendredi 23h00[ Paris.
#: Le plus haut est forme en soiree americaine, le plus bas au petit matin.
FRIDAY = [
    bar(FRIDAY_START, 0, "1.0800", "1.0810", "1.0780", "1.0805"),
    bar(FRIDAY_START, 12, "1.0805", "1.0830", "1.0800", "1.0825"),
    bar(FRIDAY_START, 22, "1.0825", "1.0870", "1.0820", "1.0860"),
]

#: Samedi : le Forex ne cote pas, mais une source peut tout de meme livrer des
#: bougies. Elles ne doivent jamais devenir le PDH du lundi.
SATURDAY = [
    bar(datetime(2026, 8, 1, 6, 0, tzinfo=UTC), index, "1.2000", "1.2100", "1.1900", "1.2050")
    for index in range(3)
]

#: Nuit asiatique haussiere : plus bas 1.0800, plus haut 1.0830.
NIGHT = [
    bar(ASIA_START, 0, "1.0802", "1.0808", "1.0800", "1.0806"),
    bar(ASIA_START, 1, "1.0806", "1.0812", "1.0804", "1.0810"),
    bar(ASIA_START, 2, "1.0810", "1.0816", "1.0808", "1.0814"),
    bar(ASIA_START, 3, "1.0814", "1.0820", "1.0812", "1.0818"),
    bar(ASIA_START, 4, "1.0818", "1.0824", "1.0816", "1.0822"),
    bar(ASIA_START, 5, "1.0822", "1.0828", "1.0820", "1.0826"),
    bar(ASIA_START, 6, "1.0826", "1.0830", "1.0824", "1.0828"),
]

#: Matinee europeenne : poussee, repli, reprise.
MORNING = [
    bar(ASIA_END, 0, "1.0828", "1.0850", "1.0826", "1.0846"),
    bar(ASIA_END, 1, "1.0846", "1.0847", "1.0836", "1.0838"),
    bar(ASIA_END, 2, "1.0838", "1.0860", "1.0837", "1.0856"),
]

INTRADAY = [*NIGHT, *MORNING]

#: Serie M15 continue de 01h00 a midi : assez longue pour que le VWAP dispose
#: de ses dix bougies ponderees dans la session de Londres.
FULL_DAY = walk(
    ASIA_START,
    [str(D("1.0800") + D("0.0002") * (index % 7)) for index in range(44)],
    volumes=[str(100 + index) for index in range(44)],
)

#: Historique H1 du vendredi pour la meme carte : PDH 1.0814, PDL 1.0786.
FULL_HISTORY = walk(
    FRIDAY_START,
    [str(D("1.0790") + D("0.0005") * (index % 5)) for index in range(24)],
    timeframe=Timeframe.H1,
)


class TestPreviousDayLevels:
    """« Le PDH du lundi est celui du vendredi » (section 9.2).

    La frontiere est celle de la **journee logique** (23h00 -> 22h59:59
    Paris) et non celle de la date UTC : la seance americaine du vendredi
    soir, ou se forment la plupart des extremes de fin de semaine, appartient
    encore au vendredi.
    """

    def test_monday_levels_come_from_friday(self) -> None:
        levels = previous_day_high_low(
            FRIDAY, pair=PAIR, trading_date=TRADING_DATE, calendar=CALENDAR, at=NOW
        )

        assert levels is not None
        high, low = levels
        assert high.type is IntradayLevelType.PDH
        assert high.price.value == D("1.0870")
        assert low.type is IntradayLevelType.PDL
        assert low.price.value == D("1.0780")
        assert high.valid_for == TRADING_DATE

    def test_the_friday_american_evening_belongs_to_the_previous_day(self) -> None:
        """Sans la soiree US, le PDH tomberait a 1.0830 : 40 pips d'ecart."""
        levels = previous_day_high_low(
            FRIDAY, pair=PAIR, trading_date=TRADING_DATE, calendar=CALENDAR, at=NOW
        )
        before_the_evening = previous_day_high_low(
            FRIDAY,
            pair=PAIR,
            trading_date=TRADING_DATE,
            calendar=CALENDAR,
            at=datetime(2026, 7, 31, 18, 0, tzinfo=UTC),
        )

        assert levels is not None
        assert before_the_evening is not None
        assert levels[0].price.value == D("1.0870")
        assert before_the_evening[0].price.value == D("1.0830")

    def test_a_saturday_alone_produces_no_level(self) -> None:
        """Un PDH calcule sur une serie vide serait un niveau invente."""
        assert (
            previous_day_high_low(
                SATURDAY, pair=PAIR, trading_date=TRADING_DATE, calendar=CALENDAR, at=NOW
            )
            is None
        )

    def test_a_weekend_candle_never_becomes_the_previous_day_high(self) -> None:
        """Le samedi cote a 1.2050 dans cette serie : il doit rester invisible."""
        levels = previous_day_high_low(
            [*FRIDAY, *SATURDAY],
            pair=PAIR,
            trading_date=TRADING_DATE,
            calendar=CALENDAR,
            at=NOW,
        )

        assert levels is not None
        assert levels[0].price.value == D("1.0870")

    def test_the_level_records_the_timeframe_it_was_measured_on(self) -> None:
        levels = previous_day_high_low(
            FRIDAY, pair=PAIR, trading_date=TRADING_DATE, calendar=CALENDAR, at=NOW
        )

        assert levels is not None
        assert levels[0].source_timeframe is Timeframe.H1


class TestAsiaRange:
    """« Range asiatique 01h00-08h00 Paris » (section 9.3).

    Le point dur n'est pas le calcul mais la finalisation : « un bord qui
    bouge encore n'est pas un bord ».
    """

    def test_the_bounds_come_from_the_calendar(self) -> None:
        session = asia_range(
            NIGHT,
            pair=PAIR,
            trading_date=TRADING_DATE,
            trading_day_id=TRADING_DAY_ID,
            calendar=CALENDAR,
            at=NOW,
        )

        assert session is not None
        assert (session.starts_at, session.ends_at) == CALENDAR.asia_range_bounds(TRADING_DATE)
        # 01h00 et 08h00 Paris en ete valent 23:00 UTC la veille et 06:00 UTC.
        assert session.starts_at == datetime(2026, 8, 2, 23, 0, tzinfo=UTC)
        assert session.ends_at == datetime(2026, 8, 3, 6, 0, tzinfo=UTC)

    def test_a_range_still_building_is_never_finalized(self) -> None:
        """Un range en construction ne doit pas servir de base a un breakout."""
        session = asia_range(
            NIGHT,
            pair=PAIR,
            trading_date=TRADING_DATE,
            trading_day_id=TRADING_DAY_ID,
            calendar=CALENDAR,
            at=ASIA_END - timedelta(hours=3),
        )

        assert session is not None
        assert session.finalized_at is None
        assert session.is_final is False
        # Les bords eux-memes sont encore faux : il manque trois heures.
        assert session.high.value == D("1.0820")

    def test_the_range_is_finalized_once_eight_is_past(self) -> None:
        session = asia_range(
            NIGHT,
            pair=PAIR,
            trading_date=TRADING_DATE,
            trading_day_id=TRADING_DAY_ID,
            calendar=CALENDAR,
            at=ASIA_END,
        )

        assert session is not None
        assert session.finalized_at == ASIA_END
        assert session.is_final is True
        assert session.high.value == D("1.0830")
        assert session.low.value == D("1.0800")

    def test_the_size_is_the_distance_between_the_edges(self) -> None:
        session = asia_range(
            NIGHT,
            pair=PAIR,
            trading_date=TRADING_DATE,
            trading_day_id=TRADING_DAY_ID,
            calendar=CALENDAR,
            at=NOW,
            atr_value=D("0.0015"),
        )

        assert session is not None
        assert session.range_size == D("0.0030")
        assert session.range_size_atr == D(2)

    def test_without_an_atr_the_size_is_not_normalised(self) -> None:
        """Une normalisation inventee serait pire qu'une absence de mesure."""
        session = asia_range(
            NIGHT,
            pair=PAIR,
            trading_date=TRADING_DATE,
            trading_day_id=TRADING_DAY_ID,
            calendar=CALENDAR,
            at=NOW,
        )

        assert session is not None
        assert session.range_size_atr is None

    def test_a_night_without_candles_produces_no_range(self) -> None:
        assert (
            asia_range(
                MORNING,
                pair=PAIR,
                trading_date=TRADING_DATE,
                trading_day_id=TRADING_DAY_ID,
                calendar=CALENDAR,
                at=NOW,
            )
            is None
        )

    def test_the_edges_are_exposed_as_map_levels(self) -> None:
        session = asia_range(
            NIGHT,
            pair=PAIR,
            trading_date=TRADING_DATE,
            trading_day_id=TRADING_DAY_ID,
            calendar=CALENDAR,
            at=NOW,
        )
        assert session is not None

        high, low = asia_range_levels(session, at=NOW)

        assert high.type is IntradayLevelType.ASIA_HIGH
        assert high.price.value == D("1.0830")
        assert low.type is IntradayLevelType.ASIA_LOW
        assert low.price.value == D("1.0800")


class TestSessionExtremes:
    """« Extremes de la session en cours, mis a jour dynamiquement » (§9.4)."""

    def test_the_high_follows_the_price_while_the_session_lasts(self) -> None:
        early = session_high_low(
            INTRADAY, pair=PAIR, at=datetime(2026, 8, 3, 8, 0, tzinfo=UTC), calendar=CALENDAR
        )
        later = session_high_low(
            INTRADAY, pair=PAIR, at=datetime(2026, 8, 3, 9, 0, tzinfo=UTC), calendar=CALENDAR
        )

        assert early is not None
        assert later is not None
        assert early[0].price.value == D("1.0847")
        assert later[0].price.value == D("1.0860")
        # Le plus bas de la session, lui, n'a pas bouge.
        assert early[1].price.value == later[1].price.value == D("1.0836")

    def test_a_candle_not_yet_closed_stays_invisible(self) -> None:
        """Barriere anti look-ahead : a 08h59 la bougie de 08h-09h n'existe pas.

        Elle porte pourtant le plus haut de la journee. Sans cette barriere,
        la carte connaitrait un prix que le marche n'a pas encore imprime.
        """
        before_close = session_high_low(
            INTRADAY, pair=PAIR, at=datetime(2026, 8, 3, 8, 59, tzinfo=UTC), calendar=CALENDAR
        )
        after_close = session_high_low(
            INTRADAY, pair=PAIR, at=datetime(2026, 8, 3, 9, 0, tzinfo=UTC), calendar=CALENDAR
        )

        assert before_close is not None
        assert after_close is not None
        assert before_close[0].price.value == D("1.0847")
        assert after_close[0].price.value == D("1.0860")

    def test_a_session_without_a_candle_has_no_extreme(self) -> None:
        assert session_high_low(NIGHT, pair=PAIR, at=NOW, calendar=CALENDAR) is None


class TestOvernightZones:
    """« Une cassure se juge sur la CLOTURE » (section 9.5, TECH-011).

    C'est la regle la plus couteuse a se tromper : confondre une meche avec
    une cassure supprime de la carte une zone qui a en realite parfaitement
    tenu, et prive la journee de son meilleur point d'appui.
    """

    def test_a_wick_through_the_zone_is_a_rejection_not_a_break(self) -> None:
        """La meche descend a 1.0790 sous un support 1.0800-1.0820, la
        cloture revient a 1.0840 : le marche a reagi, il n'a rien casse."""
        zone = h4_zone("1.0800", "1.0820")
        candles = [
            bar(ASIA_START, 0, "1.0860", "1.0865", "1.0850", "1.0855"),
            bar(ASIA_START, 1, "1.0855", "1.0858", "1.0790", "1.0840"),
            bar(ASIA_START, 2, "1.0840", "1.0870", "1.0835", "1.0865"),
        ]

        outcomes = overnight_zone_outcomes(
            [zone], candles, pair=PAIR, from_utc=ASIA_START, to_utc=ASIA_END
        )

        assert len(outcomes) == 1
        assert outcomes[0].status is OvernightZoneStatus.REJECTED
        # La meche est passee sous le bord bas : un moteur qui jugerait sur
        # les extremes prononcerait BROKEN ici, et supprimerait de la carte
        # une zone qui a en realite parfaitement tenu.
        assert min(candle.low.value for candle in candles) < zone.lower_bound.value
        # Le prix retenu est la profondeur de la reaction, pas la cloture.
        assert outcomes[0].price == Price(D("1.0790"))

    def test_only_a_close_beyond_the_zone_breaks_it(self) -> None:
        zone = h4_zone("1.0800", "1.0820")
        candles = [
            bar(ASIA_START, 0, "1.0860", "1.0865", "1.0850", "1.0855"),
            bar(ASIA_START, 1, "1.0855", "1.0858", "1.0790", "1.0840"),
            bar(ASIA_START, 2, "1.0840", "1.0842", "1.0790", "1.0795"),
        ]

        outcomes = overnight_zone_outcomes(
            [zone], candles, pair=PAIR, from_utc=ASIA_START, to_utc=ASIA_END
        )

        assert outcomes[0].status is OvernightZoneStatus.BROKEN
        assert outcomes[0].price == Price(D("1.0795"))

    def test_the_same_wick_gives_two_verdicts_depending_on_the_close(self) -> None:
        """Meme plus bas a 1.0790 dans les deux series : seule la cloture
        finale differe, et elle suffit a renverser le verdict."""
        zone = h4_zone("1.0800", "1.0820")
        common = [
            bar(ASIA_START, 0, "1.0860", "1.0865", "1.0850", "1.0855"),
            bar(ASIA_START, 1, "1.0855", "1.0858", "1.0790", "1.0840"),
        ]
        held = [*common, bar(ASIA_START, 2, "1.0840", "1.0870", "1.0835", "1.0865")]
        lost = [*common, bar(ASIA_START, 2, "1.0840", "1.0842", "1.0790", "1.0795")]

        rejected = overnight_zone_outcomes(
            [zone], held, pair=PAIR, from_utc=ASIA_START, to_utc=ASIA_END
        )
        broken = overnight_zone_outcomes(
            [zone], lost, pair=PAIR, from_utc=ASIA_START, to_utc=ASIA_END
        )

        assert rejected[0].status is OvernightZoneStatus.REJECTED
        assert broken[0].status is OvernightZoneStatus.BROKEN
        assert rejected[0].touched_at == broken[0].touched_at

    def test_a_contact_without_a_verdict_is_only_touched(self) -> None:
        """Le prix est encore dans la zone a la fin de la nuit : rien n'est tranche."""
        zone = h4_zone("1.0800", "1.0820")
        candles = [
            bar(ASIA_START, 0, "1.0860", "1.0865", "1.0850", "1.0855"),
            bar(ASIA_START, 1, "1.0855", "1.0858", "1.0790", "1.0840"),
            bar(ASIA_START, 2, "1.0840", "1.0842", "1.0805", "1.0810"),
        ]

        outcomes = overnight_zone_outcomes(
            [zone], candles, pair=PAIR, from_utc=ASIA_START, to_utc=ASIA_END
        )

        assert outcomes[0].status is OvernightZoneStatus.TOUCHED

    def test_an_untouched_zone_stays_active(self) -> None:
        zone = h4_zone("1.0800", "1.0820")
        candles = [
            bar(ASIA_START, 0, "1.0860", "1.0865", "1.0850", "1.0855"),
            bar(ASIA_START, 1, "1.0855", "1.0870", "1.0852", "1.0866"),
            bar(ASIA_START, 2, "1.0866", "1.0880", "1.0860", "1.0875"),
        ]

        outcomes = overnight_zone_outcomes(
            [zone], candles, pair=PAIR, from_utc=ASIA_START, to_utc=ASIA_END
        )

        assert outcomes[0].status is OvernightZoneStatus.ACTIVE
        assert outcomes[0].touched_at is None

    def test_a_night_without_candles_yields_no_outcome_at_all(self) -> None:
        """L'absence d'observation n'est pas un ensemble de zones actives."""
        zone = h4_zone("1.0800", "1.0820")

        assert (
            overnight_zone_outcomes([zone], [], pair=PAIR, from_utc=ASIA_START, to_utc=ASIA_END)
            == ()
        )


class TestSessionVwap:
    """« VWAP ne declenche jamais seul » et surtout jamais sur rien (§9.6).

    Le spot Forex n'a pas de volume centralise : un VWAP calcule sur un
    volume absent, nul ou constant est un niveau que personne ne regarde.
    """

    def test_the_vwap_weights_each_candle_by_its_volume(self) -> None:
        start = datetime(2026, 8, 3, 7, 0, tzinfo=UTC)
        candles = [
            bar(
                start,
                index,
                "1.0830",
                "1.0840",
                "1.0820",
                "1.0835",
                timeframe=Timeframe.M15,
                volume=str(100 + index),
            )
            for index in range(12)
        ]

        vwap = session_vwap(
            candles,
            pair=PAIR,
            trading_date=TRADING_DATE,
            calendar=CALENDAR,
            config=CONFIG,
            at=NOW,
        )

        assert vwap.status is DataQualityStatus.FRESH
        assert vwap.samples == 12
        # Toutes les bougies portent le meme prix typique (h+l+c)/3.
        assert vwap.value == Price((D("1.0840") + D("1.0820") + D("1.0835")) / D(3))

    def test_a_missing_volume_leaves_the_vwap_missing(self) -> None:
        """Ponderer les bougies restantes reviendrait a supprimer du prix."""
        start = datetime(2026, 8, 3, 7, 0, tzinfo=UTC)
        candles = [
            bar(start, index, "1.0830", "1.0840", "1.0820", "1.0835", timeframe=Timeframe.M15)
            for index in range(12)
        ]

        vwap = session_vwap(
            candles,
            pair=PAIR,
            trading_date=TRADING_DATE,
            calendar=CALENDAR,
            config=CONFIG,
            at=NOW,
        )

        assert vwap.status is DataQualityStatus.MISSING
        assert vwap.value is None
        assert vwap.is_usable is False
        assert "volume absent" in (vwap.reason or "")

    def test_a_null_total_volume_leaves_the_vwap_missing(self) -> None:
        start = datetime(2026, 8, 3, 7, 0, tzinfo=UTC)
        candles = [
            bar(
                start,
                index,
                "1.0830",
                "1.0840",
                "1.0820",
                "1.0835",
                timeframe=Timeframe.M15,
                volume="0",
            )
            for index in range(12)
        ]

        vwap = session_vwap(
            candles,
            pair=PAIR,
            trading_date=TRADING_DATE,
            calendar=CALENDAR,
            config=CONFIG,
            at=NOW,
        )

        assert vwap.status is DataQualityStatus.MISSING
        assert vwap.value is None

    def test_a_constant_volume_is_treated_as_synthetic(self) -> None:
        """Un volume rigoureusement constant est un remplissage, pas une mesure."""
        start = datetime(2026, 8, 3, 7, 0, tzinfo=UTC)
        candles = [
            bar(
                start,
                index,
                "1.0830",
                "1.0840",
                "1.0820",
                "1.0835",
                timeframe=Timeframe.M15,
                volume="100",
            )
            for index in range(12)
        ]

        vwap = session_vwap(
            candles,
            pair=PAIR,
            trading_date=TRADING_DATE,
            calendar=CALENDAR,
            config=CONFIG,
            at=NOW,
        )

        assert vwap.status is DataQualityStatus.MISSING
        assert "constant" in (vwap.reason or "")

    def test_a_sample_too_short_leaves_the_vwap_missing(self) -> None:
        start = datetime(2026, 8, 3, 7, 0, tzinfo=UTC)
        candles = [
            bar(
                start,
                index,
                "1.0830",
                "1.0840",
                "1.0820",
                "1.0835",
                timeframe=Timeframe.M15,
                volume=str(100 + index),
            )
            for index in range(CONFIG.vwap_min_samples - 1)
        ]

        vwap = session_vwap(
            candles,
            pair=PAIR,
            trading_date=TRADING_DATE,
            calendar=CALENDAR,
            config=CONFIG,
            at=NOW,
        )

        assert vwap.status is DataQualityStatus.MISSING
        assert vwap.samples == CONFIG.vwap_min_samples - 1

    @settings(max_examples=50, deadline=None, derandomize=True)
    @given(closes=st.lists(st.integers(min_value=10500, max_value=11500), min_size=10, max_size=20))
    def test_the_vwap_always_sits_between_the_low_and_the_high(self, closes: list[int]) -> None:
        """Propriete d'une moyenne ponderee : elle ne sort jamais de la serie.

        Un VWAP hors des bornes signalerait une ponderation negative ou un
        prix typique faux — deux bugs qui produiraient un niveau plausible et
        pourtant faux, donc invisibles a l'oeil.
        """
        start = datetime(2026, 8, 3, 7, 0, tzinfo=UTC)
        candles = walk(
            start,
            [str(D(value) / D(10000)) for value in closes],
            volumes=[str(100 + index) for index in range(len(closes))],
        )

        vwap = session_vwap(
            candles,
            pair=PAIR,
            trading_date=TRADING_DATE,
            calendar=CALENDAR,
            config=CONFIG,
            at=datetime(2026, 8, 3, 12, 0, tzinfo=UTC),
        )

        assert vwap.status is DataQualityStatus.FRESH
        assert vwap.value is not None
        assert min(candle.low.value for candle in candles) <= vwap.value.value
        assert vwap.value.value <= max(candle.high.value for candle in candles)


class TestIntradayMap:
    """« Une carte incomplete doit se voir » (section 9.1).

    Chaque source indisponible produit un avertissement nomme ; aucune n'est
    remplacee par une valeur plausible.
    """

    def test_a_complete_map_carries_no_warning(self) -> None:
        carte = build_intraday_map(
            pair=PAIR,
            trading_date=TRADING_DATE,
            trading_day_id=TRADING_DAY_ID,
            at=NOW,
            calendar=CALENDAR,
            config=CONFIG,
            intraday_candles=FULL_DAY,
            history_candles=FULL_HISTORY,
            atr_value=D("0.0030"),
        )

        assert carte.warnings == ()
        assert carte.session_vwap is not None
        assert carte.session_vwap.status is DataQualityStatus.FRESH
        assert carte.config_fingerprint == CONFIG.fingerprint()
        assert {level.type for level in carte.levels} >= {
            IntradayLevelType.PDH,
            IntradayLevelType.PDL,
            IntradayLevelType.ASIA_HIGH,
            IntradayLevelType.ASIA_LOW,
            IntradayLevelType.SESSION_HIGH,
            IntradayLevelType.SESSION_LOW,
            IntradayLevelType.SESSION_VWAP,
        }

    def test_each_unavailable_source_names_itself(self) -> None:
        carte = build_intraday_map(
            pair=PAIR,
            trading_date=TRADING_DATE,
            trading_day_id=TRADING_DAY_ID,
            at=NOW,
            calendar=CALENDAR,
            config=CONFIG,
            intraday_candles=[],
            history_candles=[],
        )

        codes = {warning.split(" :")[0] for warning in carte.warnings}
        assert codes == {
            "PDH_PDL_UNAVAILABLE",
            "ASIA_RANGE_UNAVAILABLE",
            "SESSION_EXTREMES_UNAVAILABLE",
            "VWAP_UNAVAILABLE",
            "REFERENCE_PRICE_UNAVAILABLE",
        }
        assert carte.levels == ()
        assert carte.liquidity_pools == ()

    def test_a_range_still_building_is_flagged_as_unusable(self) -> None:
        carte = build_intraday_map(
            pair=PAIR,
            trading_date=TRADING_DATE,
            trading_day_id=TRADING_DAY_ID,
            at=ASIA_END - timedelta(hours=2),
            calendar=CALENDAR,
            config=CONFIG,
            intraday_candles=FULL_DAY,
            history_candles=FULL_HISTORY,
            atr_value=D("0.0030"),
        )

        assert any("ASIA_RANGE_IN_PROGRESS" in warning for warning in carte.warnings)
        assert carte.asia_range is not None
        assert carte.asia_range.is_final is False

    def test_an_unnormalised_range_says_so(self) -> None:
        carte = build_intraday_map(
            pair=PAIR,
            trading_date=TRADING_DATE,
            trading_day_id=TRADING_DAY_ID,
            at=NOW,
            calendar=CALENDAR,
            config=CONFIG,
            intraday_candles=FULL_DAY,
            history_candles=FULL_HISTORY,
        )

        assert any("ASIA_RANGE_ATR_UNAVAILABLE" in warning for warning in carte.warnings)

    def test_a_broken_overnight_zone_leaves_the_map(self) -> None:
        """Une zone cassee a change de camp : la garder serait trader un souvenir."""
        zone = h4_zone("1.0800", "1.0820")
        candles = [
            bar(ASIA_START, 0, "1.0860", "1.0865", "1.0850", "1.0855"),
            bar(ASIA_START, 1, "1.0855", "1.0858", "1.0790", "1.0840"),
            bar(ASIA_START, 2, "1.0840", "1.0842", "1.0790", "1.0795"),
        ]

        carte = build_intraday_map(
            pair=PAIR,
            trading_date=TRADING_DATE,
            trading_day_id=TRADING_DAY_ID,
            at=ASIA_END,
            calendar=CALENDAR,
            config=CONFIG,
            intraday_candles=candles,
            history_candles=FRIDAY,
            overnight_zones=[zone],
        )

        assert carte.overnight_outcomes[0].status is OvernightZoneStatus.BROKEN
        assert (
            carte.levels_of(
                IntradayLevelType.H4_OVERNIGHT_SUPPORT,
                IntradayLevelType.H4_OVERNIGHT_RESISTANCE,
            )
            == ()
        )

    def test_a_surviving_overnight_zone_becomes_a_map_level(self) -> None:
        zone = h4_zone("1.0800", "1.0820")
        candles = [
            bar(ASIA_START, 0, "1.0860", "1.0865", "1.0850", "1.0855"),
            bar(ASIA_START, 1, "1.0855", "1.0858", "1.0790", "1.0840"),
            bar(ASIA_START, 2, "1.0840", "1.0870", "1.0835", "1.0865"),
        ]

        carte = build_intraday_map(
            pair=PAIR,
            trading_date=TRADING_DATE,
            trading_day_id=TRADING_DAY_ID,
            at=ASIA_END,
            calendar=CALENDAR,
            config=CONFIG,
            intraday_candles=candles,
            history_candles=FRIDAY,
            overnight_zones=[zone],
        )

        levels = carte.levels_of(IntradayLevelType.H4_OVERNIGHT_SUPPORT)
        assert len(levels) == 1
        # Le bord retenu est celui que le prix rencontre en premier.
        assert levels[0].price.value == D("1.0820")
        assert levels[0].zone_id == zone.zone_id

    def test_liquidity_pools_know_which_side_of_the_price_they_sleep_on(self) -> None:
        carte = build_intraday_map(
            pair=PAIR,
            trading_date=TRADING_DATE,
            trading_day_id=TRADING_DAY_ID,
            at=NOW,
            calendar=CALENDAR,
            config=CONFIG,
            intraday_candles=FULL_DAY,
            history_candles=FULL_HISTORY,
            atr_value=D("0.0030"),
        )

        reference = FULL_DAY[-1].close.value
        assert carte.liquidity_pools != ()
        for pool in carte.liquidity_pools:
            expected = "ABOVE" if pool.price.value > reference else "BELOW"
            assert pool.side == expected
            assert pool.level_type in CONFIG.pool_level_types

    def test_the_map_is_reproducible_apart_from_its_persisted_identity(self) -> None:
        """Memes bougies + meme configuration = memes niveaux, meme ordre.

        Seul `asia_range`, entite persistee, porte un identifiant propre : la
        carte n'est donc pas comparable telle quelle, mais tout ce qui decrit
        le marche l'est.
        """
        arguments = {
            "pair": PAIR,
            "trading_date": TRADING_DATE,
            "trading_day_id": TRADING_DAY_ID,
            "at": NOW,
            "calendar": CALENDAR,
            "config": CONFIG,
            "intraday_candles": FULL_DAY,
            "history_candles": FULL_HISTORY,
            "atr_value": D("0.0030"),
        }

        first = build_intraday_map(**arguments)  # type: ignore[arg-type]
        second = build_intraday_map(**arguments)  # type: ignore[arg-type]

        assert first.levels == second.levels
        assert first.liquidity_pools == second.liquidity_pools
        assert first.config_fingerprint == second.config_fingerprint
        assert first.asia_range is not None
        assert second.asia_range is not None
        assert first.asia_range.high == second.asia_range.high
        assert first.asia_range.id != second.asia_range.id


class TestQualityScore:
    """« Tendance 25 / Localisation 25 / Timing 20 / Contexte 30 = 100 » (§8.9).

    « Un hard gate ne peut jamais etre compense par un score de qualite
    eleve » (TECH-042) : le score informe, il n'ouvre rien.
    """

    def test_the_four_components_sum_to_one_hundred(self) -> None:
        perfect = QualityInputs(
            **{item: D(1) for items in QUALITY_COMPONENT_ITEMS.values() for item in items}
        )

        score = score_quality(perfect, config=QualityConfig())

        assert score.total == 100
        assert score.trend.points == D(25)
        assert score.location.points == D(25)
        assert score.timing.points == D(20)
        assert score.context.points == D(30)

    def test_each_component_is_capped_at_its_own_weight(self) -> None:
        """Redistribuer les plafonds reviendrait a recorreler le score."""
        score = score_quality(
            QualityInputs(dow=D(1), h4_h1_structure=D(1), ema=D(1)), config=QualityConfig()
        )

        assert score.trend.points == score.trend.max_points == D(25)
        assert score.trend.ratio == D(1)
        assert score.total == 25

    def test_the_sub_scores_survive_for_the_audit(self) -> None:
        score = score_quality(QualityInputs(dow=D(1), zone=D("0.5")), config=QualityConfig())

        assert score.trend.items == {"dow": D(1), "h4_h1_structure": None, "ema": None}
        assert score.location.items["zone"] == D("0.5")
        assert score.trend.ratio == D(1) / D(3)

    def test_a_missing_information_is_named_never_zeroed(self) -> None:
        """Un score bas par manque de donnee doit rester distinguable."""
        score = score_quality(QualityInputs(dow=D(1)), config=QualityConfig())

        assert "h4_h1_structure" in score.missing_inputs
        assert score.trend.items["h4_h1_structure"] is None
        assert len(score.missing_inputs) == len(QualityInputs.model_fields) - 1

    def test_a_maximal_score_authorises_nothing_by_itself(self) -> None:
        """Le modele n'expose ni seuil, ni verdict, ni `is_tradable`."""
        perfect = QualityInputs(
            **{item: D(1) for items in QUALITY_COMPONENT_ITEMS.values() for item in items}
        )

        score = score_quality(perfect, config=QualityConfig())

        assert score.total == 100
        assert hasattr(score, "is_tradable") is False
        assert {"verdict", "allowed", "threshold"} & set(type(score).model_fields) == set()

    @settings(max_examples=50, deadline=None, derandomize=True)
    @given(
        values=st.lists(
            st.one_of(st.none(), st.integers(min_value=0, max_value=100)),
            min_size=18,
            max_size=18,
        )
    )
    def test_the_total_never_leaves_its_range(self, values: list[int | None]) -> None:
        """Fermeture de l'ensemble : quelles que soient les entrees, 0 <= total <= 100."""
        items = [item for group in QUALITY_COMPONENT_ITEMS.values() for item in group]
        inputs = QualityInputs(
            **{
                item: None if value is None else D(value) / D(100)
                for item, value in zip(items, values, strict=True)
            }
        )

        score = score_quality(inputs, config=QualityConfig())

        assert 0 <= score.total <= 100
        for component in (score.trend, score.location, score.timing, score.context):
            assert D(0) <= component.points <= component.max_points


class TestRangeRegime:
    """« Dow neutre + Bollinger Band Width faible -> NO_TRADE » (§8.6).

    Les deux conditions sont conjointes, et l'absence de mesure ne vaut pas
    absence de range.
    """

    def test_a_neutral_dow_with_narrow_bands_blocks_new_entries(self) -> None:
        assessment = assess_range_regime(
            dow_regime=DowRegime.RANGE,
            band_width_percentile=D("0.10"),
            config=RangeRegimeConfig(),
        )

        assert assessment.verdict == "RANGE_BLOCKED"
        assert assessment.allows_new_entries is False
        assert assessment.reasons == (NoTradeReason.RANGE_REGIME,)

    def test_a_directional_dow_is_not_blocked_by_narrow_bands(self) -> None:
        """Le document n'exige pas de mesurer la compression pour suivre une tendance."""
        assessment = assess_range_regime(
            dow_regime=DowRegime.BULLISH,
            band_width_percentile=D("0.05"),
            config=RangeRegimeConfig(),
        )

        assert assessment.verdict == "TRADABLE"
        assert assessment.allows_new_entries is True
        assert assessment.dow_is_neutral is False

    def test_an_unmeasurable_compression_is_unknown_never_an_absence_of_range(self) -> None:
        """TECH-045 : « donnees insuffisantes -> NO_TRADE, jamais une estimation »."""
        assessment = assess_range_regime(
            dow_regime=DowRegime.RANGE, band_width_percentile=None, config=RangeRegimeConfig()
        )

        assert assessment.verdict == "UNKNOWN"
        assert assessment.allows_new_entries is False
        assert assessment.warnings == ("BAND_WIDTH_PERCENTILE_UNAVAILABLE",)
        # Aucun code de refus fabrique : on n'affirme pas un range non mesure.
        assert assessment.reasons == ()

    def test_an_indeterminate_dow_counts_as_neutral(self) -> None:
        assessment = assess_range_regime(
            dow_regime=DowRegime.UNKNOWN,
            band_width_percentile=D("0.10"),
            config=RangeRegimeConfig(),
        )

        assert assessment.dow_is_neutral is True
        assert assessment.verdict == "RANGE_BLOCKED"

    def test_a_history_too_short_yields_no_percentile(self) -> None:
        widths = [D(index) / D(100) for index in range(1, 20)]

        assert band_width_percentile(widths, lookback=90) is None

    def test_the_band_width_is_relative_to_the_middle_band(self) -> None:
        widths = bollinger_band_width([D("1.10")], [D("1.00")], [D("0.90")])

        assert widths == [D("0.2")]

    def test_a_band_still_in_warmup_produces_no_width(self) -> None:
        widths = bollinger_band_width([None, D("1.10")], [None, D("1.00")], [None, D("0.90")])

        assert widths[0] is None


class TestStopDistanceFilter:
    """« Distance du stop > 2,5 a 3 ATR H1 -> WAIT » (section 8.5).

    WAIT et non NO_TRADE : la these peut rester bonne, c'est l'endroit qui
    est mauvais.
    """

    def test_a_stop_beyond_the_threshold_waits_instead_of_refusing(self) -> None:
        verdict = evaluate_stop_distance(
            entry=Price(D("1.0850")),
            stop=Price(D("1.0810")),
            atr_h1=D("0.0010"),
            config=StopDistanceConfig(),
        )

        assert verdict.verdict == "WAIT"
        assert verdict.atr_multiple == D(4)
        assert verdict.reasons == (NoTradeReason.STOP_TOO_LARGE,)

    def test_a_distance_exactly_on_the_threshold_is_accepted(self) -> None:
        """Le seuil est une borne d'acceptation, pas de rejet."""
        verdict = evaluate_stop_distance(
            entry=Price(D("1.0850")),
            stop=Price(D("1.0825")),
            atr_h1=D("0.0010"),
            config=StopDistanceConfig(),
        )

        assert verdict.verdict == "ACCEPTABLE"
        assert verdict.atr_multiple == verdict.threshold_atr

    def test_an_invalid_atr_is_refused_rather_than_divided_by(self) -> None:
        with pytest.raises(ValueError, match="ATR\\(H1\\) invalide"):
            evaluate_stop_distance(
                entry=Price(D("1.0850")),
                stop=Price(D("1.0825")),
                atr_h1=D(0),
                config=StopDistanceConfig(),
            )

    def test_the_threshold_stays_inside_the_documented_band(self) -> None:
        with pytest.raises(ValueError, match="less than or equal to 3"):
            StopDistanceConfig(max_stop_atr_h1=D(5))


class TestParameterPlateau:
    """« Si une performance s'effondre a une variation minime ->
    CURVE_FITTING_WARNING » (section 8.10).

    Le seuil de distance au stop est exactement le genre de parametre qui
    doit vivre sur un plateau, pas sur un pic.
    """

    def test_a_neighbour_collapsing_signals_curve_fitting(self) -> None:
        results = {24: D("0.4"), 25: D("2.0"), 26: D("1.9")}

        assert check_parameter_plateau(results, centre=25, tolerance=D("0.20")) == (
            "CURVE_FITTING_WARNING"
        )

    def test_neighbours_close_to_the_centre_are_stable(self) -> None:
        results = {24: D("1.9"), 25: D("2.0"), 26: D("1.85")}

        assert check_parameter_plateau(results, centre=25, tolerance=D("0.20")) == "STABLE"

    def test_a_better_neighbour_does_not_alarm(self) -> None:
        """Un voisin meilleur signale un centre mal choisi, pas un sur-ajustement."""
        results = {24: D("3.0"), 25: D("2.0"), 26: D("2.1")}

        assert check_parameter_plateau(results, centre=25, tolerance=D("0.20")) == "STABLE"

    def test_a_missing_neighbour_makes_the_test_impossible(self) -> None:
        """Un plateau ne se devine pas a partir d'un seul point."""
        with pytest.raises(ValueError, match="mesures manquantes"):
            check_parameter_plateau({25: D("2.0"), 26: D("1.9")}, centre=25, tolerance=D("0.20"))

    def test_a_null_performance_at_the_centre_is_refused(self) -> None:
        with pytest.raises(ValueError, match="performance nulle"):
            check_parameter_plateau({24: D(1), 25: D(0), 26: D(1)}, centre=25, tolerance=D("0.20"))


def test_the_engine_never_converts_to_paris_time_itself() -> None:
    """Critere de fin de la section 3.10, litteralement : « aucun autre
    service ne calcule ses propres horaires Paris »."""
    import inspect

    from engines.intraday import levels as module

    source = inspect.getsource(module)

    assert "ZoneInfo" not in source
    assert "astimezone" not in source
    assert "Europe/Paris" not in source


def test_neither_the_map_nor_the_quality_score_carries_a_verdict() -> None:
    """La carte est descriptive (section 9.1) et le score n'autorise rien."""
    forbidden = {"verdict", "decision", "action", "is_tradable", "threshold", "approval"}

    assert forbidden & set(IntradayMap.model_fields) == set()
    assert forbidden & set(QualityScore.model_fields) == set()


def test_a_vwap_can_never_carry_a_value_without_a_fresh_status() -> None:
    """Le refus est porte par le modele, donc incontournable (section 9.6)."""
    with pytest.raises(ValueError, match="VWAP incoherent"):
        SessionVwap(
            pair=PAIR,
            trading_date=TRADING_DATE,
            value=Price(D("1.0800")),
            status=DataQualityStatus.MISSING,
            computed_at=NOW,
        )
