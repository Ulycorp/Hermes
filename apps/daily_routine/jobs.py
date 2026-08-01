"""Travaux de chaque jalon de la journee (plan sections 12.3 a 12.15).

Un jalon est une heure a laquelle quelque chose de **deterministe** doit se
produire : verifier, mesurer, journaliser. Aucun de ces travaux ne decide :
ils constatent et rendent un compte rendu qu'Hermes, le Risk Engine ou
l'operateur exploiteront ensuite.

Discipline commune a tous, heritee de `apps/bootstrap/sequence.py` : une
source absente produit `SKIPPED` ou `UNAVAILABLE`, jamais une valeur
plausible. Le vocabulaire d'issue (`CheckOutcome`) est celui du demarrage,
volontairement : constater l'etat du systeme a 23h00 et le constater au boot
sont le meme geste, et deux echelles concurrentes se seraient contredites.

Consequence assumee du reset (section 12.3) : **toute verification qui n'est
pas `OK` place la journee en `NO_TRADE_DEFAULT`.** Une sonde absente n'est
pas une bonne nouvelle, et le document est explicite — « si anomalie :
NO_TRADE ». Un demarrage optimiste est precisement ce qu'il interdit.
"""

from collections.abc import Mapping, Sequence
from datetime import date, datetime, timedelta
from decimal import Decimal
from enum import StrEnum
from typing import Final, Protocol
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field

from apps.bootstrap.sequence import CheckOutcome
from apps.daily_routine.state_machine import SOURCE
from apps.daily_routine.time_stop import build_time_stop_policy, review_time_stop
from domain.enums import (
    HealthState,
    PositionState,
    Timeframe,
    TimeStopVerdict,
    TradingDayStatus,
)
from domain.models import (
    AsiaSessionSummary,
    BrokerAccount,
    CurrencyCode,
    DailyPlanReview,
    FiniteDecimal,
    NoTradeDecision,
    Pair,
    Position,
    RiskState,
    SegmentStatistics,
    TradingDay,
    UtcDatetime,
    WeeklyReview,
)
from engines.calendar import (
    ROUTINE_VERSION,
    ScheduledEvent,
    TradingCalendarService,
    previous_trading_day,
)
from engines.risk import check_flat_compliance
from engines.technical import atr, prepare_series
from gateways.execution import ReconciliationService
from infrastructure.execution import ExecutionRepository
from infrastructure.logging import get_logger
from infrastructure.risk import RiskService
from mcp.common.ports import BrokerReadPort, CandleReadPort

_logger = get_logger("daily-routine.jobs")

_FROZEN = ConfigDict(extra="forbid", frozen=True)

#: Devises surveillees par la sentinelle asiatique (section 12.4). CNH n'est
#: pas tradable ici : elle est surveillee parce qu'elle deplace AUD et NZD.
ASIA_WATCHED_CURRENCIES: Final[tuple[str, ...]] = ("JPY", "AUD", "NZD", "CNH")


class ResetCheck(StrEnum):
    """Les verifications du reset de 23h00 (section 12.3).

    Vocabulaire local a la routine : il ne provient d'aucun document metier
    et n'a donc pas sa place dans `domain/enums`.
    """

    SCHEDULE = "SCHEDULE"
    RISK_RESET = "RISK_RESET"
    EQUITY = "EQUITY"
    BROKER = "BROKER"
    MARKET_FEED = "MARKET_FEED"
    MACRO_FEED = "MACRO_FEED"
    SPREAD = "SPREAD"
    KILL_SWITCH = "KILL_SWITCH"
    FLAT = "FLAT"


class AsiaWakeReason(StrEnum):
    """Seuls motifs de reveil d'Hermes la nuit (section 12.4).

    La liste est fermee : « Hermes est reveille uniquement pour » BoJ, RBA,
    RBNZ, donnees Australie, PMI Chine, intervention, mouvement exceptionnel.
    Tout le reste alimente le brief sans reveiller personne.
    """

    BOJ = "BOJ"
    RBA = "RBA"
    RBNZ = "RBNZ"
    AUSTRALIA_DATA = "AUSTRALIA_DATA"
    CHINA_PMI = "CHINA_PMI"
    INTERVENTION = "INTERVENTION"
    EXCEPTIONAL_MOVE = "EXCEPTIONAL_MOVE"


#: Categories de calendrier reconnues comme motif de reveil. La cle est la
#: `category` de `ScheduledEvent`, telle que la fournit le calendrier.
_ASIA_EVENT_REASONS: Final[dict[str, AsiaWakeReason]] = {
    "BOJ": AsiaWakeReason.BOJ,
    "RBA": AsiaWakeReason.RBA,
    "RBNZ": AsiaWakeReason.RBNZ,
    "AUSTRALIA_DATA": AsiaWakeReason.AUSTRALIA_DATA,
    "CHINA_PMI": AsiaWakeReason.CHINA_PMI,
    "INTERVENTION": AsiaWakeReason.INTERVENTION,
}


class RoutineCheckReport(BaseModel):
    """Resultat d'une verification unitaire du reset."""

    model_config = _FROZEN

    check: ResetCheck
    outcome: CheckOutcome
    detail: str
    observed: dict[str, str] = Field(default_factory=dict)

    @property
    def blocks_trading(self) -> bool:
        return self.outcome is not CheckOutcome.OK


class ResetCheckReport(BaseModel):
    """Compte rendu du reset de 23h00."""

    model_config = _FROZEN

    at: UtcDatetime
    trading_date: date
    checks: tuple[RoutineCheckReport, ...] = ()
    status: TradingDayStatus = TradingDayStatus.OPEN
    blocked_reason: str | None = None
    kill_switch_engaged: bool = False
    trading_day_id: UUID | None = None
    #: `False` quand la journee existait deja : le reset n'a rien recree.
    trading_day_created: bool = False

    @property
    def anomalies(self) -> tuple[RoutineCheckReport, ...]:
        return tuple(check for check in self.checks if check.blocks_trading)


