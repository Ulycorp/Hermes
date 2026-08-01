"""Calendrier de trading : journee logique, DST, phases, fenetres (plan section 19.2).

    « Aucun autre service ne calcule ses propres horaires Paris. »
    (critere de fin, section 3.10)

L'heure est le seul endroit du systeme ou une erreur ne se voit pas : une
journee decalee de soixante minutes produit des compteurs de risque justes sur
des bornes fausses, et personne ne s'en apercoit avant la statistique de fin de
mois. Les cas limites retenus ici sont donc ceux ou un offset UTC fixe se
tromperait — les deux bascules europeennes de 2026 et les semaines ou l'Europe
et les Etats-Unis ne changent pas d'heure le meme dimanche.

Aucun instant n'est lu sur l'horloge : tout est injecte par `at=` ou construit
depuis une heure locale explicite.
"""

import ast
from datetime import UTC, date, datetime, time, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st

from domain.enums import NoTradeReason, TradingPhase, TradingSession
from domain.models import Pair
from engines.calendar import (
    BUSINESS_TIMEZONE,
    ScheduledEvent,
    TradingCalendarConfig,
    TradingCalendarService,
)

CALENDAR = TradingCalendarService()

#: Lundi ordinaire d'ete : 23h00 Paris vaut 21:00 UTC.
SUMMER_MONDAY = date(2026, 8, 3)
SUMMER_TUESDAY = date(2026, 8, 4)
SUMMER_FRIDAY = date(2026, 8, 7)
SUMMER_SATURDAY = date(2026, 8, 8)
SUMMER_SUNDAY = date(2026, 8, 2)
#: Jeudi d'hiver : la meme borne locale vaut 22:00 UTC.
WINTER_THURSDAY = date(2026, 1, 15)
#: Dernier dimanche de mars 2026 : l'Europe avance ses horloges a 02h00.
SPRING_FORWARD = date(2026, 3, 29)
#: Dernier dimanche d'octobre 2026 : l'Europe les recule a 03h00.
FALL_BACK = date(2026, 10, 25)
#: Les Etats-Unis basculent le 8 mars et le 1er novembre : entre ces dates et
#: celles de l'Europe, l'ecart Paris/New York tombe a cinq heures.
DESYNC_MARCH = date(2026, 3, 10)
DESYNC_OCTOBER = date(2026, 10, 27)

YEAR_START = datetime(2026, 1, 1, tzinfo=UTC)
MINUTES_IN_A_YEAR = 365 * 24 * 60
NEW_YORK = ZoneInfo("America/New_York")

EUR_USD = Pair("EUR_USD")
USD_JPY = Pair("USD_JPY")
EUR_JPY = Pair("EUR_JPY")
AUD_NZD = Pair("AUD_NZD")
USD_CAD = Pair("USD_CAD")
GBP_USD = Pair("GBP_USD")
USD_MXN = Pair("USD_MXN")

REPOSITORY_ROOT = Path(__file__).resolve().parents[2]
CALENDAR_PACKAGE = REPOSITORY_ROOT / "engines" / "calendar"
PRODUCTION_PACKAGES = (
    "agents",
    "apps",
    "domain",
    "engines",
    "gateways",
    "infrastructure",
    "mcp",
)


def paris(day: date, hour: int, minute: int = 0) -> datetime:
    """Instant UTC d'une heure locale de Paris, par l'unique convertisseur autorise."""
    return CALENDAR.at_local(day, time(hour, minute))


def local(at: datetime) -> time:
    """Heure de Paris d'un instant UTC, pour des assertions lisibles."""
    return CALENDAR.business_datetime(at).time()


def new_york(day: date, hour: int, minute: int = 0) -> datetime:
    """Instant UTC d'une heure de New York : le calendrier americain vit sa vie."""
    return datetime(day.year, day.month, day.day, hour, minute, tzinfo=NEW_YORK).astimezone(UTC)


def macro_event(
    at: datetime,
    *,
    currency: str = "USD",
    category: str = "US_TIER_1",
    tier: str = "TIER_1",
) -> ScheduledEvent:
    """Publication datee telle que le calendrier macro la fournirait."""
    return ScheduledEvent(
        event_id=f"{category}-{at.isoformat()}",
        currency=currency,
        category=category,
        tier=tier,
        scheduled_at_utc=at,
    )


def local_windows(
    service: TradingCalendarService, pair: Pair, day: date
) -> list[tuple[time, time]]:
    """Fenetres d'entree d'une paire ramenees en heures de Paris."""
    return [
        (service.business_datetime(start).time(), service.business_datetime(end).time())
        for start, end in service.allowed_entry_windows(pair, day)
    ]


class TestTradingDayBoundary:
    """« La journee court de 23h00 Paris a 22h59:59 le lendemain » (ROUTINE-001).

    Seule classe du fichier a ecrire ses instants en UTC brut : elle juge la
    conversion elle-meme, et l'ancrer sur des valeurs posees a la main est ce
    qui rend credible tout le reste, construit par `at_local`.
    """

    def test_one_minute_before_eleven_pm_still_belongs_to_the_day(self) -> None:
        # 3 aout, heure d'ete : 22h59 Paris = 20:59 UTC.
        at = datetime(2026, 8, 3, 20, 59, tzinfo=UTC)

        assert CALENDAR.trading_day_id(at) == SUMMER_MONDAY

    def test_eleven_pm_sharp_opens_the_next_day(self) -> None:
        at = datetime(2026, 8, 3, 21, 0, tzinfo=UTC)

        assert CALENDAR.trading_day_id(at) == SUMMER_TUESDAY

    def test_five_past_eleven_is_already_tomorrow(self) -> None:
        """Exemple litteral du plan section 3.4 : « lundi 23h05 -> journee du mardi »."""
        at = datetime(2026, 8, 3, 21, 5, tzinfo=UTC)

        assert CALENDAR.trading_day_id(at) == SUMMER_TUESDAY

    def test_in_winter_the_same_local_boundary_falls_one_hour_later_in_utc(self) -> None:
        before = datetime(2026, 1, 15, 21, 59, tzinfo=UTC)
        after = datetime(2026, 1, 15, 22, 0, tzinfo=UTC)

        assert CALENDAR.trading_day_id(before) == WINTER_THURSDAY
        assert CALENDAR.trading_day_id(after) == date(2026, 1, 16)

    def test_the_same_utc_instant_lands_on_two_different_days_across_seasons(self) -> None:
        """21:30 UTC : deja demain en ete, encore aujourd'hui en hiver.

        C'est le test qui condamne l'offset fixe : quel que soit le decalage
        choisi, il se tromperait de journee, donc de compteur de risque, la
        moitie de l'annee.
        """
        summer = datetime(2026, 7, 15, 21, 30, tzinfo=UTC)
        winter = datetime(2026, 1, 15, 21, 30, tzinfo=UTC)

        assert CALENDAR.trading_day_id(summer) == date(2026, 7, 16)
        assert CALENDAR.trading_day_id(winter) == WINTER_THURSDAY

    def test_the_local_hour_of_the_boundary_never_moves(self) -> None:
        """Ce qui est fige est 23h00 Paris, jamais un instant UTC."""
        days = (SUMMER_MONDAY, WINTER_THURSDAY, SPRING_FORWARD, FALL_BACK)

        bounds = [CALENDAR.trading_day_bounds(day) for day in days]

        assert {local(start) for start, _ in bounds} == {time(23, 0)}
        assert {local(end) for _, end in bounds} == {time(23, 0)}

    def test_the_reset_hour_is_configurable_and_the_day_follows_it(self) -> None:
        """Le jalon est un reglage d'exploitation, pas un principe.

        La journee entiere est deplacee : les jalons de fin doivent rester
        ordonnes, un reset avance seul serait refuse a la construction.
        """
        config = TradingCalendarConfig(
            trading_day_reset=time(20, 0),
            global_entry_lock=time(17, 0),
            pre_flat_reconciliation=time(18, 30),
            mandatory_flat=time(19, 0),
            flat_verification=time(19, 5),
            journal_start=time(19, 0),
            friday_entry_lock=time(15, 0),
            friday_pre_flat_reconciliation=time(17, 30),
            friday_flat=time(18, 0),
        )
        service = TradingCalendarService(config)

        # 20h00 Paris en ete = 18:00 UTC.
        assert service.trading_day_id(datetime(2026, 8, 3, 17, 59, tzinfo=UTC)) == SUMMER_MONDAY
        assert service.trading_day_id(datetime(2026, 8, 3, 18, 0, tzinfo=UTC)) == SUMMER_TUESDAY


