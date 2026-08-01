"""Contrats de la journee de trading et de sa routine (plan section 4.10).

Source metier : `docs/strategie/routine_quotidienne_daytrading.md`.

Deux principes gouvernent ce module :

- **la journee est un objet**, pas une date implicite. `TradingDay` porte ses
  bornes UTC, son statut et sa version de routine, ce qui permet de rejouer
  une journee des mois plus tard en sachant exactement quelles regles
  s'appliquaient ;
- **un refus se persiste**. `NoTradeDecision` existe parce que « un bon refus
  est une victoire a journaliser » : sans lui, une journee sans opportunite
  et une journee ou le systeme s'est bloque lui-meme sont indiscernables.

Le Morning Brief est le contexte obligatoire de la journee : toute entree
posterieure a 08h00 doit citer son identifiant, celui de son entree de
watchlist et celui de son plan conditionnel (section 7.8).
"""

from datetime import date, datetime
from decimal import Decimal
from typing import Self
from uuid import UUID, uuid4

from pydantic import BaseModel, ConfigDict, Field, model_validator

from domain.enums import (
    DriverType,
    NoTradeReason,
    RegulatorState,
    RoutineState,
    TradingDayStatus,
    TradingPhase,
    TradingSession,
    WatchlistEntryStatus,
    WeeklyDecision,
)
from domain.models.common import (
    SCHEMA_VERSION,
    Confidence,
    CurrencyCode,
    DomainEntity,
    FiniteDecimal,
    Pair,
    Price,
    Score,
    SemVer,
    UtcDatetime,
)

_FROZEN = ConfigDict(extra="forbid", frozen=True)

#: Bornes de la watchlist (section 4.6) : « un grand trader ne regarde pas
#: 20 paires — il en choisit 4 le matin et les travaille en profondeur ».
MIN_WATCHLIST_SIZE = 3
MAX_WATCHLIST_SIZE = 6


class TradingDay(DomainEntity):
    """Journee logique 23h00 -> 22h59:59 Paris (plan section 4.3).

    `trading_date` est l'identifiant metier : unique, c'est la cle que
    portent les compteurs de risque, les statistiques et le journal.
    """

    trading_date: date
    starts_at_utc: UtcDatetime
    ends_at_utc: UtcDatetime
    status: TradingDayStatus = TradingDayStatus.OPEN
    routine_version: SemVer
    risk_state_id: UUID | None = None
    brief_id: UUID | None = None
    #: Motif d'un statut `NO_TRADE_DEFAULT` : anomalie constatee au reset.
    blocked_reason: str | None = None
    closed_at: UtcDatetime | None = None

    @model_validator(mode="after")
    def _check_bounds(self) -> Self:
        if self.starts_at_utc >= self.ends_at_utc:
            msg = "journee de trading invalide : le debut doit preceder la fin"
            raise ValueError(msg)
        return self


class DailyRoutineState(DomainEntity):
    """Avancement de la machine de routine (plan section 12.2).

    Distinct de `TradingPhase`, qui est une lecture de l'horloge : quand la
    phase dit `LONDON_PRIME` et que l'etat dit encore `BRIEF_BUILDING`, la
    journee a pris du retard et cela doit se voir.
    """

    trading_day_id: UUID
    trading_date: date
    state: RoutineState = RoutineState.CREATED
    phase: TradingPhase = TradingPhase.RESET
    entered_at: UtcDatetime
    #: Historique des etats traverses, dans l'ordre.
    history: tuple[RoutineState, ...] = ()
    failure_reason: str | None = None


