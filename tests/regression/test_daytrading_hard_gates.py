"""Non-regression des hard gates day trading, sur la chaine qui autorise.

Ce fichier ne teste pas le moteur pur : `tests/unit/test_risk_daytrading.py`
s'en charge deja, et il le fait mieux, sans base ni service. Ce qu'il verifie
est plus etroit et plus important — **que les controles atteignent le seul
composant capable d'emettre un jeton signe**, et qu'ils y refusent vraiment.

La distinction n'est pas theorique : pendant tout un temps, `evaluate_trade`
savait appliquer les onze controles de session et `RiskService.evaluate`
n'avait aucun moyen de les lui transmettre. Chaque test unitaire etait vert,
et la chaine d'execution reelle approuvait un trade en plein blackout US, hors
fenetre de la paire et sans reference de watchlist. Un controle qui n'est pas
sur le chemin de la signature n'est pas un controle.

Six situations, tirees de six defauts qui ont existe :

1. une journee `NO_TRADE_DEFAULT` bloque reellement l'entree ;
2. le creux de midi ne laisse passer que les setups A+ ;
3. aucune fenetre proposee ne tombe un samedi ;
4. watchlist, veto de fond et tier de liquidite sont relus **en base** ;
5. un vrai trade EUR/USD a l'open de Londres reste possible ;
6. 0,75 % divise par deux vaut exactement 0,375 %, pas 0,25 %.

Le sixieme merite un mot. L'implementation arrondissait le risque final vers
le bas sur une echelle fixe, ce qui transformait 0,375 % en 0,25 % : un tiers
du risque disparaissait dans un arrondi, sans qu'aucun document ne le demande.
Les trois paliers de `sheet.md` bornent le risque de **base** ; le risque final
en derive et garde sa valeur exacte. Seule la taille de position s'arrondit,
aux contraintes du broker.
"""

from collections.abc import Sequence
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from uuid import UUID, uuid4

import pytest
from pydantic import SecretStr

from domain.enums import (
    Direction,
    FundamentalBias,
    RegulatorState,
    TradingDayStatus,
    TradingPhase,
    TradingSession,
    TriangulationVerdict,
    VetoStrength,
)
from domain.models import (
    BackgroundBias,
    ConditionalPlan,
    InstrumentMetadata,
    Money,
    Pair,
    Price,
    StrategyVersionSet,
    TradeProposal,
    WatchlistEntry,
)
from engines.calendar import (
    ScheduledEvent,
    TradingCalendarService,
    next_window_open,
    trading_day_bounds,
)
from engines.risk import (
    AnalysisFacts,
    RiskEngineConfig,
    final_risk_pct,
)
from infrastructure.risk import (
    InMemoryRiskEvaluationRepository,
    InMemoryRiskStateRepository,
    RiskService,
)

D = Decimal
CONFIG = RiskEngineConfig()
CALENDAR = TradingCalendarService()
PAIR = Pair("EUR_USD")
EQUITY = Money.of(D(100000), "EUR")
VERSIONS = StrategyVersionSet(fundamental="1.0.0", technical="1.0.0", risk="1.0.0")

INSTRUMENT = InstrumentMetadata(
    pair=PAIR,
    pip_size=D("0.0001"),
    quote_to_account_rate=D(1),
    account_currency="EUR",
)

#: Mardi 5 aout 2025. Un jour de semaine ordinaire, ni lundi (ou le week-end
#: precedent pese encore) ni vendredi (ou le cran de §11.4 s'applique).
TRADING_DATE = date(2025, 8, 5)


def _at(hour: int, minute: int = 0) -> datetime:
    """Instant UTC correspondant a une heure de Paris ce jour-la.

    Paris est a UTC+2 en aout. Ecrire l'heure de Paris rend les tests lisibles
    a cote des documents, qui ne parlent jamais en UTC.
    """
    return datetime(2025, 8, 5, hour - 2, minute, tzinfo=UTC)


LONDON_OPEN = _at(9, 30)
MIDDAY = _at(13, 0)