class AsiaObservation(BaseModel):
    """Mouvement observe sur une devise asiatique pendant la nuit.

    `move` et `reference` sont dans la meme unite (points, ou unites de
    cotation) : leur rapport dit combien de fois la volatilite de reference a
    ete parcourue. Quand l'une des deux manque, l'observation est
    **inevaluable** — ce qui n'est pas la meme chose qu'un mouvement normal.
    """

    model_config = _FROZEN

    currency: CurrencyCode
    move: FiniteDecimal | None = None
    #: Reference de volatilite (ATR de la fenetre, par exemple), > 0.
    reference: FiniteDecimal | None = None
    intervention_suspected: bool = False
    note: str = ""

    @property
    def is_evaluable(self) -> bool:
        return self.move is not None and self.reference is not None and self.reference > 0

    def move_ratio(self) -> Decimal | None:
        """Amplitude en multiples de la reference, `None` si inevaluable."""
        if self.move is None or self.reference is None or self.reference <= 0:
            return None
        return abs(self.move) / self.reference


class AsiaSentinelReport(BaseModel):
    """Ce que la nuit a produit (section 12.4)."""

    model_config = _FROZEN

    at: UtcDatetime
    watched_currencies: tuple[str, ...] = ASIA_WATCHED_CURRENCIES
    events_seen: tuple[str, ...] = ()
    wake_reasons: tuple[AsiaWakeReason, ...] = ()
    #: Devises dont le mouvement n'a pas pu etre juge : une source morte est
    #: invisible si on la confond avec « rien ne s'est passe ».
    unevaluable: tuple[CurrencyCode, ...] = ()
    moves: dict[CurrencyCode, FiniteDecimal] = Field(default_factory=dict)
    notes: tuple[str, ...] = ()

    @property
    def should_wake_hermes(self) -> bool:
        return bool(self.wake_reasons)


class PairSpreadReading(BaseModel):
    """Lecture de spread sur une paire, avec sa limite configuree."""

    model_config = _FROZEN

    pair: Pair
    spread: FiniteDecimal | None = None
    limit: FiniteDecimal | None = None

    @property
    def is_above_limit(self) -> bool:
        return self.spread is not None and self.limit is not None and self.spread > self.limit


class GapReading(BaseModel):
    """Gap d'ouverture d'une paire, rapporte a sa volatilite (section 12.6).

    `gap` est mesure entre la derniere cloture anterieure au debut de la
    journee logique et la premiere ouverture posterieure. `gap_in_atr` reste
    `None` quand l'ATR n'est pas calculable : un gap sans echelle ne se juge
    pas, il se signale.
    """

    model_config = _FROZEN

    pair: Pair
    gap: FiniteDecimal | None = None
    gap_in_atr: FiniteDecimal | None = None
    reason: str | None = None

    def exceeds(self, threshold: Decimal) -> bool:
        return self.gap_in_atr is not None and self.gap_in_atr > threshold


class PreOpenReport(BaseModel):
    """Compte rendu du pre-open de Londres (section 12.6).

    `entries_allowed` est fixe a `False` et n'est pas configurable :
    ROUTINE-008 interdit toute entree entre 08h00 et 09h00, « le premier
    mouvement de l'open est un piege ».
    """

    model_config = _FROZEN

    at: UtcDatetime
    trading_date: date
    entries_allowed: bool = False
    spreads: tuple[PairSpreadReading, ...] = ()
    wide_spreads: tuple[Pair, ...] = ()
    gaps: tuple[GapReading, ...] = ()
    wide_gaps: tuple[Pair, ...] = ()
    pairs_with_plan: tuple[Pair, ...] = ()
    pairs_without_plan: tuple[Pair, ...] = ()
    pairs_with_levels: tuple[Pair, ...] = ()
    pairs_without_levels: tuple[Pair, ...] = ()
    pending_orders: int = Field(default=0, ge=0)
    open_positions: int = Field(default=0, ge=0)
    reserved_risk_pct: FiniteDecimal = Decimal(0)
    degraded_sources: tuple[str, ...] = ()


class EntryLockReport(BaseModel):
    """Compte rendu de l'entry lock (section 12.13).

    Le verrou lui-meme n'est pas pose ici : le calendrier le calcule, le Risk
    Engine et le Gateway le font respecter. Ce jalon **constate** et rend
    visible ce qui reste ouvert a l'approche du flat.
    """

    model_config = _FROZEN

    at: UtcDatetime
    trading_date: date
    entry_lock_at: UtcDatetime
    flat_deadline: UtcDatetime
    locked: bool
    open_positions: int = Field(default=0, ge=0)
    pending_orders: int = Field(default=0, ge=0)
    friday_regime: bool = False


class TimeStopOutcome(BaseModel):
    """Verdict de time stop pour une position (section 14.2)."""

    model_config = _FROZEN

    position_id: UUID
    pair: Pair
    verdict: TimeStopVerdict
    deadline: UtcDatetime
    detail: str = ""


class TimeStopReviewReport(BaseModel):
    """Revue des echeances intraday (section 14.2)."""

    model_config = _FROZEN

    at: UtcDatetime
    reviewed: tuple[TimeStopOutcome, ...] = ()

    @property
    def to_close(self) -> tuple[TimeStopOutcome, ...]:
        return tuple(o for o in self.reviewed if o.verdict is not TimeStopVerdict.KEEP)