class AsiaSessionSummary(DomainEntity):
    """Recap de la sentinelle asiatique, entree du brief (section 7.3).

    « La session asiatique sert surtout a construire le contexte — pas a
    accumuler les trades. »
    """

    trading_day_id: UUID
    trading_date: date
    observed_from: UtcDatetime
    observed_to: UtcDatetime
    #: Mouvement net par devise, en unites de cotation ou en points.
    currency_moves: dict[CurrencyCode, FiniteDecimal] = Field(default_factory=dict)
    events_seen: tuple[str, ...] = ()
    ranges_by_pair: dict[str, str] = Field(default_factory=dict)
    #: Zones H4 touchees pendant la nuit, par paire.
    overnight_zone_ids: tuple[UUID, ...] = ()
    anomalies: tuple[str, ...] = ()
    narrative: str = ""


class DriverOfDay(DomainEntity):
    """Le driver du jour (plan section 4.5).

    > Quelle histoire le marche est-il en train de trader aujourd'hui ?

    Hermes choisit le driver final ; le composeur assemble seulement les
    elements (section 7.4). Les contradictions sont portees explicitement :
    un driver sans contradiction listee est suspect, pas rassurant.
    """

    trading_day_id: UUID
    trading_date: date
    driver_type: DriverType
    summary: str = Field(min_length=1)
    affected_currencies: tuple[CurrencyCode, ...] = ()
    affected_pairs: tuple[Pair, ...] = ()
    supporting_evidence: tuple[str, ...] = ()
    contradicting_evidence: tuple[str, ...] = ()
    confidence: Confidence = 0.5
    valid_from: UtcDatetime
    expires_at: UtcDatetime | None = None
    #: Evenements qui obligent a rejouer le driver (publication majeure...).
    refresh_triggers: tuple[str, ...] = ()

    @model_validator(mode="after")
    def _check_validity(self) -> Self:
        if self.expires_at is not None and self.expires_at <= self.valid_from:
            msg = "driver du jour invalide : expiration avant debut de validite"
            raise ValueError(msg)
        return self


class ConditionalPlan(DomainEntity):
    """Plan « si X alors Y » prepare le matin (plan section 4.7).

    Un plan sans invalidation n'est pas un plan : il est refuse a la
    construction. C'est ce qui empeche une these de survivre a sa propre
    refutation (stratégie fondamentale section 22).
    """

    trading_day_id: UUID
    pair: Pair
    fundamental_scenario: str = Field(min_length=1)
    trigger: str = Field(min_length=1)
    expected_reaction: str = Field(min_length=1)
    technical_location: str = Field(min_length=1)
    allowed_setup_types: tuple[str, ...] = Field(min_length=1)
    invalidation: str = Field(min_length=1)
    blackout_constraints: tuple[str, ...] = ()
    valid_from: UtcDatetime
    expires_at: UtcDatetime

    @model_validator(mode="after")
    def _check_validity(self) -> Self:
        if self.expires_at <= self.valid_from:
            msg = "plan conditionnel invalide : expiration avant debut de validite"
            raise ValueError(msg)
        return self


class WatchlistEntry(BaseModel):
    """Une paire retenue pour la journee (plan section 4.6)."""

    model_config = _FROZEN

    schema_version: SemVer = SCHEMA_VERSION
    #: Identite de l'entree, citee par toute entree posterieure au brief
    #: (ROUTINE-007). Une ligne de table sans identite ne peut pas etre
    #: referencee, et c'est cette reference que le Risk Engine exige.
    entry_id: UUID = Field(default_factory=uuid4)
    pair: Pair
    rank: int = Field(ge=1, le=MAX_WATCHLIST_SIZE)
    liquidity_tier: str
    driver_alignment: str
    allowed_sessions: tuple[TradingSession, ...] = ()
    reason: str = Field(min_length=1)
    conditional_plan_id: UUID | None = None
    status: WatchlistEntryStatus = WatchlistEntryStatus.PLANNED