class TestTradingDayBounds:
    """« [debut, fin[ » : le meme instant ferme une journee et ouvre la suivante.

    Sans cette convention, un fait tombant pile a 23h00 appartiendrait a deux
    journees ou a aucune. L'invariant fondateur — les bornes de la journee
    d'un instant contiennent cet instant — est verifie par propriete, parce
    qu'un contre-exemple ne serait visible qu'un jour par an.
    """

    def test_the_opening_instant_belongs_to_the_day_it_opens(self) -> None:
        start, _ = CALENDAR.trading_day_bounds(SUMMER_MONDAY)

        assert CALENDAR.trading_day_id(start) == SUMMER_MONDAY

    def test_the_closing_instant_already_belongs_to_the_next_day(self) -> None:
        _, end = CALENDAR.trading_day_bounds(SUMMER_MONDAY)

        assert CALENDAR.trading_day_id(end) == SUMMER_TUESDAY

    def test_the_last_second_before_the_close_still_belongs_to_the_day(self) -> None:
        _, end = CALENDAR.trading_day_bounds(SUMMER_MONDAY)

        assert CALENDAR.trading_day_id(end - timedelta(seconds=1)) == SUMMER_MONDAY

    def test_two_consecutive_days_leave_neither_gap_nor_overlap(self) -> None:
        _, end = CALENDAR.trading_day_bounds(SUMMER_MONDAY)
        start, _ = CALENDAR.trading_day_bounds(SUMMER_TUESDAY)

        assert end == start

    def test_the_boundary_holds_across_the_spring_switch(self) -> None:
        """Le week-end de bascule est le pire cas : les deux bornes n'ont pas le meme offset."""
        _, end = CALENDAR.trading_day_bounds(date(2026, 3, 28))
        start, _ = CALENDAR.trading_day_bounds(SPRING_FORWARD)

        assert end == start == datetime(2026, 3, 28, 22, 0, tzinfo=UTC)

    def test_the_boundary_holds_across_the_autumn_switch(self) -> None:
        _, end = CALENDAR.trading_day_bounds(FALL_BACK)
        start, _ = CALENDAR.trading_day_bounds(date(2026, 10, 26))

        assert end == start == datetime(2026, 10, 25, 22, 0, tzinfo=UTC)

    @settings(max_examples=50, deadline=None, derandomize=True)
    @given(minutes=st.integers(min_value=0, max_value=MINUTES_IN_A_YEAR))
    def test_the_bounds_of_a_day_always_contain_the_instant_that_named_it(
        self, minutes: int
    ) -> None:
        """Invariant fondateur : `bounds(id(t))` contient `t`, pour tout `t` de l'annee.

        Tout le reste en depend — compteurs, journal, deduplication : si un
        instant pouvait tomber hors de sa propre journee, deux composants
        pourraient le compter dans deux journees differentes.
        """
        at = YEAR_START + timedelta(minutes=minutes)

        start, end = CALENDAR.trading_day_bounds(CALENDAR.trading_day_id(at))

        assert start <= at < end

    @settings(max_examples=50, deadline=None, derandomize=True)
    @given(offset=st.integers(min_value=0, max_value=364))
    def test_the_year_is_partitioned_without_gap_or_overlap(self, offset: int) -> None:
        day = date(2026, 1, 1) + timedelta(days=offset)

        _, end = CALENDAR.trading_day_bounds(day)
        start, _ = CALENDAR.trading_day_bounds(day + timedelta(days=1))

        assert end == start