class JournalReport(BaseModel):
    """Compte rendu du journal de 22h45 (section 12.15)."""

    model_config = _FROZEN

    at: UtcDatetime
    trading_date: date
    trades_today: int = Field(default=0, ge=0)
    wins_today: int = Field(default=0, ge=0)
    losses_today: int = Field(default=0, ge=0)
    open_positions: int = Field(default=0, ge=0)
    no_trade_decisions: int = Field(default=0, ge=0)
    lock_state: str = ""
    plan_review: DailyPlanReview | None = None
    day_closed: bool = False
    degraded_sources: tuple[str, ...] = ()


class HealthProbe(Protocol):
    """Sonde de dependance : rend un etat, ne leve jamais volontairement."""

    async def __call__(self) -> HealthState: ...


class SpreadReadPort(Protocol):
    """Lecture du spread courant d'une paire. `None` = non mesurable."""

    async def current_spread(self, pair: Pair) -> Decimal | None: ...


class TradingDayStore(Protocol):
    """Persistance de la journee de trading.

    Sous-ensemble strict de `infrastructure.routine.TradingDayRepository` :
    les jalons n'ont besoin que de lire et d'ecrire la journee courante, et
    un port plus large leur donnerait des pouvoirs sans usage.
    """

    async def save(self, day: TradingDay) -> None: ...

    async def get(self, trading_date: date) -> TradingDay | None: ...


class NoTradeStore(Protocol):
    """Lecture des refus journalises du jour (ROUTINE-031)."""

    async def list_for_day(self, trading_day_id: UUID) -> list[NoTradeDecision]: ...


class RoutineJobsConfig(BaseModel):
    """Reglages des travaux de jalon. Aucun ne vient d'un document metier."""

    model_config = _FROZEN

    #: Paires suivies par les verifications de pre-open et de spread.
    pairs: tuple[Pair, ...] = ()
    #: Au-dela de ce multiple de la reference, un mouvement nocturne est
    #: « exceptionnel » au sens de la section 12.4. Valeur a calibrer : le
    #: document impose le mecanisme, pas le seuil.
    exceptional_move_ratio: Decimal = Field(default=Decimal("2.0"), gt=0)
    #: Duree maximale entre le reset theorique et son execution reelle.
    max_reset_delay: timedelta = timedelta(hours=2)
    #: Au-dela de ce multiple de l'ATR H1, le gap d'ouverture est signale au
    #: pre-open. Seuil a calibrer : le document impose de verifier le gap,
    #: pas la valeur a partir de laquelle il gene.
    max_gap_atr: Decimal = Field(default=Decimal("1.0"), gt=0)
    #: Bougies H1 relues pour mesurer le gap et son echelle de volatilite.
    gap_lookback_candles: int = Field(default=48, ge=2)
    #: Periode de l'ATR de reference. Alignee sur la valeur du moteur
    #: technique : deux periodes concurrentes donneraient deux verdicts.
    gap_atr_period: int = Field(default=14, ge=1)