class DailyWatchlist(DomainEntity):
    """Watchlist verrouillee du jour (plan sections 4.6 et 7.6).

    Trois a six paires, et **elle ne change pas en journee** sauf si un
    evenement majeur change le driver. Le verrou est le point : une watchlist
    qu'on peut elargir a midi n'est plus une watchlist, c'est un prétexte.
    """

    trading_day_id: UUID
    trading_date: date
    entries: tuple[WatchlistEntry, ...]
    locked_at: UtcDatetime | None = None
    #: Justification obligatoire de toute modification apres verrouillage.
    change_reason: str | None = None
    changed_at: UtcDatetime | None = None

    @model_validator(mode="after")
    def _check_size_and_ranks(self) -> Self:
        if not MIN_WATCHLIST_SIZE <= len(self.entries) <= MAX_WATCHLIST_SIZE:
            msg = (
                f"watchlist invalide : {len(self.entries)} paires, "
                f"attendu entre {MIN_WATCHLIST_SIZE} et {MAX_WATCHLIST_SIZE}"
            )
            raise ValueError(msg)
        pairs = [str(entry.pair) for entry in self.entries]
        if len(set(pairs)) != len(pairs):
            msg = "watchlist invalide : une paire y figure deux fois"
            raise ValueError(msg)
        ranks = sorted(entry.rank for entry in self.entries)
        if ranks != list(range(1, len(self.entries) + 1)):
            msg = "watchlist invalide : les rangs doivent etre 1..n sans trou"
            raise ValueError(msg)
        if self.changed_at is not None and not self.change_reason:
            msg = "watchlist modifiee sans justification : refuse (section 7.6)"
            raise ValueError(msg)
        return self

    @property
    def is_locked(self) -> bool:
        return self.locked_at is not None

    def entry_for(self, pair: Pair) -> WatchlistEntry | None:
        return next((entry for entry in self.entries if entry.pair == pair), None)


class MorningBrief(DomainEntity):
    """Le rituel central de 07h00 (plan section 4.4, routine section 07h00).

    « C'est le moment le plus important de la journee. » Le brief est le
    contexte obligatoire de toute decision : une entree posterieure a 08h00
    qui ne le cite pas est refusee par le Risk Engine.

    Les blocs lourds (repricing, calendrier, scores, biais, carte intraday)
    sont stockes en JSON : ce sont des instantanes d'analyse, pas des
    contrats d'echange, et les figer en modeles stricts rendrait le brief
    illisible des qu'une source change de forme.
    """

    trading_day_id: UUID
    trading_date: date
    asia_summary_id: UUID | None = None
    driver_of_day_id: UUID | None = None
    watchlist_id: UUID | None = None
    rates_repricing: dict[str, str] = Field(default_factory=dict)
    calendar_snapshot: tuple[str, ...] = ()
    currency_scores: dict[CurrencyCode, FiniteDecimal] = Field(default_factory=dict)
    background_biases: dict[CurrencyCode, str] = Field(default_factory=dict)
    intraday_map: dict[str, str] = Field(default_factory=dict)
    risk_snapshot: dict[str, str] = Field(default_factory=dict)
    generated_at: UtcDatetime
    validated_by_hermes_at: UtcDatetime | None = None
    #: Sources indisponibles au moment du brief : le brief reste valide mais
    #: degrade, et Hermes doit le savoir (section 5.6).
    degraded_sources: tuple[str, ...] = ()

    @property
    def is_validated(self) -> bool:
        return self.validated_by_hermes_at is not None

    @property
    def is_complete(self) -> bool:
        """Les trois references sans lesquelles le brief ne sert a rien."""
        return (
            self.driver_of_day_id is not None
            and self.watchlist_id is not None
            and self.is_validated
        )