class TestDaylightSaving:
    """Une journee dure 23 h au passage a l'heure d'ete et 25 h au retour.

    Ce n'est pas un defaut a corriger. La cloture de New York suit l'heure
    locale, pas un offset : forcer 24 h deplacerait le flat obligatoire d'une
    heure deux fois par an, silencieusement.
    """

    def test_the_spring_forward_day_lasts_twenty_three_hours(self) -> None:
        start, end = CALENDAR.trading_day_bounds(SPRING_FORWARD)

        assert end - start == timedelta(hours=23)

    def test_the_fall_back_day_lasts_twenty_five_hours(self) -> None:
        start, end = CALENDAR.trading_day_bounds(FALL_BACK)

        assert end - start == timedelta(hours=25)

    def test_the_neighbouring_days_keep_their_twenty_four_hours(self) -> None:
        """L'elasticite est locale : elle ne contamine pas la veille ni le lendemain."""
        neighbours = (date(2026, 3, 28), date(2026, 3, 30), date(2026, 10, 24), date(2026, 10, 26))

        lengths = {end - start for start, end in map(CALENDAR.trading_day_bounds, neighbours)}

        assert lengths == {timedelta(hours=24)}

    def test_an_hour_that_never_existed_resolves_to_a_real_instant(self) -> None:
        """Le 29 mars 2026, 02h30 Paris n'existe pas : l'horloge saute de 02h a 03h.

        Une soustraction d'offset rendrait un instant qui n'a jamais eu lieu ;
        l'aller-retour par UTC rend l'instant reel, relu 03h30 en local.
        """
        at = CALENDAR.at_local(SPRING_FORWARD, time(2, 30))

        assert at == datetime(2026, 3, 29, 1, 30, tzinfo=UTC)
        assert local(at) == time(3, 30)

    def test_an_ambiguous_hour_resolves_to_its_first_occurrence(self) -> None:
        """Le 25 octobre 2026, 02h30 Paris existe deux fois : `fold=0` tranche.

        Aucun jalon metier ne vit dans la plage de bascule, ce choix ne
        deplace donc rien — il evite seulement une exception.
        """
        at = CALENDAR.at_local(FALL_BACK, time(2, 30))

        assert at == datetime(2026, 10, 25, 0, 30, tzinfo=UTC)

    def test_the_asian_range_keeps_its_local_hours_across_both_switches(self) -> None:
        """ROUTINE-034 : le range se calcule de 01h00 a 08h00 Paris, pas en UTC."""
        days = (SUMMER_MONDAY, WINTER_THURSDAY, SPRING_FORWARD, FALL_BACK)

        bounds = [CALENDAR.asia_range_bounds(day) for day in days]

        assert {local(start) for start, _ in bounds} == {time(1, 0)}
        assert {local(end) for _, end in bounds} == {time(8, 0)}

    def test_the_end_of_day_milestones_keep_their_local_hours(self) -> None:
        """Le flat reste a 22h45 Paris des deux cotes de la bascule.

        Le jeudi et le lundi qui encadrent le week-end de bascule : deux jours
        ordinaires, donc un meme jalon local pour deux instants UTC differents.
        """
        before = CALENDAR.flat_deadline(date(2026, 3, 26))
        after = CALENDAR.flat_deadline(date(2026, 3, 30))

        assert local(before) == local(after) == time(22, 45)
        assert before.time() == time(21, 45)
        assert after.time() == time(20, 45)


class TestEuropeUsDesynchronisation:
    """Trois semaines par an, l'Europe et les Etats-Unis ne sont pas en phase.

    Les Etats-Unis basculent le 8 mars et le 1er novembre 2026, l'Europe le
    29 mars et le 25 octobre. Entre ces dates l'ecart Paris/New York tombe a
    cinq heures : un horaire de publication « typique » ecrit en heure de
    Paris devient faux, et c'est precisement ce que ROUTINE-017 interdit.
    """

    def test_the_march_desync_pushes_the_flat_one_hour_later_in_new_york(self) -> None:
        aligned = CALENDAR.flat_deadline(SUMMER_MONDAY)
        desynchronised = CALENDAR.flat_deadline(DESYNC_MARCH)

        assert aligned.astimezone(NEW_YORK).time() == time(16, 45)
        assert desynchronised.astimezone(NEW_YORK).time() == time(17, 45)

    def test_the_october_desync_shifts_new_york_the_same_way(self) -> None:
        aligned = CALENDAR.flat_deadline(date(2026, 11, 3))
        desynchronised = CALENDAR.flat_deadline(DESYNC_OCTOBER)

        assert aligned.astimezone(NEW_YORK).time() == time(16, 45)
        assert desynchronised.astimezone(NEW_YORK).time() == time(17, 45)

    def test_the_paris_hour_of_the_flat_never_moves_during_the_desync(self) -> None:
        """Le systeme suit Paris : c'est New York qui derive, pas la routine."""
        days = (SUMMER_MONDAY, DESYNC_MARCH, DESYNC_OCTOBER, date(2026, 11, 3))

        hours = {local(CALENDAR.flat_deadline(day)) for day in days}

        assert hours == {time(22, 45)}

    def test_the_american_switch_does_not_move_the_european_calendar(self) -> None:
        """Le 8 mars deplace New York ; l'entry lock reste a 21h30 Paris, donc 20:30 UTC."""
        before = CALENDAR.entry_lock(date(2026, 3, 5))
        after = CALENDAR.entry_lock(date(2026, 3, 12))

        assert before.time() == after.time() == time(20, 30)
        assert local(before) == local(after) == time(21, 30)

    def test_a_us_release_drifts_by_an_hour_in_paris_during_the_desync(self) -> None:
        """La meme publication de 08h30 New York tombe a 13h30 Paris, pas 14h30."""
        assert local(new_york(DESYNC_MARCH, 8, 30)) == time(13, 30)
        assert local(new_york(SUMMER_MONDAY, 8, 30)) == time(14, 30)

    def test_the_desynchronised_release_escapes_the_usual_news_phase(self) -> None:
        """Consequence directe : le creneau 14h00-15h15 ne couvre plus rien ce jour-la.

        Un blackout calque sur la phase, et non sur l'horaire reel, laisserait
        donc passer le spike exactement pendant la periode ou il derive.
        """
        assert CALENDAR.current_phase(new_york(DESYNC_MARCH, 8, 30)) is TradingPhase.MIDDAY
        assert (
            CALENDAR.current_phase(new_york(SUMMER_MONDAY, 8, 30)) is TradingPhase.US_NEWS_BLACKOUT
        )

    def test_the_blackout_follows_the_real_timestamp_not_the_usual_slot(self) -> None:
        """ROUTINE-017 : le silence suit l'evenement, meme decale d'une heure."""
        release = new_york(DESYNC_MARCH, 8, 30)

        windows = CALENDAR.blackouts_for(EUR_USD, release, [macro_event(release)])

        assert local(windows[0].starts_at) == time(13, 0)
        assert local(windows[0].ends_at) == time(14, 15)

    def test_the_desynchronised_days_still_last_twenty_four_hours(self) -> None:
        """La desynchronisation deplace New York, elle n'etire pas la journee."""
        days = (DESYNC_MARCH, date(2026, 3, 25), DESYNC_OCTOBER, date(2026, 10, 30))

        lengths = {end - start for start, end in map(CALENDAR.trading_day_bounds, days)}

        assert lengths == {timedelta(hours=24)}