def _proposal(**overrides: object) -> TradeProposal:
    """Proposition geometriquement valide : R/R = 2,0, qualite 95."""
    base: dict[str, object] = {
        "decision_id": uuid4(),
        "pair": PAIR,
        "direction": Direction.LONG,
        "entry": Price(D("1.0820")),
        "stop": Price(D("1.0770")),
        "target": Price(D("1.0920")),
        "quality_score": 95,
        "strategy_versions": VERSIONS,
    }
    base.update(overrides)
    return TradeProposal(**base)  # type: ignore[arg-type]


class FakeSessionSource:
    """Faits de journee en memoire, avec les memes reponses que la base.

    Reproduit `PersistedSessionContext` sans PostgreSQL. Les valeurs par defaut
    decrivent une journee **conforme** : journee ouverte, brief valide, paire en
    watchlist, plan conditionnel en vigueur, aucun biais opposant, regulateur
    normal. Chaque test degrade exactement un fait, ce qui rend le refus
    attribuable a ce fait-la et pas au montage.
    """

    def __init__(self, **overrides: object) -> None:
        self.status: TradingDayStatus | None = TradingDayStatus.OPEN
        self.brief_id: UUID | None = uuid4()
        self.entry: WatchlistEntry | None = WatchlistEntry(
            pair=PAIR,
            rank=1,
            liquidity_tier="TIER_1",
            driver_alignment="ALIGNED",
            allowed_sessions=(TradingSession.LONDON,),
            reason="driver EUR, zone daily",
        )
        self.plan: ConditionalPlan | None = ConditionalPlan(
            trading_day_id=uuid4(),
            pair=PAIR,
            fundamental_scenario="divergence BCE / Fed",
            trigger="cassure du plus haut asiatique",
            expected_reaction="continuation vers la zone daily",
            technical_location="retest zone H1",
            allowed_setup_types=("BREAKOUT_RETEST",),
            invalidation="retour sous le plus bas asiatique",
            source="test-non-regression",
            valid_from=_at(7, 0),
            expires_at=_at(21, 0),
        )
        self.biases: dict[str, BackgroundBias] = {}
        self.regulator: RegulatorState | None = RegulatorState.NORMAL
        self.events: tuple[ScheduledEvent, ...] = ()
        for key, value in overrides.items():
            setattr(self, key, value)

    async def trading_day_status(self, trading_date: date) -> TradingDayStatus | None:
        del trading_date
        return self.status

    async def morning_brief_id(self, trading_date: date) -> UUID | None:
        del trading_date
        return self.brief_id

    async def watchlist_entry(self, trading_date: date, pair: Pair) -> WatchlistEntry | None:
        del trading_date
        return self.entry if self.entry is not None and self.entry.pair == pair else None

    async def conditional_plan(
        self, trading_date: date, pair: Pair, at: datetime
    ) -> ConditionalPlan | None:
        del trading_date, pair, at
        return self.plan

    async def background_bias(self, currency: str, at: datetime) -> BackgroundBias | None:
        del at
        return self.biases.get(currency)

    async def regulator_state(self, trading_date: date) -> RegulatorState | None:
        del trading_date
        return self.regulator

    async def scheduled_events(self, at: datetime) -> Sequence[ScheduledEvent]:
        del at
        return self.events


#: Cle de test. Sans cle de signature, une evaluation approuvee ne porte pas
#: de jeton : `HERMES_EXECUTION_SIGNING_KEY` n'a pas de defaut et son absence
#: bloque toute execution. Les tests qui verifient l'approbation doivent donc
#: en fournir une, sans quoi ils testeraient le blocage plutot que le verdict.
SIGNING_KEY = SecretStr("cle-de-test-non-regression-day-trading")


def _service(source: FakeSessionSource | None, *, config: RiskEngineConfig = CONFIG) -> RiskService:
    return RiskService(
        InMemoryRiskStateRepository(),
        InMemoryRiskEvaluationRepository(),
        config=config,
        reference_equity=EQUITY,
        signing_key=SIGNING_KEY,
        session_source=source,
    )


