"""Composeur du Morning Brief (plan sections 7.1 a 7.3, routine 07h00).

    « C'est le moment le plus important de la journee. »

Le brief est le contexte obligatoire de toute decision posterieure a 08h00
(section 7.8). Ce module en assemble les neuf blocs de la section 7.2 :

    1. recap de la session asiatique
    2. repricing overnight des taux
    3. driver dominant propose
    4. calendrier exact, tiers et blackouts
    5. scores evenementiels et tactiques
    6. biais de fond
    7. carte des niveaux intraday
    8. watchlist de 3 a 6 paires
    9. plans conditionnels
    10. etat du Risk Engine

**Il assemble, il ne decide pas.** Le driver final et la watchlist sont
choisis par Hermes (section 7.4 : « le composeur peut assembler les
informations, mais ne decide pas a la place d'Hermes »). Le brief sort donc
toujours non valide : `validated_by_hermes_at` reste `None` jusqu'a ce
qu'Hermes le signe, et `MorningBrief.is_complete` reste `False` d'ici la.

Une source absente n'est jamais remplacee : elle est nommee dans
`degraded_sources`, et le brief reste utilisable en le sachant (section 5.6).
Un biais de fond perime est traite comme absent — le veto hebdomadaire ne
survit pas a sa semaine (ROUTINE-026).
"""

from collections.abc import Mapping, Sequence
from datetime import datetime
from decimal import Decimal
from typing import Final
from uuid import UUID

from domain.models import (
    AsiaSessionSummary,
    BackgroundBias,
    ConditionalPlan,
    DailyWatchlist,
    DriverOfDay,
    IntradayMap,
    MorningBrief,
    Pair,
    RiskState,
    TradingDay,
)
from engines.calendar import BlackoutWindow, ScheduledEvent, TradingCalendarService
from engines.risk import remaining_budget_pct
from infrastructure.logging import get_logger

_logger = get_logger("morning-brief.composer")

#: Provenance inscrite sur les briefs assembles.
SOURCE: Final = "morning-brief"

#: Noms stables des blocs de la section 7.2. Ils servent de vocabulaire a
#: `degraded_sources` : un bloc manquant est nomme, jamais devine.
BRIEF_BLOCKS: Final[tuple[str, ...]] = (
    "asia_summary",
    "rates_repricing",
    "driver_of_day",
    "calendar",
    "currency_scores",
    "background_biases",
    "intraday_map",
    "watchlist",
    "conditional_plans",
    "risk_state",
)

#: Format lisible des horaires du calendrier, en heure de la place.
_TIME_FORMAT: Final = "%Y-%m-%d %H:%M"