class TestFridayRegime:
    """« Le vendredi, entry lock a 17h00 et flat a 21h00 » (ROUTINE-013).

    Le week-end Forex n'est pas un jour ferie ordinaire : ce qui reste ouvert
    le vendredi soir se rouvre le dimanche sur un gap. Les jalons avancent
    donc de plusieurs heures, et ils priment sur le calendrier general.
    """

    def test_the_entry_lock_moves_to_five_pm(self) -> None:
        lock = CALENDAR.entry_lock(SUMMER_FRIDAY)

        assert local(lock) == time(17, 0)

    def test_the_pre_flat_reconciliation_moves_to_eight_forty_five(self) -> None:
        pre_flat = CALENDAR.pre_flat(SUMMER_FRIDAY)

        assert local(pre_flat) == time(20, 45)

    def test_the_flat_moves_to_nine_pm(self) -> None:
        flat = CALENDAR.flat_deadline(SUMMER_FRIDAY)

        assert local(flat) == time(21, 0)

    def test_the_milestones_stay_ordered_on_friday(self) -> None:
        lock = CALENDAR.entry_lock(SUMMER_FRIDAY)
        pre_flat = CALENDAR.pre_flat(SUMMER_FRIDAY)
        flat = CALENDAR.flat_deadline(SUMMER_FRIDAY)

        assert lock < pre_flat < flat

    def test_an_ordinary_day_keeps_the_late_milestones(self) -> None:
        assert local(CALENDAR.entry_lock(SUMMER_MONDAY)) == time(21, 30)
        assert local(CALENDAR.pre_flat(SUMMER_MONDAY)) == time(22, 30)
        assert local(CALENDAR.flat_deadline(SUMMER_MONDAY)) == time(22, 45)

    def test_the_entry_lock_beats_the_new_york_afternoon_window(self) -> None:
        """A 18h00 la fenetre new-yorkaise est ouverte au calendrier general.

        Elle ne doit pas rouvrir ce que le vendredi a ferme : l'ordre de
        resolution place les jalons de fin de journee avant les fenetres.
        """
        at = paris(SUMMER_FRIDAY, 18, 0)

        assert CALENDAR.current_phase(at) is TradingPhase.ENTRY_CLOSED
        assert CALENDAR.current_phase(paris(SUMMER_MONDAY, 18, 0)) is TradingPhase.NY_AFTERNOON

    def test_the_evening_phase_is_the_weekly_review_and_not_the_journal(self) -> None:
        """ROUTINE-032 : la revue hebdomadaire remplace le journal du soir."""
        assert CALENDAR.current_phase(paris(SUMMER_FRIDAY, 21, 0)) is TradingPhase.WEEKLY_REVIEW
        assert CALENDAR.current_phase(paris(SUMMER_MONDAY, 22, 45)) is TradingPhase.JOURNAL

    def test_the_entry_windows_are_truncated_at_the_lock(self) -> None:
        assert local_windows(CALENDAR, EUR_USD, SUMMER_FRIDAY) == [(time(9, 0), time(17, 0))]
        assert local_windows(CALENDAR, USD_CAD, SUMMER_FRIDAY) == [(time(14, 0), time(17, 0))]

    def test_an_entry_is_refused_after_the_friday_lock(self) -> None:
        verdict = CALENDAR.evaluate_entry_time(EUR_USD, paris(SUMMER_FRIDAY, 18, 0))

        assert verdict.allowed is False
        assert NoTradeReason.WINDOW_CLOSED in verdict.reasons

    def test_the_friday_rule_stops_at_the_reset_not_at_midnight(self) -> None:
        """A 23h05 le vendredi, la journee logique est deja celle du samedi."""
        at = paris(SUMMER_FRIDAY, 23, 5)

        assert CALENDAR.trading_day_id(at) == SUMMER_SATURDAY
        assert CALENDAR.is_friday_rule_active(at) is False
        assert CALENDAR.is_friday_rule_active(paris(SUMMER_FRIDAY, 12, 0)) is True