async def _evaluate(
    source: FakeSessionSource | None,
    *,
    at: datetime = LONDON_OPEN,
    analysis: AnalysisFacts | None = None,
    **proposal_overrides: object,
):
    """Evaluation complete, telle que la ferait le pipeline de decision."""
    return await _service(source).evaluate(
        _proposal(**proposal_overrides),
        instrument=INSTRUMENT,
        analysis=analysis,
        now=at,
    )


ALIGNED = AnalysisFacts(
    driver_currency="EUR",
    setup_session=TradingSession.LONDON,
    setup_type="BREAKOUT_RETEST",
    triangulation=TriangulationVerdict.COHERENT,
)


# --------------------------------------------------------------------- 1


class TestNoTradeDefaultBlocks:
    """« Si une anomalie au reset : NO_TRADE demain » (routine 23h00).

    Le statut existait, etait calcule, etait persiste — et n'etait lu par
    personne. Une journee declaree non tradable approuvait des trades.
    """

    async def test_a_no_trade_day_refuses_an_otherwise_perfect_trade(self) -> None:
        source = FakeSessionSource(status=TradingDayStatus.NO_TRADE_DEFAULT)

        evaluation = await _evaluate(source, analysis=ALIGNED)

        assert not evaluation.approved
        assert evaluation.approval is None

    @pytest.mark.parametrize(
        "status",
        [TradingDayStatus.NO_TRADE_DEFAULT, TradingDayStatus.CLOSED, TradingDayStatus.FAILED],
    )
    async def test_only_an_open_day_lets_an_entry_through(self, status: TradingDayStatus) -> None:
        """Trois statuts sur quatre interdisent l'entree, `OPEN` seul l'autorise."""
        evaluation = await _evaluate(FakeSessionSource(status=status), analysis=ALIGNED)

        assert not evaluation.approved
        assert not status.allows_new_entries

    async def test_an_unknown_status_is_not_an_open_day(self) -> None:
        """Aucune journee en base n'est un doute, donc un refus.

        C'est le cas du systeme demarre sans routine du matin : il ne sait pas
        s'il peut trader, donc il ne trade pas.
        """
        evaluation = await _evaluate(FakeSessionSource(status=None), analysis=ALIGNED)

        assert not evaluation.approved


# --------------------------------------------------------------------- 2


class TestMiddayNeedsAPlus:
    """§12.8 : « 12h30-14h00, creux de liquidite : pas de nouvelle entree,
    sauf setup A+ ».

    La regle n'etait encodee nulle part. Elle l'est desormais dans les portes
    de session — et la qualite A+ est **recalculee** par le Risk Engine, sans
    quoi il aurait suffi a l'appelant de se declarer A+ pour rouvrir le creux.
    """

    async def test_midday_refuses_an_ordinary_setup(self) -> None:
        evaluation = await _evaluate(
            FakeSessionSource(), at=MIDDAY, analysis=ALIGNED, quality_score=70
        )

        assert not evaluation.approved
        assert CALENDAR.evaluate_entry_time(PAIR, MIDDAY).phase is TradingPhase.MIDDAY

    async def test_midday_accepts_a_setup_that_is_really_a_plus(self) -> None:
        """Qualite 95, R/R 2,0, tier 1, aucun veto, triangulation coherente."""
        evaluation = await _evaluate(FakeSessionSource(), at=MIDDAY, analysis=ALIGNED)

        assert evaluation.approved

    async def test_a_caller_cannot_declare_itself_a_plus(self) -> None:
        """Le seul champ qui desserrerait une porte n'est pas transmissible.

        Si `is_a_plus_setup` apparaissait un jour dans `AnalysisFacts`, Hermes
        pourrait s'ouvrir le creux de midi, l'apres-midi new-yorkaise et la
        session asiatique en changeant un booleen.
        """
        assert "is_a_plus_setup" not in AnalysisFacts.model_fields

    async def test_a_high_quality_setup_out_of_triangulation_is_not_a_plus(self) -> None:
        """Un warning critique disqualifie la qualite maximale (§11.3).

        Le score seul ne suffit pas : c'est la difference entre « beau setup »
        et « setup dont toutes les lectures concordent ».
        """
        evaluation = await _evaluate(
            FakeSessionSource(),
            at=MIDDAY,
            analysis=ALIGNED.model_copy(update={"triangulation": TriangulationVerdict.UNKNOWN}),
        )

        assert not evaluation.approved