class RoutineJobs:
    """Travaux deterministes attaches aux jalons de la journee.

    Toutes les dependances sont optionnelles a la construction : une sonde
    absente donne `SKIPPED`, ce qui bloque la journee sans affirmer
    d'incoherence. Un environnement incomplet ne doit jamais pouvoir produire
    une journee `OPEN` mensongere.
    """

    def __init__(
        self,
        risk: RiskService,
        calendar: TradingCalendarService,
        days: TradingDayStore,
        *,
        config: RoutineJobsConfig | None = None,
        executions: ExecutionRepository | None = None,
        reconciliation: ReconciliationService | None = None,
        broker: BrokerReadPort | None = None,
        market_feed: HealthProbe | None = None,
        macro_feed: HealthProbe | None = None,
        spreads: SpreadReadPort | None = None,
        candles: CandleReadPort | None = None,
        no_trades: NoTradeStore | None = None,
    ) -> None:
        self._risk = risk
        self._calendar = calendar
        self._days = days
        self._config = config or RoutineJobsConfig()
        self._executions = executions
        self._reconciliation = reconciliation
        self._broker = broker
        self._market_feed = market_feed
        self._macro_feed = macro_feed
        self._spreads = spreads
        self._candles = candles
        self._no_trades = no_trades

    async def trading_day(self, trading_date: date) -> TradingDay | None:
        """Journee de trading persistee, telle que le reset l'a laissee."""
        return await self._days.get(trading_date)

    # ------------------------------------------------------------ 23h00

    async def reset_checks(self, *, now: datetime) -> ResetCheckReport:
        """Reset de 23h00 (section 12.3).

        Ordre voulu : l'etat du Risk Engine d'abord, parce que tout le reste
        s'y compare, puis les dependances externes, puis le flat — la seule
        verification qui, en echouant, engage le kill switch (ROUTINE-022).
        """
        trading_date = self._calendar.trading_day_id(now)
        state = await self._risk.current_state(now=now)
        account = await self._read_account()

        checks: list[RoutineCheckReport] = [
            self._check_schedule(now, trading_date),
            self._check_risk_reset(state, trading_date),
            self._check_equity(state, account),
            self._check_broker(account),
            await self._check_probe(ResetCheck.MARKET_FEED, self._market_feed, "flux de marche"),
            await self._check_probe(ResetCheck.MACRO_FEED, self._macro_feed, "flux macro"),
            await self._check_spread(),
            self._check_kill_switch(state),
            await self._check_flat(state, at=now, trading_date=trading_date),
        ]

        flat_violated = any(
            check.check is ResetCheck.FLAT and check.outcome is CheckOutcome.INCOHERENT
            for check in checks
        )
        if flat_violated:
            # « A 23h00 : open_positions == 0. Sinon FLAT_VIOLATION,
            # KILL_SWITCH » (plan section 11.8, ROUTINE-022).
            await self._risk.set_kill_switch(
                engaged=True,
                reason="FLAT_VIOLATION : positions survivantes au reset",
                now=now,
            )

        anomalies = tuple(check for check in checks if check.blocks_trading)
        status = TradingDayStatus.NO_TRADE_DEFAULT if anomalies else TradingDayStatus.OPEN
        blocked = (
            ", ".join(f"{check.check.value}:{check.detail}" for check in anomalies)
            if anomalies
            else None
        )

        day, created = await self._upsert_day(
            trading_date=trading_date,
            status=status,
            blocked_reason=blocked,
            risk_state_id=state.id,
        )
        if anomalies:
            _logger.warning(
                "journee ouverte en NO_TRADE_DEFAULT",
                trading_date=trading_date.isoformat(),
                anomalies=[check.check.value for check in anomalies],
            )
        else:
            _logger.info("reset de journee conforme", trading_date=trading_date.isoformat())

        return ResetCheckReport(
            at=now,
            trading_date=trading_date,
            checks=tuple(checks),
            status=day.status,
            blocked_reason=day.blocked_reason,
            kill_switch_engaged=flat_violated or state.kill_switch_engaged,
            trading_day_id=day.id,
            trading_day_created=created,
        )

    def _check_schedule(self, now: datetime, trading_date: date) -> RoutineCheckReport:
        """Le reset a-t-il eu lieu a l'heure ?

        Un reset tardif — redemarrage du VPS en pleine journee — n'a verifie
        ni le flat de la veille ni la sante des flux au bon moment. La nuit
        n'est alors pas verifiee, et la journee ne peut pas s'en prevaloir.
        """
        start, _end = self._calendar.trading_day_bounds(trading_date)
        delay = now - start
        observed = {
            "reset_prevu": start.isoformat(),
            "retard_secondes": f"{delay.total_seconds():.0f}",
        }
        if delay > self._config.max_reset_delay:
            return _unavailable(
                ResetCheck.SCHEDULE,
                f"reset tardif de {delay.total_seconds() / 3600:.1f} h : nuit non verifiee",
                observed,
            )
        return _ok(ResetCheck.SCHEDULE, "reset a l'heure", observed)

    def _check_risk_reset(self, state: RiskState, trading_date: date) -> RoutineCheckReport:
        """Le Risk Engine a bascule sur la bonne journee logique (RISK-028)."""
        observed = {
            "business_date": state.business_date.isoformat(),
            "trading_date": trading_date.isoformat(),
            "lock_state": state.lock_state.value,
        }
        if state.business_date != trading_date:
            return RoutineCheckReport(
                check=ResetCheck.RISK_RESET,
                outcome=CheckOutcome.INCOHERENT,
                detail=(
                    f"le Risk Engine est sur {state.business_date.isoformat()}, "
                    f"le calendrier sur {trading_date.isoformat()}"
                ),
                observed=observed,
            )
        return _ok(ResetCheck.RISK_RESET, "compteurs remis a zero", observed)

    def _check_equity(self, state: RiskState, account: BrokerAccount | None) -> RoutineCheckReport:
        """Recalcul de l'equity de reference (section 12.3).

        L'equity de reference du Risk Engine vient de la configuration tant
        qu'aucun connecteur broker n'est branche (backlog P4-001) : ici on la
        **compare** a celle du compte, on ne la remplace pas. Un ecart n'est
        pas corrige automatiquement — choisir quel cote a raison serait une
        decision metier.
        """
        if account is None:
            return _skipped(ResetCheck.EQUITY, "aucun compte broker lisible")
        equity = account.equity
        observed = {
            "broker": f"{equity.amount} {equity.currency}",
            "reference": f"{state.reference_equity.amount} {state.reference_equity.currency}",
        }
        if equity.currency != state.reference_equity.currency:
            return RoutineCheckReport(
                check=ResetCheck.EQUITY,
                outcome=CheckOutcome.INCOHERENT,
                detail="devise de compte differente de la devise de reference",
                observed=observed,
            )
        if equity.amount != state.reference_equity.amount:
            return RoutineCheckReport(
                check=ResetCheck.EQUITY,
                outcome=CheckOutcome.INCOHERENT,
                detail="equity broker differente de l'equity de reference du Risk Engine",
                observed=observed,
            )
        return _ok(ResetCheck.EQUITY, "equity de reference confirmee", observed)

    def _check_broker(self, account: BrokerAccount | None) -> RoutineCheckReport:
        if self._broker is None:
            return _skipped(ResetCheck.BROKER, "aucun acces broker configure")
        if account is None:
            return _unavailable(ResetCheck.BROKER, "compte broker injoignable")
        return _ok(ResetCheck.BROKER, "broker joignable")

    async def _check_probe(
        self, check: ResetCheck, probe: HealthProbe | None, label: str
    ) -> RoutineCheckReport:
        if probe is None:
            return _skipped(check, f"aucune sonde {label} configuree")
        state = await probe()
        if state is HealthState.UP:
            return _ok(check, f"{label} disponible")
        return _unavailable(check, f"{label} {state.value}")

    async def _check_spread(self) -> RoutineCheckReport:
        """Sante du **flux** de spread, pas etroitesse du spread.

        A 23h00 le spread est mecaniquement large : c'est l'heure du
        rollover. Refuser la journee sur cette base la refuserait toutes les
        nuits. Ce qui se verifie ici est donc la mesurabilite ; le refus d'un
        spread trop large a l'entree appartient au Risk Engine (RISK-016).
        """
        if self._spreads is None:
            return _skipped(ResetCheck.SPREAD, "aucune source de spread configuree")
        if not self._config.pairs:
            return _skipped(ResetCheck.SPREAD, "aucune paire suivie configuree")
        readings = [await self._read_spread(pair) for pair in self._config.pairs]
        unmeasured = [str(r.pair) for r in readings if r.spread is None]
        observed = {
            str(r.pair): str(r.spread) if r.spread is not None else "non mesurable"
            for r in readings
        }
        if unmeasured:
            return _unavailable(
                ResetCheck.SPREAD,
                f"spread non mesurable sur {', '.join(sorted(unmeasured))}",
                observed,
            )
        return _ok(ResetCheck.SPREAD, f"{len(readings)} spread(s) mesures", observed)

    def _check_kill_switch(self, state: RiskState) -> RoutineCheckReport:
        """Kill switch herite : constate, jamais leve automatiquement (RISK-021)."""
        if state.kill_switch_engaged:
            return _unavailable(
                ResetCheck.KILL_SWITCH,
                f"kill switch actif : {state.lock_reason or 'motif non enregistre'}",
                {"lock_state": state.lock_state.value},
            )
        return _ok(ResetCheck.KILL_SWITCH, "kill switch inactif")

    async def _check_flat(
        self, state: RiskState, *, at: datetime, trading_date: date
    ) -> RoutineCheckReport:
        """Verification du flat de la veille (plan section 11.8, ROUTINE-022).

        Le kill switch et les positions ouvertes traversent le reset : juste
        apres la bascule, `open_positions` compte donc encore ce que la nuit
        a laisse. Une position survivante est une violation du flat, pas une
        situation a rattraper.

        La journee verifiee est **celle qui vient de finir**, obtenue par
        `previous_trading_day` et non par soustraction d'un jour : au reset du
        lundi 23h00, la veille de trading est vendredi, et interroger l'echeance
        d'un dimanche ne verifierait rien. `state.business_date` ne conviendrait
        pas non plus — `current_state` a deja bascule, il designe donc la
        journee qui commence.
        """
        local = None
        if self._executions is not None:
            local = len(await self._executions.list_open_positions())
        observed = {"risk_engine": str(state.open_positions)}
        if local is not None:
            observed["depot_execution"] = str(local)
        # Le maximum des deux comptages, et non le seul compteur du Risk
        # Engine : leur divergence est precisement l'un des cas que le flat
        # doit attraper.
        violation = check_flat_compliance(
            at=at,
            trading_date=previous_trading_day(trading_date, config=self._calendar.config),
            open_positions=max(state.open_positions, local or 0),
            calendar=self._calendar.config,
        )
        if violation is not None:
            return RoutineCheckReport(
                check=ResetCheck.FLAT,
                outcome=CheckOutcome.INCOHERENT,
                detail=f"{violation} : position(s) survivante(s) au reset",
                observed=observed,
            )
        if local is None:
            return _ok(
                ResetCheck.FLAT,
                "aucune position au compteur du Risk Engine (depot non verifie)",
                observed,
            )
        return _ok(ResetCheck.FLAT, "flat de la veille confirme", observed)

    async def _upsert_day(
        self,
        *,
        trading_date: date,
        status: TradingDayStatus,
        blocked_reason: str | None,
        risk_state_id: UUID,
    ) -> tuple[TradingDay, bool]:
        """Cree la journee, ou degrade celle qui existe deja.

        Une journee ne **redevient jamais** tradable : un second reset qui ne
        verrait plus l'anomalie ne l'efface pas, il l'ignore. `OPEN` ne peut
        donc que descendre vers `NO_TRADE_DEFAULT`.
        """
        start, end = self._calendar.trading_day_bounds(trading_date)
        existing = await self._days.get(trading_date)
        if existing is None:
            day = TradingDay(
                source=SOURCE,
                trading_date=trading_date,
                starts_at_utc=start,
                ends_at_utc=end,
                status=status,
                routine_version=ROUTINE_VERSION,
                risk_state_id=risk_state_id,
                blocked_reason=blocked_reason,
            )
            await self._days.save(day)
            return (day, True)

        if status is TradingDayStatus.OPEN or existing.status is not TradingDayStatus.OPEN:
            return (existing, False)

        data = existing.model_dump()
        data.update(
            {
                "status": status,
                "blocked_reason": blocked_reason,
                "version": existing.version + 1,
            }
        )
        degraded = TradingDay.model_validate(data)
        await self._days.save(degraded)
        return (degraded, False)

    # ------------------------------------------------------------ 01h-07h

    async def asia_sentinel(
        self,
        *,
        now: datetime,
        events: Sequence[ScheduledEvent] = (),
        observations: Sequence[AsiaObservation] = (),
    ) -> AsiaSentinelReport:
        """Sentinelle asiatique (section 12.4).

        Le Watcher surveille JPY, AUD, NZD et CNH en continu ; ce travail
        decide, **sans LLM**, lesquelles de ses observations justifient un
        reveil. La liste des motifs est fermee : tout ce qui n'y figure pas
        alimente le brief et ne reveille personne.

        Une observation dont l'amplitude n'est pas mesurable ne compte pas
        comme « rien ne s'est passe » : elle est rendue dans `unevaluable`,
        selon la meme discipline que le Watcher, ou `Unevaluable` n'est pas
        `None`.
        """
        reasons: list[AsiaWakeReason] = []
        seen: list[str] = []
        for event in events:
            if event.currency.upper() not in ASIA_WATCHED_CURRENCIES:
                continue
            seen.append(f"{event.currency.upper()}:{event.category}")
            reason = _ASIA_EVENT_REASONS.get(event.category.upper())
            if reason is not None:
                reasons.append(reason)

        unevaluable: list[str] = []
        moves: dict[str, Decimal] = {}
        notes: list[str] = []
        for observation in observations:
            currency = observation.currency.upper()
            if observation.intervention_suspected:
                reasons.append(AsiaWakeReason.INTERVENTION)
            if observation.note:
                notes.append(f"{currency}: {observation.note}")
            if observation.move is not None:
                moves[currency] = observation.move
            ratio = observation.move_ratio()
            if ratio is None:
                unevaluable.append(currency)
                continue
            if ratio >= self._config.exceptional_move_ratio:
                reasons.append(AsiaWakeReason.EXCEPTIONAL_MOVE)

        report = AsiaSentinelReport(
            at=now,
            events_seen=tuple(dict.fromkeys(seen)),
            wake_reasons=tuple(dict.fromkeys(reasons)),
            unevaluable=tuple(dict.fromkeys(unevaluable)),
            moves=moves,
            notes=tuple(notes),
        )
        if report.unevaluable:
            _logger.warning(
                "mouvements nocturnes non evaluables",
                currencies=list(report.unevaluable),
            )
        if report.should_wake_hermes:
            _logger.info(
                "sentinelle asiatique : reveil justifie",
                reasons=[reason.value for reason in report.wake_reasons],
            )
        return report

    # ------------------------------------------------------------ 08h-09h

    async def london_preopen(
        self,
        *,
        now: datetime,
        pairs_with_plan: Sequence[Pair] = (),
        pairs_with_levels: Sequence[Pair] = (),
    ) -> PreOpenReport:
        """Pre-open de Londres (section 12.6) : **aucune entree**.

        Ce jalon n'autorise rien. Il verifie ce qui doit etre pret avant
        09h00 — spreads, plans, niveaux — et rend visible le risque deja
        reserve. Les paires sans plan conditionnel ne sont pas « a eviter » :
        elles sont simplement hors discipline pour la journee (ROUTINE-007).
        """
        trading_date = self._calendar.trading_day_id(now)
        degraded: list[str] = []

        readings: tuple[PairSpreadReading, ...] = ()
        if self._spreads is None:
            degraded.append("spread")
        elif not self._config.pairs:
            degraded.append("pairs")
        else:
            readings = tuple([await self._read_spread(pair) for pair in self._config.pairs])

        gaps: tuple[GapReading, ...] = ()
        if self._candles is None:
            degraded.append("gap")
        elif self._config.pairs:
            gaps = tuple(
                [
                    await self._read_gap(pair, now=now, trading_date=trading_date)
                    for pair in self._config.pairs
                ]
            )
            if any(reading.gap_in_atr is None for reading in gaps):
                degraded.append("gap")

        planned = tuple(dict.fromkeys(pairs_with_plan))
        levelled = tuple(dict.fromkeys(pairs_with_levels))
        if not planned:
            degraded.append("conditional_plans")
        if not levelled:
            degraded.append("intraday_map")

        pending = 0
        positions = 0
        if self._executions is None:
            degraded.append("executions")
        else:
            pending = len(
                [
                    order
                    for order in await self._executions.list_orders(active_only=True)
                    if not order.status.is_terminal
                ]
            )
            positions = len(await self._executions.list_open_positions())

        state = await self._risk.current_state(now=now)
        reserved_pct = (
            state.daily_risk_reserved.amount / state.reference_equity.amount * Decimal(100)
            if state.reference_equity.amount > 0
            else Decimal(0)
        )

        report = PreOpenReport(
            at=now,
            trading_date=trading_date,
            spreads=readings,
            wide_spreads=tuple(r.pair for r in readings if r.is_above_limit),
            gaps=gaps,
            wide_gaps=tuple(g.pair for g in gaps if g.exceeds(self._config.max_gap_atr)),
            pairs_with_plan=planned,
            pairs_without_plan=tuple(p for p in self._config.pairs if p not in set(planned)),
            pairs_with_levels=levelled,
            pairs_without_levels=tuple(p for p in self._config.pairs if p not in set(levelled)),
            pending_orders=pending,
            open_positions=positions,
            reserved_risk_pct=reserved_pct,
            degraded_sources=tuple(dict.fromkeys(degraded)),
        )
        _logger.info(
            "pre-open verifie",
            trading_date=trading_date.isoformat(),
            wide_spreads=[str(pair) for pair in report.wide_spreads],
            wide_gaps=[str(pair) for pair in report.wide_gaps],
            degraded=list(report.degraded_sources),
        )
        return report

    # ------------------------------------------------------------ 21h30

    async def entry_lock(self, *, now: datetime) -> EntryLockReport:
        """Entry lock (section 12.13) : `NEW_ENTRIES_CLOSED`.

        Le verrou n'est pas pose ici. Il est calcule par le calendrier et
        applique par le Risk Engine et le Gateway — deux couches
        independantes, comme partout ailleurs dans le depot. Ce jalon
        constate l'heure et compte ce qui reste ouvert avant le flat.
        """
        trading_date = self._calendar.trading_day_id(now)
        lock_at = self._calendar.entry_lock(trading_date)
        flat_at = self._calendar.flat_deadline(trading_date)

        positions = 0
        pending = 0
        if self._executions is not None:
            positions = len(await self._executions.list_open_positions())
            pending = len(
                [
                    order
                    for order in await self._executions.list_orders(active_only=True)
                    if not order.status.is_terminal
                ]
            )

        report = EntryLockReport(
            at=now,
            trading_date=trading_date,
            entry_lock_at=lock_at,
            flat_deadline=flat_at,
            locked=now >= lock_at,
            open_positions=positions,
            pending_orders=pending,
            friday_regime=self._calendar.is_friday_rule_active(now),
        )
        _logger.info(
            "entry lock",
            trading_date=trading_date.isoformat(),
            locked=report.locked,
            open_positions=positions,
            pending_orders=pending,
        )
        return report

    async def time_stop_review(
        self,
        *,
        now: datetime,
        still_valid: Mapping[UUID, bool] | None = None,
    ) -> TimeStopReviewReport:
        """Revue des time stops (section 14.2).

        Une position dont la these n'est plus soutenue **se ferme** : c'est
        le defaut du document. `still_valid` porte la reponse d'Hermes,
        position par position ; une position absente de la table n'a pas de
        these confirmee, et l'absence de confirmation n'est pas une
        confirmation.

        La decision de fermer reste appliquee par le pipeline habituel
        (Risk Engine puis Gateway) : ce travail rend des verdicts, il
        n'ecrit pas chez le broker.
        """
        answers = dict(still_valid or {})
        outcomes: list[TimeStopOutcome] = []
        for position in await self._open_positions():
            policy = build_time_stop_policy(position, calendar=self._calendar)
            if policy is None:
                _logger.warning(
                    "time stop incalculable : position sans ouverture datee",
                    position_id=str(position.id),
                )
                continue
            verdict = review_time_stop(policy, at=now, still_valid=answers.get(position.id))
            outcomes.append(
                TimeStopOutcome(
                    position_id=position.id,
                    pair=position.pair,
                    verdict=verdict,
                    deadline=policy.effective_deadline,
                    detail=(
                        "these confirmee par Hermes"
                        if answers.get(position.id) is True
                        else "aucune these confirmee"
                    ),
                )
            )
        report = TimeStopReviewReport(at=now, reviewed=tuple(outcomes))
        _logger.info(
            "revue des time stops",
            reviewed=len(outcomes),
            to_close=len([o for o in outcomes if o.verdict is not TimeStopVerdict.KEEP]),
        )
        return report

    # ------------------------------------------------------------ 22h45

    async def journal(
        self,
        *,
        now: datetime,
        plan_review: DailyPlanReview | None = None,
        close_day: bool = True,
    ) -> JournalReport:
        """Journal de fin de journee (section 12.15).

        Le journal assemble ce qui est mesurable : trades, refus, compteurs
        du Risk Engine. La comparaison « brief contre realite » est fournie
        par Hermes (`plan_review`) parce qu'elle demande un jugement ; en son
        absence, elle est signalee comme source degradee et non fabriquee.
        """
        trading_date = self._calendar.trading_day_id(now)
        state = await self._risk.current_state(now=now)
        day = await self._days.get(trading_date)
        degraded: list[str] = []

        refusals = 0
        if self._no_trades is None or day is None:
            degraded.append("no_trade_decisions")
        else:
            refusals = len(await self._no_trades.list_for_day(day.id))
        if plan_review is None:
            degraded.append("daily_plan_review")

        closed = False
        if close_day:
            closed = await self._close_day(trading_date, at=now)

        report = JournalReport(
            at=now,
            trading_date=trading_date,
            trades_today=state.new_trades_today,
            wins_today=state.closed_wins_today,
            losses_today=state.closed_losses_today,
            open_positions=state.open_positions,
            no_trade_decisions=refusals,
            lock_state=state.lock_state.value,
            plan_review=plan_review,
            day_closed=closed,
            degraded_sources=tuple(dict.fromkeys(degraded)),
        )
        _logger.info(
            "journal de journee",
            trading_date=trading_date.isoformat(),
            trades=state.new_trades_today,
            refusals=refusals,
            lock_state=state.lock_state.value,
            degraded=list(report.degraded_sources),
        )
        return report

    async def _close_day(self, trading_date: date, *, at: datetime) -> bool:
        """Clot la journee, sauf si elle a deja ete close ou a echoue."""
        day = await self._days.get(trading_date)
        if day is None or day.status in {TradingDayStatus.CLOSED, TradingDayStatus.FAILED}:
            return False
        data = day.model_dump()
        data.update(
            {
                "status": TradingDayStatus.CLOSED,
                "closed_at": at,
                "version": day.version + 1,
            }
        )
        await self._days.save(TradingDay.model_validate(data))
        return True

    # ------------------------------------------------------------ vendredi

    async def weekly_review(
        self,
        *,
        now: datetime,
        session_statistics: Sequence[SegmentStatistics] = (),
        pair_statistics: Sequence[SegmentStatistics] = (),
        setup_statistics: Sequence[SegmentStatistics] = (),
        weekday_statistics: Sequence[SegmentStatistics] = (),
        background_biases: Mapping[str, str] | None = None,
        incidents: Sequence[str] = (),
        lessons: Sequence[str] = (),
    ) -> WeeklyReview | None:
        """Revue hebdomadaire du vendredi apres flat (sections 12.16 et 17.5).

        Elle **assemble** : les statistiques viennent du moteur d'experience,
        le biais de fond de la revue fondamentale. Aucune decision durable
        n'est prise ici — `approved_by` reste `None` tant qu'une validation
        explicite n'a pas eu lieu (section 17.6), et `decisions` reste vide :
        couper une session ou une paire est un choix, pas un calcul.

        Rend `None` quand la semaine n'a produit aucune statistique : une
        revue vide donnerait l'illusion d'avoir regarde.
        """
        if not any((session_statistics, pair_statistics, setup_statistics, weekday_statistics)):
            _logger.warning("revue hebdomadaire sans statistique : aucune revue produite")
            return None

        trading_date = self._calendar.trading_day_id(now)
        week_start = trading_date - timedelta(days=trading_date.weekday())
        review = WeeklyReview(
            source=SOURCE,
            week_start=week_start,
            week_end=trading_date,
            background_biases=dict(background_biases or {}),
            session_statistics=tuple(session_statistics),
            pair_statistics=tuple(pair_statistics),
            setup_statistics=tuple(setup_statistics),
            weekday_statistics=tuple(weekday_statistics),
            incidents=tuple(incidents),
            lessons=tuple(lessons),
            generated_at=now,
        )
        _logger.info(
            "revue hebdomadaire assemblee",
            week_start=week_start.isoformat(),
            week_end=trading_date.isoformat(),
            segments=len(review.session_statistics) + len(review.pair_statistics),
        )
        return review

    # ------------------------------------------------------------ interne

    async def _open_positions(self) -> list[Position]:
        if self._executions is None:
            return []
        return [
            position
            for position in await self._executions.list_open_positions()
            if position.state is PositionState.OPEN
        ]

    async def _read_account(self) -> BrokerAccount | None:
        if self._broker is None:
            return None
        try:
            return await self._broker.get_account()
        except Exception as exc:  # noqa: BLE001 - un reset ne propage pas
            _logger.error("compte broker illisible", error_type=type(exc).__name__)
            return None

    async def _read_spread(self, pair: Pair) -> PairSpreadReading:
        limit = self._risk.config.spread_limit_for(str(pair))
        spread: Decimal | None = None
        if self._spreads is not None:
            try:
                spread = await self._spreads.current_spread(pair)
            except Exception as exc:  # noqa: BLE001 - une mesure absente reste absente
                _logger.error("spread illisible", pair=str(pair), error_type=type(exc).__name__)
        return PairSpreadReading(pair=pair, spread=spread, limit=limit)

    async def _read_gap(self, pair: Pair, *, now: datetime, trading_date: date) -> GapReading:
        """Gap d'ouverture de la journee logique, en multiples d'ATR H1.

        La coupure est la borne de la journee de trading, pas minuit : le gap
        du lundi se mesure alors depuis la derniere cloture du vendredi, ce
        qui est exactement le gap que le pre-open doit voir.

        Le calcul passe par `prepare_series`, donc par la barriere anti
        look-ahead : seules les bougies cloturees avant `now` entrent dans la
        mesure. Toute impossibilite rend un motif, jamais une valeur.
        """
        if self._candles is None:
            return GapReading(pair=pair, reason="aucune source de bougies")
        try:
            candles = await self._candles.fetch_latest(
                pair,
                Timeframe.H1,
                as_of=now,
                limit=self._config.gap_lookback_candles,
            )
            series = prepare_series(candles, pair=pair, timeframe=Timeframe.H1, as_of=now)
        except Exception as exc:  # noqa: BLE001 - une serie illisible reste absente
            _logger.error("gap illisible", pair=str(pair), error_type=type(exc).__name__)
            return GapReading(pair=pair, reason=type(exc).__name__)

        start, _end = self._calendar.trading_day_bounds(trading_date)
        before = [candle for candle in series if candle.close_time <= start]
        after = [candle for candle in series if candle.open_time >= start]
        if not before or not after:
            return GapReading(pair=pair, reason="serie a cheval sur le reset incomplete")

        gap = abs(after[0].open.value - before[-1].close.value)
        values = atr(
            [candle.high.value for candle in series],
            [candle.low.value for candle in series],
            [candle.close.value for candle in series],
            self._config.gap_atr_period,
        )
        reference = next((value for value in reversed(values) if value is not None), None)
        if reference is None or reference <= 0:
            return GapReading(pair=pair, gap=gap, reason="ATR H1 non calculable")
        return GapReading(pair=pair, gap=gap, gap_in_atr=gap / reference)