class TestPhases:
    """Phase de la journee : une lecture de l'horloge, jamais un etat persiste.

    Ce qui se persiste est la machine de routine, qui peut diverger — et cette
    divergence est exactement l'anomalie que l'on veut voir.
    """

    @pytest.mark.parametrize(
        ("hour", "expected"),
        [
            (0, TradingPhase.RESET),
            (1, TradingPhase.ASIA_SENTINEL),
            (2, TradingPhase.ASIA_SENTINEL),
            (3, TradingPhase.ASIA_SENTINEL),
            (4, TradingPhase.ASIA_SENTINEL),
            (5, TradingPhase.ASIA_SENTINEL),
            (6, TradingPhase.ASIA_SENTINEL),
            (7, TradingPhase.MORNING_BRIEF),
            (8, TradingPhase.LONDON_PREOPEN),
            (9, TradingPhase.LONDON_PRIME),
            (10, TradingPhase.LONDON_PRIME),
            (11, TradingPhase.LONDON_PRIME),
            (12, TradingPhase.MIDDAY),
            (13, TradingPhase.MIDDAY),
            (14, TradingPhase.US_NEWS_BLACKOUT),
            (15, TradingPhase.US_NEWS_BLACKOUT),
            (16, TradingPhase.LONDON_NY_OVERLAP),
            (17, TradingPhase.LONDON_NY_OVERLAP),
            (18, TradingPhase.NY_AFTERNOON),
            (19, TradingPhase.NY_AFTERNOON),
            (20, TradingPhase.FOMC_OBSERVATION),
            (21, TradingPhase.FOMC_OBSERVATION),
            (22, TradingPhase.ENTRY_CLOSED),
            (23, TradingPhase.RESET),
        ],
    )
    def test_each_hour_of_an_ordinary_day_has_its_phase(
        self, hour: int, expected: TradingPhase
    ) -> None:
        assert CALENDAR.current_phase(paris(SUMMER_MONDAY, hour)) is expected

    @pytest.mark.parametrize(
        ("hour", "minute", "expected"),
        [
            (8, 59, TradingPhase.LONDON_PREOPEN),
            (9, 0, TradingPhase.LONDON_PRIME),
            (11, 29, TradingPhase.LONDON_PRIME),
            (11, 30, TradingPhase.MIDDAY),
            (15, 14, TradingPhase.US_NEWS_BLACKOUT),
            (15, 15, TradingPhase.LONDON_NY_OVERLAP),
            (19, 59, TradingPhase.NY_AFTERNOON),
            (20, 0, TradingPhase.FOMC_OBSERVATION),
            (21, 29, TradingPhase.FOMC_OBSERVATION),
            (21, 30, TradingPhase.ENTRY_CLOSED),
            (22, 44, TradingPhase.PRE_FLAT),
            (22, 45, TradingPhase.JOURNAL),
        ],
    )
    def test_a_phase_boundary_is_start_inclusive_and_end_exclusive(
        self, hour: int, minute: int, expected: TradingPhase
    ) -> None:
        """Sans cette convention, deux phases se chevaucheraient d'une minute."""
        assert CALENDAR.current_phase(paris(SUMMER_MONDAY, hour, minute)) is expected

    def test_the_pre_open_forbids_any_entry(self) -> None:
        """ROUTINE-008 : « le premier mouvement de 08h est souvent un piege »."""
        assert TradingPhase.LONDON_PREOPEN.allows_new_entries is False

    def test_the_us_news_phase_forbids_any_entry(self) -> None:
        """14h00-15h15 : hard gate horaire, meme hors publication connue."""
        verdict = CALENDAR.evaluate_entry_time(EUR_USD, paris(SUMMER_MONDAY, 14, 30))

        assert TradingPhase.US_NEWS_BLACKOUT.allows_new_entries is False
        assert verdict.allowed is False
        assert NoTradeReason.WINDOW_CLOSED in verdict.reasons

    def test_a_saturday_is_closed(self) -> None:
        at = paris(SUMMER_SATURDAY, 12, 0)

        assert CALENDAR.is_trading_day(SUMMER_SATURDAY) is False
        assert CALENDAR.current_phase(at) is TradingPhase.CLOSED

    def test_a_sunday_is_closed_until_the_reset_opens_monday(self) -> None:
        """Le dimanche 23h05 appartient deja au lundi : la journee est ouverte."""
        assert CALENDAR.current_phase(paris(SUMMER_SUNDAY, 10, 0)) is TradingPhase.CLOSED
        assert CALENDAR.trading_day_id(paris(SUMMER_SUNDAY, 23, 5)) == SUMMER_MONDAY
        assert CALENDAR.current_phase(paris(SUMMER_SUNDAY, 23, 5)) is TradingPhase.RESET

    def test_a_configured_holiday_is_closed(self) -> None:
        """Le calendrier de feries est vide par defaut : un ferie invente serait pire."""
        config = TradingCalendarConfig(holidays=(SUMMER_MONDAY.isoformat(),))
        service = TradingCalendarService(config)

        assert service.is_trading_day(SUMMER_MONDAY) is False
        assert service.current_phase(service.at_local(SUMMER_MONDAY, time(12, 0))) is (
            TradingPhase.CLOSED
        )

    def test_the_boundaries_of_a_day_are_chronological(self) -> None:
        boundaries = CALENDAR.phase_boundaries(SUMMER_MONDAY)

        moments = [moment for _, moment in boundaries]
        assert moments == sorted(moments)

    def test_the_day_opens_on_the_reset_of_the_previous_evening(self) -> None:
        boundaries = CALENDAR.phase_boundaries(SUMMER_MONDAY)

        first_phase, first_moment = boundaries[0]
        assert first_phase is TradingPhase.RESET
        assert first_moment == CALENDAR.trading_day_bounds(SUMMER_MONDAY)[0]

    def test_the_next_boundary_is_strictly_in_the_future(self) -> None:
        """Le Scheduler dort jusque-la : une borne au present le ferait tourner en boucle."""
        at = paris(SUMMER_MONDAY, 10, 0)

        boundary = CALENDAR.next_boundary(at)

        assert boundary is not None
        assert boundary[0] is TradingPhase.MIDDAY
        assert local(boundary[1]) == time(11, 30)

    def test_the_last_boundary_of_a_day_leads_into_the_next_one(self) -> None:
        at = paris(SUMMER_MONDAY, 22, 50)

        boundary = CALENDAR.next_boundary(at)

        assert boundary is not None
        assert boundary[0] is TradingPhase.RESET
        assert CALENDAR.trading_day_id(boundary[1]) == SUMMER_TUESDAY

    @settings(max_examples=50, deadline=None, derandomize=True)
    @given(minutes=st.integers(min_value=0, max_value=MINUTES_IN_A_YEAR))
    def test_every_instant_of_the_year_has_a_phase_and_a_session(self, minutes: int) -> None:
        """Fermeture de l'ensemble : aucun trou horaire, meme aux bascules."""
        at = YEAR_START + timedelta(minutes=minutes)

        phase = CALENDAR.current_phase(at)
        session = CALENDAR.current_session(at)

        assert phase in set(TradingPhase)
        assert session in set(TradingSession)


class TestSessions:
    """Session de marche, base des statistiques segmentees (section 17.4).

    Une session n'est pas une phase : l'overlap Londres/New York est isole
    parce que la liquidite y est maximale et que « l'edge n'est pas uniforme ».
    """

    @pytest.mark.parametrize(
        ("hour", "minute", "expected"),
        [
            (0, 30, TradingSession.ASIA),
            (8, 30, TradingSession.ASIA),
            (9, 0, TradingSession.LONDON),
            (14, 29, TradingSession.LONDON),
            (14, 30, TradingSession.OVERLAP),
            (17, 29, TradingSession.OVERLAP),
            (17, 30, TradingSession.NEW_YORK),
            (21, 29, TradingSession.NEW_YORK),
            (21, 30, TradingSession.OFF_SESSION),
        ],
    )
    def test_each_moment_belongs_to_one_session(
        self, hour: int, minute: int, expected: TradingSession
    ) -> None:
        assert CALENDAR.current_session(paris(SUMMER_MONDAY, hour, minute)) is expected

    def test_a_trade_opened_at_half_past_eight_belongs_to_asia(self) -> None:
        """La borne asiatique est l'ouverture de Londres, pas la fin de la sentinelle.

        Le classer hors session lui donnerait une fin de session fausse, donc
        un time stop faux.
        """
        at = paris(SUMMER_MONDAY, 8, 30)

        assert CALENDAR.current_session(at) is TradingSession.ASIA
        assert local(CALENDAR.session_end(at)) == time(9, 0)

    def test_the_overlap_wins_over_london_and_new_york(self) -> None:
        """Il recouvre volontairement les deux fenetres : c'est lui qui doit gagner."""
        at = paris(SUMMER_MONDAY, 15, 0)

        assert CALENDAR.current_session(at) is TradingSession.OVERLAP
        assert local(CALENDAR.session_end(at)) == time(17, 30)

    def test_outside_any_session_the_end_falls_back_on_the_flat(self) -> None:
        at = paris(SUMMER_MONDAY, 22, 0)

        assert CALENDAR.current_session(at) is TradingSession.OFF_SESSION
        assert CALENDAR.session_end(at) == CALENDAR.flat_deadline(SUMMER_MONDAY)