# --------------------------------------------------------------------- 3


class TestNoWeekendWindow:
    """Le marche des changes ferme le vendredi soir et rouvre le dimanche.

    `next_window_open` proposait un samedi matin : une attente calculee sur ce
    resultat aurait reveille Hermes devant un marche ferme.
    """

    def test_a_friday_evening_wait_never_lands_on_saturday(self) -> None:
        friday_evening = datetime(2025, 8, 8, 20, 0, tzinfo=UTC)

        opening = next_window_open(PAIR, friday_evening, config=CALENDAR.config)

        assert opening is None or opening.weekday() != 5

    @pytest.mark.parametrize("day", range(1, 15))
    def test_no_starting_point_of_the_fortnight_proposes_a_weekend(self, day: int) -> None:
        """Balaye deux semaines completes, week-ends inclus."""
        start = datetime(2025, 8, day, 18, 30, tzinfo=UTC)

        opening = next_window_open(PAIR, start, config=CALENDAR.config)

        assert opening is None or opening.weekday() not in (5, 6)

    def test_a_saturday_has_no_tradable_window_at_all(self) -> None:
        saturday = date(2025, 8, 9)
        start, end = trading_day_bounds(saturday, config=CALENDAR.config)

        assert start < end  # la journee logique existe...
        gate = CALENDAR.evaluate_entry_time(PAIR, datetime(2025, 8, 9, 12, 0, tzinfo=UTC))
        assert not gate.allowed  # ... mais rien n'y est tradable


# --------------------------------------------------------------------- 4


class TestPersistedFactsAreReread:
    """Le Risk Engine relit ce qu'il exige, il ne le croit pas sur parole.

    C'est le meme principe que RISK-010 pour le R/R : le moteur recalcule
    `|target-entry| / |entry-stop|` au lieu de lire le `rr` declare. Un hard
    gate dont l'entree vient de l'appelant n'est pas un hard gate.
    """

    async def test_a_pair_outside_the_watchlist_is_refused(self) -> None:
        source = FakeSessionSource(entry=None)

        evaluation = await _evaluate(source, analysis=ALIGNED)

        assert not evaluation.approved

    async def test_a_hard_background_veto_refuses_the_entry(self) -> None:
        """Un veto HARD sur l'euro interdit un long EUR/USD (§6.3)."""
        source = FakeSessionSource(
            biases={
                "EUR": BackgroundBias(
                    currency="EUR",
                    direction=FundamentalBias.BEARISH,
                    veto=VetoStrength.HARD,
                    updated_at=_at(7, 0),
                    valid_until=_at(21, 0),
                    rationale="BCE plus accommodante qu'attendu",
                )
            }
        )

        evaluation = await _evaluate(source, analysis=ALIGNED)

        assert not evaluation.approved

    async def test_the_veto_reads_the_quote_currency_the_right_way_round(self) -> None:
        """Un biais **haussier** dollar s'oppose a un long EUR/USD.

        Sans l'inversion sur la devise de cotation, ce veto laisserait passer
        exactement les trades qu'il devrait freiner — et freinerait les autres.
        """
        source = FakeSessionSource(
            biases={
                "USD": BackgroundBias(
                    currency="USD",
                    direction=FundamentalBias.BULLISH,
                    veto=VetoStrength.HARD,
                    updated_at=_at(7, 0),
                    valid_until=_at(21, 0),
                    rationale="Fed plus restrictive qu'attendu",
                )
            }
        )

        evaluation = await _evaluate(source, analysis=ALIGNED)

        assert not evaluation.approved

    async def test_a_missing_conditional_plan_refuses_the_entry(self) -> None:
        """ROUTINE-007 : toute entree cite le plan du matin."""
        evaluation = await _evaluate(FakeSessionSource(plan=None), analysis=ALIGNED)

        assert not evaluation.approved

    async def test_a_setup_type_absent_from_the_plan_is_refused(self) -> None:
        """Ajouter un setup en cours de journee reecrit le plan a posteriori."""
        evaluation = await _evaluate(
            FakeSessionSource(),
            analysis=ALIGNED.model_copy(update={"setup_type": "MEAN_REVERSION"}),
        )

        assert not evaluation.approved

    async def test_a_stopped_regulator_refuses_every_entry(self) -> None:
        evaluation = await _evaluate(
            FakeSessionSource(regulator=RegulatorState.STOPPED_REVIEW), analysis=ALIGNED
        )

        assert not evaluation.approved

    async def test_a_service_without_a_source_refuses_instead_of_abstaining(self) -> None:
        """Ne pas pouvoir verifier n'est pas une raison d'autoriser.

        Le contexte de session a d'abord porte un drapeau
        `business_context_known` : sans source branchee, les controles metier
        etaient rapportes « non evaluables » et l'entree passait sur les seuls
        criteres horaires. C'etait precisement le « visible mais non
        evaluable » qu'un hard gate ne peut pas se permettre — un montage
        incomplet ressemblait alors a un montage conforme.

        Le drapeau garde un sens dans l'outil MCP, qui *informe* Hermes et ou
        distinguer « pas verifie » de « en faute » est utile. Sur le chemin de
        la signature, il n'en a aucun : la seule question est d'autoriser ou
        non, et un Risk Engine qui ne lit pas ce qu'il doit verifier est en
        panne, pas permissif.
        """
        evaluation = await _evaluate(None, analysis=ALIGNED)

        assert not evaluation.approved
        assert evaluation.approval is None