def build_asia_summary(
    reports: Sequence[AsiaSentinelReport],
    *,
    trading_day_id: UUID,
    trading_date: date,
    observed_from: datetime,
    observed_to: datetime,
    ranges_by_pair: Mapping[str, str] | None = None,
    overnight_zone_ids: Sequence[UUID] = (),
    correlation_id: UUID | None = None,
) -> AsiaSessionSummary:
    """Agrege les tours de sentinelle en un recap pour le brief (section 7.3).

    « Tout mouvement alimente le brief » : les tours sont fusionnes en
    conservant le **dernier** mouvement observe par devise et l'union des
    evenements. Les devises inevaluables deviennent des anomalies nommees,
    parce qu'un trou dans la surveillance nocturne est une information.
    """
    moves: dict[str, Decimal] = {}
    events: list[str] = []
    anomalies: list[str] = []
    notes: list[str] = []
    for report in reports:
        moves.update(report.moves)
        events.extend(report.events_seen)
        anomalies.extend(f"mouvement non evaluable : {code}" for code in report.unevaluable)
        notes.extend(report.notes)
        if report.wake_reasons:
            events.extend(f"WAKE:{reason.value}" for reason in report.wake_reasons)

    return AsiaSessionSummary(
        source=SOURCE,
        correlation_id=correlation_id,
        trading_day_id=trading_day_id,
        trading_date=trading_date,
        observed_from=observed_from,
        observed_to=observed_to,
        currency_moves=moves,
        events_seen=tuple(dict.fromkeys(events)),
        ranges_by_pair=dict(ranges_by_pair or {}),
        overnight_zone_ids=tuple(overnight_zone_ids),
        anomalies=tuple(dict.fromkeys(anomalies)),
        narrative=" | ".join(notes),
    )