class TestEntryWindows:
    """Fenetres d'entree par paire (ROUTINE-009), hard gate horaire.

    Le document attribue une fenetre a chaque devise, pas a chaque paire :
    l'union est retenue parce que l'intersection interdirait la rupture du
    range asiatique a l'open de Londres sur `EUR/USD`, qui est le setup phare.
    """

    @pytest.mark.parametrize(
        ("pair", "expected"),
        [
            (EUR_USD, [(time(9, 0), time(21, 30))]),
            (GBP_USD, [(time(9, 0), time(21, 30))]),
            (USD_JPY, [(time(1, 0), time(21, 30))]),
            (EUR_JPY, [(time(1, 0), time(17, 30))]),
            (AUD_NZD, [(time(1, 0), time(17, 30))]),
            (USD_CAD, [(time(14, 0), time(21, 30))]),
        ],
    )
    def test_the_union_mode_opens_the_windows_of_both_currencies(
        self, pair: Pair, expected: list[tuple[time, time]]
    ) -> None:
        assert local_windows(CALENDAR, pair, SUMMER_MONDAY) == expected

    def test_an_exotic_pair_has_no_window_at_all(self) -> None:
        """Une devise sans groupe n'est jamais tradable : double protection du tier 3."""
        assert local_windows(CALENDAR, USD_MXN, SUMMER_MONDAY) == []

    def test_an_exotic_pair_is_refused_at_every_hour(self) -> None:
        verdict = CALENDAR.evaluate_entry_time(USD_MXN, paris(SUMMER_MONDAY, 15, 0))

        assert verdict.allowed is False
        assert verdict.reasons == (NoTradeReason.WINDOW_CLOSED,)

    def test_the_liquidity_overlap_is_open_to_every_group(self) -> None:
        """Le document le declare ouvert a tous : il est ajoute dans les deux modes."""
        strict = TradingCalendarService(TradingCalendarConfig(pair_window_mode="INTERSECTION"))

        for service in (CALENDAR, strict):
            windows = local_windows(service, EUR_USD, SUMMER_MONDAY)
            assert any(start <= time(15, 0) < end for start, end in windows)

    @pytest.mark.parametrize(
        ("pair", "expected"),
        [
            (EUR_USD, [(time(14, 0), time(17, 30))]),
            (GBP_USD, [(time(14, 0), time(17, 30))]),
            (USD_JPY, [(time(14, 0), time(17, 30))]),
            (EUR_JPY, [(time(9, 0), time(17, 30))]),
            (AUD_NZD, [(time(1, 0), time(17, 30))]),
            (USD_CAD, [(time(14, 0), time(21, 30))]),
        ],
    )
    def test_the_intersection_mode_keeps_only_the_common_hours(
        self, pair: Pair, expected: list[tuple[time, time]]
    ) -> None:
        """Mode configurable : le document ne tranche pas, seule la mesure le fera."""
        strict = TradingCalendarService(TradingCalendarConfig(pair_window_mode="INTERSECTION"))

        assert local_windows(strict, pair, SUMMER_MONDAY) == expected

    def test_the_intersection_closes_the_london_open_on_the_major_pair(self) -> None:
        """C'est le cout du mode strict, et la raison pour laquelle il n'est pas le defaut."""
        strict = TradingCalendarService(TradingCalendarConfig(pair_window_mode="INTERSECTION"))
        at = strict.at_local(SUMMER_MONDAY, time(10, 0))

        assert strict.evaluate_entry_time(EUR_USD, at).allowed is False
        assert CALENDAR.evaluate_entry_time(EUR_USD, at).allowed is True

    def test_an_entry_inside_the_window_is_allowed(self) -> None:
        verdict = CALENDAR.evaluate_entry_time(EUR_USD, paris(SUMMER_MONDAY, 10, 0))

        assert verdict.allowed is True
        assert verdict.reasons == ()
        assert verdict.phase is TradingPhase.LONDON_PRIME

    def test_after_the_friday_lock_the_next_window_is_monday(self) -> None:
        """Le champ sert au Watcher : proposer un samedi le reveille sur un marche ferme."""
        verdict = CALENDAR.evaluate_entry_time(EUR_USD, paris(SUMMER_FRIDAY, 18, 0))

        assert verdict.next_window_opens_at == paris(date(2026, 8, 10), 9, 0)