# --------------------------------------------------------------------- 5


class TestLondonOpenStaysTradable:
    """Le contre-test des quatre precedents.

    Un jeu de regles qui refuse tout est trivialement sur et parfaitement
    inutile. L'intersection des fenetres de devises, un temps envisagee,
    rendait `EUR/USD` intradable a 09h30 — c'est-a-dire exactement au moment
    du setup phare de la strategie. Ce test existe pour que le systeme reste
    capable de dire oui.
    """

    async def test_the_flagship_setup_is_approved(self) -> None:
        evaluation = await _evaluate(FakeSessionSource(), analysis=ALIGNED)

        assert evaluation.approved
        assert evaluation.approval is not None
        assert evaluation.risk_pct is not None
        assert evaluation.risk_pct > 0

    async def test_an_eur_driven_setup_passes_where_a_usd_driven_one_does_not(self) -> None:
        """09h30 : l'euro est en session, le dollar dort.

        L'union des fenetres ouvre la paire des que l'une des deux devises est
        active ; elle ne dit pas laquelle porte le mouvement. Un setup dollar
        emprunterait ici la legitimite de l'euro, au moment ou le spread du
        dollar est le plus large.
        """
        eur = await _evaluate(FakeSessionSource(), analysis=ALIGNED)
        usd = await _evaluate(
            FakeSessionSource(), analysis=ALIGNED.model_copy(update={"driver_currency": "USD"})
        )

        assert eur.approved
        assert not usd.approved

    async def test_a_london_setup_does_not_survive_into_the_new_york_afternoon(self) -> None:
        """La these d'un setup d'open de Londres n'existe plus a 17h30."""
        evaluation = await _evaluate(FakeSessionSource(), at=_at(17, 30), analysis=ALIGNED)

        assert not evaluation.approved


# --------------------------------------------------------------------- 6