class TradingGateEvaluation(BaseModel):
    """Verdict horaire et contextuel sur une paire (plan section 6, controles 4-9).

    Purement deterministe : aucun LLM n'intervient. Le champ `reasons` porte
    les codes de refus, pas une phrase — c'est ce qui rend les statistiques de
    NO_TRADE exploitables.
    """

    model_config = _FROZEN

    schema_version: SemVer = SCHEMA_VERSION
    pair: Pair
    at: UtcDatetime
    trading_date: date
    phase: TradingPhase
    session: TradingSession
    allowed: bool
    reasons: tuple[NoTradeReason, ...] = ()
    #: Temps restant avant l'interdiction de nouvelle entree.
    seconds_to_entry_lock: int = Field(ge=0)
    #: Temps restant avant le flat obligatoire.
    seconds_to_flat: int = Field(ge=0)
    blackout_ends_at: UtcDatetime | None = None
    next_window_opens_at: UtcDatetime | None = None
    calendar_fingerprint: str = Field(pattern=r"^[0-9a-f]{64}$")

    @model_validator(mode="after")
    def _check_consistency(self) -> Self:
        if self.allowed and self.reasons:
            msg = "evaluation incoherente : autorisee mais porteuse de refus"
            raise ValueError(msg)
        if not self.allowed and not self.reasons:
            msg = "evaluation incoherente : refusee sans code de refus"
            raise ValueError(msg)
        return self


class NoTradeDecision(DomainEntity):
    """Refus journalise (plan section 4.9).

    « Un bon refus doit etre journalise. » Le suivi contrefactuel permet de
    mesurer plus tard ce que le refus a evite — ou coute.
    """

    trading_day_id: UUID
    trading_date: date
    pair: Pair
    reason_code: NoTradeReason
    trading_phase: TradingPhase
    decision_id: UUID | None = None
    market_snapshot_id: UUID | None = None
    detail: str = ""
    counterfactual_tracking_enabled: bool = False


class DailyPlanReview(DomainEntity):
    """Comparaison du plan du matin et de la realite (plan section 16.3).

    « Le brief etait-il bon ? » — la question qui fait progresser, posee
    chaque soir entre 22h45 et 23h00.
    """

    trading_day_id: UUID
    trading_date: date
    planned_driver: DriverType
    observed_driver: DriverType
    watchlist_pairs: tuple[Pair, ...] = ()
    traded_pairs: tuple[Pair, ...] = ()
    missed_entries: tuple[str, ...] = ()
    useful_refusals: tuple[str, ...] = ()
    routine_errors: tuple[str, ...] = ()
    brief_accuracy: Score = 0
    narrative: str = ""


class SegmentStatistics(BaseModel):
    """Esperance d'un segment (section 16.4), en R net."""

    model_config = _FROZEN

    schema_version: SemVer = SCHEMA_VERSION
    segment: str = Field(min_length=1)
    sample_size: int = Field(ge=0)
    expectancy_r: FiniteDecimal | None = None
    win_rate: FiniteDecimal | None = None
    total_r: FiniteDecimal = Decimal(0)
    max_drawdown_r: FiniteDecimal | None = None
    #: Bornes du bootstrap : `None` tant que l'echantillon est trop petit.
    confidence_low: FiniteDecimal | None = None
    confidence_high: FiniteDecimal | None = None

    @property
    def is_significantly_negative(self) -> bool:
        """Borne haute sous zero : l'esperance est negative, pas juste basse."""
        return self.confidence_high is not None and self.confidence_high < 0


class RiskRegulatorState(DomainEntity):
    """Etat du regulateur statistique (plan sections 11.6 et 17).

    Il ne modifie jamais la strategie : il ne touche qu'au multiplicateur de
    risque. « Le risque peut etre reduit automatiquement sans modifier la
    strategie » (critere de fin de la section 17.7).
    """

    trading_date: date
    state: RegulatorState = RegulatorState.NORMAL
    multiplier: FiniteDecimal = Decimal(1)
    sample_30: SegmentStatistics | None = None
    sample_40: SegmentStatistics | None = None
    reason: str = ""
    evaluated_at: UtcDatetime