class TestBlackouts:
    """« Hermes ne trade jamais le spike » (ROUTINE-016), hard gate.

    Seule regle du systeme qui prime sur un score de qualite maximal : si une
    devise de la paire est concernee par une publication en cours de fenetre,
    l'entree est refusee « meme si le setup est parfait ».
    """

    def test_a_us_release_silences_the_dollar_pairs_around_it(self) -> None:
        """CPI a 14h30 : politique `US_TIER_1` de 30 minutes avant, 45 apres."""
        release = paris(SUMMER_MONDAY, 14, 30)

        windows = CALENDAR.blackouts_for(EUR_USD, release, [macro_event(release)])

        assert local(windows[0].starts_at) == time(14, 0)
        assert local(windows[0].ends_at) == time(15, 15)

    def test_a_pair_without_the_concerned_currency_stays_free(self) -> None:
        """Le blackout suit la devise, pas l'heure : `EUR/JPY` ne touche pas le dollar."""
        release = paris(SUMMER_MONDAY, 14, 30)

        assert CALENDAR.blackouts_for(EUR_JPY, release, [macro_event(release)]) == ()

    @pytest.mark.parametrize(
        ("hour", "minute", "silenced"),
        [
            (13, 59, False),
            (14, 0, True),
            (14, 30, True),
            (15, 14, True),
            (15, 15, False),
        ],
    )
    def test_the_silence_is_start_inclusive_and_end_exclusive(
        self, hour: int, minute: int, silenced: bool
    ) -> None:
        release = paris(SUMMER_MONDAY, 14, 30)
        at = paris(SUMMER_MONDAY, hour, minute)

        windows = CALENDAR.blackouts_for(EUR_USD, at, [macro_event(release)])

        assert bool(windows) is silenced

    def test_a_release_pushed_back_by_half_an_hour_takes_its_window_with_it(self) -> None:
        """ROUTINE-017 : le blackout se calcule sur le `scheduled_at_utc` reel.

        Un tableau fige sur l'horaire habituel serait faux exactement au
        moment ou il compte.
        """
        release = paris(SUMMER_MONDAY, 15, 0)

        windows = CALENDAR.blackouts_for(EUR_USD, release, [macro_event(release)])

        assert local(windows[0].starts_at) == time(14, 30)
        assert local(windows[0].ends_at) == time(15, 45)

    def test_the_old_slot_is_free_once_the_release_has_moved(self) -> None:
        release = paris(SUMMER_MONDAY, 15, 0)
        old_slot = paris(SUMMER_MONDAY, 14, 0)

        assert CALENDAR.blackouts_for(EUR_USD, old_slot, [macro_event(release)]) == ()

    def test_a_tier_three_event_produces_no_silence_at_all(self) -> None:
        """Un evenement mineur n'a pas a couter une fenetre d'inaction."""
        release = paris(SUMMER_MONDAY, 14, 30)
        event = macro_event(release, category="INDICATEUR_MINEUR", tier="TIER_3")

        assert CALENDAR.blackouts_for(EUR_USD, release, [event]) == ()

    def test_an_unknown_category_falls_back_on_its_tier_policy(self) -> None:
        """Couvrir un evenement inconnu coute une fenetre ; ne pas le couvrir coute un spike."""
        release = paris(SUMMER_MONDAY, 14, 30)
        event = macro_event(release, currency="EUR", category="MYSTERE", tier="TIER_2")

        windows = CALENDAR.blackouts_for(EUR_USD, release, [event])

        assert local(windows[0].starts_at) == time(14, 15)
        assert local(windows[0].ends_at) == time(14, 45)

    def test_an_unknown_tier_one_category_gets_the_full_protection(self) -> None:
        release = paris(SUMMER_MONDAY, 14, 30)
        event = macro_event(release, category="MYSTERE", tier="TIER_1")

        windows = CALENDAR.blackouts_for(EUR_USD, release, [event])

        assert local(windows[0].starts_at) == time(14, 0)
        assert local(windows[0].ends_at) == time(15, 15)

    def test_the_ecb_keeps_a_longer_silence_after_the_decision(self) -> None:
        """La conference de presse suit la decision de trente minutes."""
        release = paris(SUMMER_MONDAY, 16, 0)
        event = macro_event(release, currency="EUR", category="ECB")

        windows = CALENDAR.blackouts_for(EUR_USD, release, [event])

        assert local(windows[0].starts_at) == time(15, 30)
        assert local(windows[0].ends_at) == time(17, 15)

    def test_a_blackout_alone_is_enough_to_refuse_an_entry(self) -> None:
        """Hors phase interdite et dans la fenetre : seul le blackout parle."""
        release = paris(SUMMER_MONDAY, 16, 0)
        event = macro_event(release, currency="EUR", category="ECB")

        verdict = CALENDAR.evaluate_entry_time(EUR_USD, release, events=[event])

        assert verdict.allowed is False
        assert verdict.reasons == (NoTradeReason.BLACKOUT,)
        assert verdict.blackout_ends_at is not None

    def test_a_pair_untouched_by_the_event_is_still_allowed(self) -> None:
        release = paris(SUMMER_MONDAY, 16, 0)
        event = macro_event(release, currency="EUR", category="ECB")

        verdict = CALENDAR.evaluate_entry_time(USD_CAD, release, events=[event])

        assert verdict.allowed is True


class TestTimeStop:
    """« min(ouverture + 6-8 h, fin de session, flat obligatoire) » (ROUTINE-020).

    La question posee est « le trade a-t-il encore une raison d'exister dans
    sa fenetre ? ». La reponse ne depasse jamais le flat : ROUTINE-021
    n'admet aucune prolongation.
    """

    def test_the_maximum_holding_time_can_be_the_binding_bound(self) -> None:
        """Ouverture a 01h00, sept heures de detention : l'echeance tombe a 08h00."""
        opened_at = paris(SUMMER_MONDAY, 1, 0)

        assert local(CALENDAR.time_stop_deadline(opened_at)) == time(8, 0)

    def test_the_end_of_session_can_be_the_binding_bound(self) -> None:
        """Ouverture a 09h30 en session de Londres : l'overlap ferme la these a 14h30."""
        opened_at = paris(SUMMER_MONDAY, 9, 30)

        assert local(CALENDAR.time_stop_deadline(opened_at)) == time(14, 30)

    def test_the_flat_can_be_the_binding_bound(self) -> None:
        opened_at = paris(SUMMER_MONDAY, 22, 0)

        assert CALENDAR.time_stop_deadline(opened_at) == CALENDAR.flat_deadline(SUMMER_MONDAY)

    def test_the_friday_deadline_drops_to_nine_pm(self) -> None:
        """Une position ouverte a 18h00 le vendredi meurt a 21h00, pas a 21h30."""
        opened_at = paris(SUMMER_FRIDAY, 18, 0)

        assert local(CALENDAR.time_stop_deadline(opened_at)) == time(21, 0)
        assert local(CALENDAR.time_stop_deadline(paris(SUMMER_MONDAY, 18, 0))) == time(21, 30)

    def test_a_shorter_holding_limit_shortens_the_deadline(self) -> None:
        """La duree maximale est configurable : le mecanisme est impose, pas la valeur."""
        service = TradingCalendarService(TradingCalendarConfig(max_holding_hours=2))
        opened_at = service.at_local(SUMMER_MONDAY, time(1, 0))

        assert service.business_datetime(service.time_stop_deadline(opened_at)).time() == (
            time(3, 0)
        )

    @settings(max_examples=50, deadline=None, derandomize=True)
    @given(minutes=st.integers(min_value=0, max_value=24 * 60))
    def test_no_opening_hour_produces_a_deadline_beyond_the_flat(self, minutes: int) -> None:
        """Propriete de bornage : le flat majore toutes les echeances, sans exception."""
        opened_at = paris(SUMMER_MONDAY, 0, 0) + timedelta(minutes=minutes)

        deadline = CALENDAR.time_stop_deadline(opened_at)

        assert deadline <= CALENDAR.flat_deadline(CALENDAR.trading_day_id(opened_at))


class TestPreviousTradingDay:
    """« Le PDH/PDL se calcule sur la journee ouvree precedente » (ROUTINE-035).

    Le Forex ne cote pas du vendredi soir au dimanche soir : un PDH calcule
    sur un samedi rendrait un niveau inexistant que personne ne regarde.
    """

    def test_monday_looks_back_at_friday(self) -> None:
        assert CALENDAR.previous_trading_day(SUMMER_MONDAY) == date(2026, 7, 31)

    def test_an_ordinary_day_looks_back_at_the_previous_day(self) -> None:
        assert CALENDAR.previous_trading_day(SUMMER_TUESDAY) == SUMMER_MONDAY

    def test_a_configured_holiday_is_skipped_like_a_weekend(self) -> None:
        service = TradingCalendarService(TradingCalendarConfig(holidays=("2026-08-06",)))

        assert service.previous_trading_day(SUMMER_FRIDAY) == date(2026, 8, 5)

    def test_a_run_of_holidays_is_skipped_entirely(self) -> None:
        service = TradingCalendarService(
            TradingCalendarConfig(holidays=("2026-08-05", "2026-08-04"))
        )

        assert service.previous_trading_day(date(2026, 8, 6)) == SUMMER_MONDAY

    def test_an_endless_closure_is_refused_rather_than_looping(self) -> None:
        """Une configuration de feries fausse ne doit pas figer un service de fond."""
        holidays = tuple(
            (SUMMER_FRIDAY + timedelta(days=offset)).isoformat() for offset in range(14)
        )
        service = TradingCalendarService(TradingCalendarConfig(holidays=holidays))

        with pytest.raises(ValueError, match="aucun jour ouvre"):
            service.previous_trading_day(date(2026, 8, 21))