class TestFinalRiskKeepsItsExactValue:
    """Les paliers de `sheet.md` bornent le risque de **base**, pas le final.

    L'implementation arrondissait le risque final vers le bas sur une echelle
    fixe : 0,75 % reduit de moitie donnait 0,25 % au lieu de 0,375 %. Un tiers
    du risque disparaissait dans un arrondi qu'aucun document ne demande, et
    la reservation du budget journalier s'en trouvait fausse a chaque
    reduction du regulateur.
    """

    def test_three_quarters_halved_is_three_eighths(self) -> None:
        result = final_risk_pct(
            D("0.75"),
            session=TradingSession.LONDON,
            is_friday=False,
            veto=VetoStrength.NONE,
            regulator=RegulatorState.REDUCED,
            config=CONFIG,
        )

        assert result == D("0.375")

    @pytest.mark.parametrize(
        ("base", "expected"),
        [(D("1.0"), D("0.5")), (D("0.75"), D("0.375")), (D("0.5"), D("0.25"))],
    )
    def test_the_regulator_halves_exactly(self, base: Decimal, expected: Decimal) -> None:
        result = final_risk_pct(
            base,
            session=TradingSession.LONDON,
            is_friday=False,
            veto=VetoStrength.NONE,
            regulator=RegulatorState.REDUCED,
            config=CONFIG,
        )

        assert result == expected

    def test_the_achievable_set_is_derived_from_the_base_ladder(self) -> None:
        """Cinq valeurs, obtenues par derivation et non par configuration."""
        assert CONFIG.achievable_final_risk_levels == {
            D("0.25"),
            D("0.375"),
            D("0.5"),
            D("0.75"),
            D("1.0"),
        }

    def test_no_configuration_field_can_widen_the_achievable_set(self) -> None:
        assert "achievable_final_risk_levels" not in RiskEngineConfig.model_fields
        assert "allowed_final_risk_levels" not in RiskEngineConfig.model_fields

    async def test_the_approved_risk_is_never_rounded_on_the_signing_path(self) -> None:
        """Bout en bout : ce que le jeton porte appartient a l'ensemble derive.

        C'est la propriete qui rend les statistiques comparables d'un mois sur
        l'autre — cinq valeurs possibles, auditables — sans arrondir le
        pourcentage lui-meme.
        """
        for regulator in (RegulatorState.NORMAL, RegulatorState.REDUCED):
            evaluation = await _evaluate(FakeSessionSource(regulator=regulator), analysis=ALIGNED)

            assert evaluation.approved
            assert evaluation.risk_pct in CONFIG.achievable_final_risk_levels

    def test_a_position_size_is_the_only_thing_that_gets_rounded(self) -> None:
        """Un risque exact peut donner une taille non entiere : elle, s'arrondit.

        La distinction est tout l'objet de la correction : quantifier des
        unites est une contrainte du broker, quantifier un pourcentage est une
        perte d'information.
        """
        exact = final_risk_pct(
            D("0.75"),
            session=TradingSession.LONDON,
            is_friday=False,
            veto=VetoStrength.NONE,
            regulator=RegulatorState.REDUCED,
            config=CONFIG,
        )
        assert exact is not None

        risked = EQUITY.amount * exact / D(100)

        assert risked == D("375.000")  # 0,375 % de 100 000, sans perte
        assert risked != D(250)  # ce que l'arrondi rendait


# --------------------------------------------------------------------- bonus


async def test_the_flat_deadline_closes_the_day_for_everyone() -> None:
    """Apres l'heure du flat, plus aucune entree, quel que soit le contexte.

    Le flat obligatoire n'est pas un controle parmi d'autres : c'est la
    promesse qui rend le systeme tenable sans surveillance de nuit.
    """
    after_flat = _at(22, 30)

    evaluation = await _evaluate(FakeSessionSource(), at=after_flat, analysis=ALIGNED)

    assert not evaluation.approved


async def test_an_entry_too_close_to_the_lock_is_refused() -> None:
    """Ouvrir une position qu'il faudra fermer dans la minute n'a pas de sens."""
    lock = CALENDAR.config.global_entry_lock
    just_before = datetime(2025, 8, 5, lock.hour - 2, lock.minute, tzinfo=UTC) - timedelta(
        seconds=30
    )

    evaluation = await _evaluate(FakeSessionSource(), at=just_before, analysis=ALIGNED)

    assert not evaluation.approved