class MorningBriefComposer:
    """Assemble les neuf blocs du brief de 07h00."""

    def __init__(self, calendar: TradingCalendarService) -> None:
        self._calendar = calendar

    def compose(
        self,
        *,
        trading_day: TradingDay,
        at: datetime,
        asia: AsiaSessionSummary | None = None,
        rates_repricing: Mapping[str, str] | None = None,
        proposed_driver: DriverOfDay | None = None,
        events: Sequence[ScheduledEvent] = (),
        blackouts: Sequence[BlackoutWindow] = (),
        currency_scores: Mapping[str, Decimal] | None = None,
        background_biases: Sequence[BackgroundBias] = (),
        intraday_maps: Sequence[IntradayMap] = (),
        watchlist: DailyWatchlist | None = None,
        plans: Sequence[ConditionalPlan] = (),
        risk_state: RiskState | None = None,
        correlation_id: UUID | None = None,
    ) -> MorningBrief:
        """Assemble un brief pour la journee, sans le valider.

        `proposed_driver` est une **proposition** : le composeur en enregistre
        l'identifiant pour que la journee soit rejouable, mais le choix final
        appartient a Hermes. De meme, `watchlist` est celle qu'Hermes a
        retenue : le composeur ne selectionne aucune paire.
        """
        degraded: list[str] = []

        if asia is None:
            degraded.append("asia_summary")
        elif asia.anomalies:
            # Une nuit partiellement surveillee reste une nuit non verifiee.
            degraded.append("asia_summary")

        repricing = dict(rates_repricing or {})
        if not repricing:
            degraded.append("rates_repricing")

        if proposed_driver is None:
            degraded.append("driver_of_day")

        snapshot = self._calendar_snapshot(events, blackouts)
        if not snapshot:
            degraded.append("calendar")

        scores = {code.upper(): value for code, value in (currency_scores or {}).items()}
        if not scores:
            degraded.append("currency_scores")

        biases = self._background_biases(background_biases, at=at)
        if not biases:
            degraded.append("background_biases")

        levels = self._intraday_map(intraday_maps)
        if not levels:
            degraded.append("intraday_map")

        if watchlist is None:
            degraded.append("watchlist")
        if not plans:
            degraded.append("conditional_plans")

        risk = self._risk_snapshot(risk_state)
        if risk_state is None:
            degraded.append("risk_state")

        brief = MorningBrief(
            source=SOURCE,
            correlation_id=correlation_id or trading_day.correlation_id,
            trading_day_id=trading_day.id,
            trading_date=trading_day.trading_date,
            asia_summary_id=asia.id if asia is not None else None,
            driver_of_day_id=proposed_driver.id if proposed_driver is not None else None,
            watchlist_id=watchlist.id if watchlist is not None else None,
            rates_repricing=repricing,
            calendar_snapshot=snapshot,
            currency_scores=scores,
            background_biases=biases,
            intraday_map=levels,
            risk_snapshot=risk,
            generated_at=at,
            degraded_sources=tuple(dict.fromkeys(degraded)),
        )
        _logger.info(
            "morning brief assemble",
            trading_date=trading_day.trading_date.isoformat(),
            pairs=len(watchlist.entries) if watchlist is not None else 0,
            plans=len(plans),
            degraded=list(brief.degraded_sources),
        )
        return brief

    def missing_blocks(self, brief: MorningBrief) -> tuple[str, ...]:
        """Blocs absents du brief, dans l'ordre de la section 7.2."""
        missing = set(brief.degraded_sources)
        return tuple(block for block in BRIEF_BLOCKS if block in missing)

    # -- Blocs -----------------------------------------------------------

    def _calendar_snapshot(
        self, events: Sequence[ScheduledEvent], blackouts: Sequence[BlackoutWindow]
    ) -> tuple[str, ...]:
        """Bloc 4 : calendrier exact, tiers et blackouts (section 7.2).

        Les horaires sont rendus en heure de la place via le calendrier :
        c'est le seul chemin autorise vers Paris, et un brief lisible ne doit
        pas couter une conversion locale de plus.
        """
        lines: list[str] = []
        for event in sorted(events, key=lambda item: item.scheduled_at_utc):
            local = self._calendar.business_datetime(event.scheduled_at_utc)
            lines.append(
                f"{local.strftime(_TIME_FORMAT)} {event.currency.upper()} "
                f"{event.category} [{event.tier}]"
            )
        for window in sorted(blackouts, key=lambda item: item.starts_at):
            starts = self._calendar.business_datetime(window.starts_at)
            ends = self._calendar.business_datetime(window.ends_at)
            lines.append(
                f"BLACKOUT {window.currency.upper()} {window.category} "
                f"{starts.strftime(_TIME_FORMAT)} -> {ends.strftime(_TIME_FORMAT)}"
            )
        return tuple(lines)

    def _background_biases(
        self, biases: Sequence[BackgroundBias], *, at: datetime
    ) -> dict[str, str]:
        """Bloc 6 : biais de fond encore valides (ROUTINE-026).

        Un biais perime est ecarte plutot que reconduit : il est mis a jour
        une fois par semaine, dans la revue du vendredi et nulle part
        ailleurs. Le reconduire par confort en ferait une opinion permanente.
        """
        valid: dict[str, str] = {}
        for bias in biases:
            if not bias.is_valid_at(at):
                _logger.warning(
                    "biais de fond perime ecarte du brief",
                    currency=bias.currency,
                    valid_until=bias.valid_until.isoformat(),
                )
                continue
            valid[bias.currency.upper()] = f"{bias.direction.value}/{bias.veto.value}"
        return valid

    def _intraday_map(self, maps: Sequence[IntradayMap]) -> dict[str, str]:
        """Bloc 7 : carte des niveaux, une ligne par paire (section 9.1).

        Les avertissements de la carte sont recopies : une carte incomplete
        doit se voir jusque dans le brief.
        """
        rendered: dict[str, str] = {}
        for intraday in maps:
            parts = [f"{level.type.value}={level.price}" for level in intraday.levels]
            if intraday.session_vwap is not None and intraday.session_vwap.value is not None:
                parts.append(f"VWAP={intraday.session_vwap.value}")
            if intraday.warnings:
                parts.append(f"warnings={'|'.join(intraday.warnings)}")
            rendered[str(intraday.pair)] = " ".join(parts) if parts else "aucun niveau calculable"
        return rendered

    def _risk_snapshot(self, state: RiskState | None) -> dict[str, str]:
        """Bloc 10 : etat du Risk Engine (section 7.2)."""
        if state is None:
            return {}
        return {
            "lock_state": state.lock_state.value,
            "kill_switch": str(state.kill_switch_engaged).lower(),
            "new_trades_today": str(state.new_trades_today),
            "open_positions": str(state.open_positions),
            "remaining_budget_pct": str(remaining_budget_pct(state)),
            "reference_equity": f"{state.reference_equity.amount} "
            f"{state.reference_equity.currency}",
        }


def pairs_of(watchlist: DailyWatchlist | None) -> tuple[Pair, ...]:
    """Paires de la watchlist, dans l'ordre de priorite (rang 1 en tete)."""
    if watchlist is None:
        return ()
    return tuple(entry.pair for entry in sorted(watchlist.entries, key=lambda e: e.rank))


__all__ = ["BRIEF_BLOCKS", "SOURCE", "MorningBriefComposer", "pairs_of"]