class WeeklyReview(DomainEntity):
    """Revue du vendredi apres flat (plan section 17.5).

    C'est ici, et seulement ici, que le biais de fond de la semaine suivante
    est mis a jour : le veto ne bouge pas en cours de semaine.
    """

    week_start: date
    week_end: date
    background_biases: dict[CurrencyCode, str] = Field(default_factory=dict)
    session_statistics: tuple[SegmentStatistics, ...] = ()
    pair_statistics: tuple[SegmentStatistics, ...] = ()
    setup_statistics: tuple[SegmentStatistics, ...] = ()
    weekday_statistics: tuple[SegmentStatistics, ...] = ()
    brier_score: FiniteDecimal | None = None
    quality_score_drift: FiniteDecimal | None = None
    incidents: tuple[str, ...] = ()
    lessons: tuple[str, ...] = ()
    decisions: tuple[WeeklyDecision, ...] = ()
    #: Une decision durable doit etre deterministe ou validee humainement
    #: (section 17.6) : sans validation, elle reste une proposition.
    approved_by: str | None = None
    generated_at: UtcDatetime


class FlatOperation(DomainEntity):
    """Trace d'une operation de flat (plan section 14.3).

    Le flat quotidien elimine d'un coup le risque de week-end, le swap et les
    positions heritees. Son echec est un incident majeur : il engage le kill
    switch.
    """

    trading_day_id: UUID
    trading_date: date
    deadline: UtcDatetime
    started_at: UtcDatetime
    completed_at: UtcDatetime | None = None
    outcome: str
    positions_before: int = Field(ge=0)
    positions_after: int = Field(ge=0)
    orders_cancelled: int = Field(ge=0)
    attempts: int = Field(default=1, ge=1)
    failures: tuple[str, ...] = ()
    kill_switch_engaged: bool = False

    @property
    def is_clean(self) -> bool:
        return self.positions_after == 0


class TimeStopPolicy(BaseModel):
    """Echeance d'une position intraday (plan section 14.1).

    « Un trade day trading qui n'a pas marche dans sa fenetre n'a plus de
    raison d'exister. » L'echeance effective est le minimum des trois bornes :
    duree maximale, fin de la session du setup, flat obligatoire. Le flat ne
    peut jamais etre depasse.
    """

    model_config = _FROZEN

    schema_version: SemVer = SCHEMA_VERSION
    position_id: UUID
    opened_at: UtcDatetime
    setup_session: TradingSession
    session_end_at: UtcDatetime
    max_holding_deadline: UtcDatetime
    mandatory_flat_deadline: UtcDatetime

    @property
    def effective_deadline(self) -> datetime:
        return min(
            self.max_holding_deadline,
            self.session_end_at,
            self.mandatory_flat_deadline,
        )

    def is_expired(self, at: datetime) -> bool:
        return at >= self.effective_deadline


class SessionRange(DomainEntity):
    """Range d'une session, range asiatique en tete (plan section 9.3).

    Finalise a 08h00 Paris : avant, il est encore en construction et ne doit
    pas servir de base a un breakout.
    """

    trading_day_id: UUID
    trading_date: date
    pair: Pair
    session: TradingSession
    starts_at: UtcDatetime
    ends_at: UtcDatetime
    high: Price
    low: Price
    range_size: FiniteDecimal = Field(ge=0)
    range_size_atr: FiniteDecimal | None = None
    finalized_at: UtcDatetime | None = None

    @model_validator(mode="after")
    def _check_bounds(self) -> Self:
        if self.low.value > self.high.value:
            msg = "range invalide : le plus bas depasse le plus haut"
            raise ValueError(msg)
        return self

    @property
    def is_final(self) -> bool:
        return self.finalized_at is not None


__all__ = [
    "MAX_WATCHLIST_SIZE",
    "MIN_WATCHLIST_SIZE",
    "AsiaSessionSummary",
    "ConditionalPlan",
    "DailyPlanReview",
    "DailyRoutineState",
    "DailyWatchlist",
    "DriverOfDay",
    "FlatOperation",
    "MorningBrief",
    "NoTradeDecision",
    "RiskRegulatorState",
    "SegmentStatistics",
    "SessionRange",
    "TimeStopPolicy",
    "TradingDay",
    "TradingGateEvaluation",
    "WatchlistEntry",
    "WeeklyReview",
]