class TestTradeContextSurvivesPersistence:
    """Le contexte day trading d'un trade clos doit survivre a l'ecriture.

    Treize champs vivaient dans `TradeFeatures` sans colonne correspondante :
    ils etaient silencieusement perdus, et chaque trade relu revenait avec
    `day_of_week = None`. La segmentation par jour de semaine retombait donc
    entierement sur `UNKNOWN` — tout en produisant des statistiques d'apparence
    normale, ce qui est la pire facon d'echouer.

    Le test tient sur le mapping, pas sur PostgreSQL : c'est la que la perte
    avait lieu.
    """

    def test_every_context_field_has_a_column(self) -> None:
        from domain.models import TradeFeatures
        from infrastructure.db import TradeFeaturesRow

        metadata = {"schema_version", "source", "version", "id", "created_at", "updated_at"}
        columns = {column.name for column in TradeFeaturesRow.__table__.columns}

        assert set(TradeFeatures.model_fields) - metadata <= columns

    def test_the_context_makes_the_round_trip(self) -> None:
        """Ecriture puis relecture : aucune valeur ne doit s'evaporer."""
        from domain.enums import DowRegime, PostNewsState, TimeStopVerdict, TradeOutcome
        from domain.models import TradeFeatures
        from infrastructure.db import TradeFeaturesRow
        from infrastructure.experience.repository import _to_domain, _values

        original = TradeFeatures(
            source="test",
            position_id="pos-contexte",
            pair=PAIR,
            direction=Direction.LONG,
            closed_at=LONDON_OPEN,
            technical_regime=DowRegime.BULLISH,
            outcome=TradeOutcome.WIN,
            realized_r=D("1.8"),
            trading_phase=TradingPhase.LONDON_PRIME,
            day_of_week=1,
            watchlist_rank=2,
            entry_window="09:00-12:30",
            time_to_flat=480,
            blackout_distance=95,
            vwap_context="ABOVE_VWAP",
            pdh_pdl_context="ABOVE_PDH",
            asia_range_context="ABOVE_ASIA_RANGE",
            post_news_context=PostNewsState.READY,
            time_stop_result=TimeStopVerdict.KEEP,
        )

        # `created_at` / `updated_at` sont poses par la base ; une ligne
        # detachee ne les a pas, et ils ne sont pas le sujet ici.
        row = TradeFeaturesRow(**_values(original), created_at=LONDON_OPEN, updated_at=LONDON_OPEN)
        restored = _to_domain(row)

        assert restored.day_of_week == 1
        assert restored.trading_phase is TradingPhase.LONDON_PRIME
        assert restored.entry_window == "09:00-12:30"
        assert restored.watchlist_rank == 2
        assert restored.time_to_flat == 480
        assert restored.blackout_distance == 95
        assert restored.vwap_context == "ABOVE_VWAP"
        assert restored.pdh_pdl_context == "ABOVE_PDH"
        assert restored.asia_range_context == "ABOVE_ASIA_RANGE"
        assert restored.post_news_context is PostNewsState.READY
        assert restored.time_stop_result is TimeStopVerdict.KEEP

    def test_weekday_segmentation_is_no_longer_always_unknown(self) -> None:
        """La consequence concrete de la perte, et sa disparition."""
        from domain.enums import TradeOutcome
        from domain.models import TradeFeatures
        from engines.experience.segments import by_weekday
        from infrastructure.db import TradeFeaturesRow
        from infrastructure.experience.repository import _to_domain, _values

        tuesday = TradeFeatures(
            source="test",
            position_id="pos-mardi",
            pair=PAIR,
            direction=Direction.LONG,
            closed_at=LONDON_OPEN,
            outcome=TradeOutcome.WIN,
            day_of_week=1,
        )

        row = TradeFeaturesRow(**_values(tuesday), created_at=LONDON_OPEN, updated_at=LONDON_OPEN)

        assert by_weekday(_to_domain(row)) == "TUESDAY"