def _ok(
    check: ResetCheck, detail: str, observed: dict[str, str] | None = None
) -> RoutineCheckReport:
    return RoutineCheckReport(
        check=check, outcome=CheckOutcome.OK, detail=detail, observed=observed or {}
    )


def _unavailable(
    check: ResetCheck, detail: str, observed: dict[str, str] | None = None
) -> RoutineCheckReport:
    return RoutineCheckReport(
        check=check, outcome=CheckOutcome.UNAVAILABLE, detail=detail, observed=observed or {}
    )


def _skipped(check: ResetCheck, detail: str) -> RoutineCheckReport:
    return RoutineCheckReport(check=check, outcome=CheckOutcome.SKIPPED, detail=detail)


__all__ = [
    "ASIA_WATCHED_CURRENCIES",
    "AsiaObservation",
    "AsiaSentinelReport",
    "AsiaWakeReason",
    "EntryLockReport",
    "GapReading",
    "HealthProbe",
    "JournalReport",
    "NoTradeStore",
    "PairSpreadReading",
    "PreOpenReport",
    "ResetCheck",
    "ResetCheckReport",
    "RoutineCheckReport",
    "RoutineJobs",
    "RoutineJobsConfig",
    "SpreadReadPort",
    "TimeStopOutcome",
    "TimeStopReviewReport",
    "TradingDayStore",
    "build_asia_summary",
]