class TestCalendarConfiguration:
    """L'ordre des jalons de fin de journee n'est pas negociable.

    Inverser deux bornes produirait un flat demande avant la reconciliation,
    donc une fermeture sur un inventaire non verifie. Le refus est prononce a
    la construction : un calendrier incoherent ne doit jamais exister.
    """

    @pytest.mark.parametrize(
        ("field", "value", "message"),
        [
            ("global_entry_lock", time(23, 0), "global_entry_lock >= pre_flat_reconciliation"),
            ("pre_flat_reconciliation", time(23, 0), "pre_flat_reconciliation >= mandatory_flat"),
            ("mandatory_flat", time(21, 0), "pre_flat_reconciliation >= mandatory_flat"),
            ("flat_verification", time(22, 0), "mandatory_flat >= flat_verification"),
            ("trading_day_reset", time(22, 0), "verification du flat doit preceder le reset"),
            ("friday_flat", time(16, 0), "jalons du vendredi incoherents"),
            ("friday_entry_lock", time(22, 0), "jalons du vendredi incoherents"),
        ],
    )
    def test_a_disordered_configuration_is_refused_at_construction(
        self, field: str, value: time, message: str
    ) -> None:
        with pytest.raises(ValueError, match=message):
            TradingCalendarConfig(**{field: value})

    def test_a_coherently_shifted_configuration_is_accepted(self) -> None:
        """Le validateur juge l'ordre, pas les valeurs : deplacer la journee reste permis."""
        config = TradingCalendarConfig(
            trading_day_reset=time(20, 0),
            global_entry_lock=time(17, 0),
            pre_flat_reconciliation=time(18, 30),
            mandatory_flat=time(19, 0),
            flat_verification=time(19, 5),
            journal_start=time(19, 0),
            friday_entry_lock=time(15, 0),
            friday_pre_flat_reconciliation=time(17, 30),
            friday_flat=time(18, 0),
        )

        assert config.mandatory_flat == time(19, 0)

    def test_an_inverted_session_window_is_refused(self) -> None:
        with pytest.raises(ValueError, match="fenetre invalide"):
            TradingCalendarConfig(europe_window={"start": time(17, 30), "end": time(9, 0)})

    def test_the_fingerprint_changes_with_the_configuration(self) -> None:
        """Il est embarque dans chaque verdict : deux calendriers ne se confondent pas."""
        default = TradingCalendarConfig().fingerprint()
        shortened = TradingCalendarConfig(max_holding_hours=6).fingerprint()

        assert len(default) == 64
        assert default != shortened

    def test_the_verdict_carries_the_fingerprint_of_the_calendar_that_produced_it(self) -> None:
        verdict = CALENDAR.evaluate_entry_time(EUR_USD, paris(SUMMER_MONDAY, 10, 0))

        assert verdict.calendar_fingerprint == CALENDAR.config.fingerprint()


def _production_modules() -> list[Path]:
    """Modules de production, calendrier exclu : lui seul a le droit de convertir."""
    return [
        path
        for package in PRODUCTION_PACKAGES
        for path in sorted((REPOSITORY_ROOT / package).rglob("*.py"))
        if CALENDAR_PACKAGE not in path.parents
    ]


def _syntax_tree(path: Path) -> ast.Module:
    return ast.parse(path.read_text(encoding="utf-8"))


def _uses_zoneinfo(tree: ast.Module) -> bool:
    """Vrai si le module importe `zoneinfo` ou nomme `ZoneInfo`.

    L'analyse porte sur l'arbre syntaxique et non sur le texte brut : plusieurs
    docstrings mentionnent legitimement `ZoneInfo` pour expliquer pourquoi
    elles ne l'utilisent pas. Ce que le critere interdit est de s'en servir.
    """
    return any(
        (
            isinstance(node, ast.Import)
            and any(alias.name.split(".")[0] == "zoneinfo" for alias in node.names)
        )
        or (isinstance(node, ast.ImportFrom) and (node.module or "").split(".")[0] == "zoneinfo")
        or (isinstance(node, ast.Name) and node.id == "ZoneInfo")
        or (isinstance(node, ast.Attribute) and node.attr == "ZoneInfo")
        for node in ast.walk(tree)
    )


def _names_the_business_timezone(tree: ast.Module) -> bool:
    """Vrai si `Europe/Paris` apparait comme valeur exploitable.

    Meme raison : le registre `ROUTINE-002` et plusieurs docstrings citent le
    fuseau dans une phrase, ce qui est le contraire d'un defaut. Seule une
    constante egale au nom du fuseau trahit un calcul local.
    """
    return any(
        isinstance(node, ast.Constant) and node.value == BUSINESS_TIMEZONE
        for node in ast.walk(tree)
    )


def test_no_production_module_outside_the_calendar_uses_zoneinfo() -> None:
    """Critere de fin, section 3.10 : une seule source de verite temporelle.

    Un second convertisseur suffirait a desynchroniser le systeme au passage a
    l'heure d'ete : la moitie des composants deplacerait sa journee, l'autre
    non, et le desaccord ne se verrait que sur les compteurs de fin de mois.
    """
    offenders = [
        str(path.relative_to(REPOSITORY_ROOT))
        for path in _production_modules()
        if _uses_zoneinfo(_syntax_tree(path))
    ]

    assert offenders == []


def test_no_production_module_outside_the_calendar_names_the_paris_timezone() -> None:
    offenders = [
        str(path.relative_to(REPOSITORY_ROOT))
        for path in _production_modules()
        if _names_the_business_timezone(_syntax_tree(path))
    ]

    assert offenders == []


def test_the_calendar_is_the_place_where_the_paris_timezone_lives() -> None:
    """Garde-fou du garde-fou : sans lui, les deux tests precedents seraient vides."""
    modules = sorted(CALENDAR_PACKAGE.rglob("*.py"))

    trees = [_syntax_tree(path) for path in modules]

    assert any(_uses_zoneinfo(tree) for tree in trees)
    assert any(_names_the_business_timezone(tree) for tree in trees)
    assert len(_production_modules()) > 100
