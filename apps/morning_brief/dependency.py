"""Dependance obligatoire au Morning Brief (plan section 7.8, ROUTINE-007).

    « Toute decision de nouvelle entree apres 08h00 doit referencer
      morning_brief_id, watchlist_entry_id, conditional_plan_id.
      Exception : evenement critique asiatique avant le brief. »

Ce controle est deterministe et ne juge rien d'autre : ni la paire, ni le
setup, ni le R/R. Il repond a une seule question — cette entree cite-t-elle
le contexte qui la rend legitime ?

Deux choix explicites :

- **l'horloge fait autorite, pas la phase declaree.** La phase est passee en
  parametre parce que l'appelant la connait deja, mais elle est recalculee
  depuis `at` : une evaluation vieillie ou construite a la main ne doit pas
  pouvoir faire croire qu'il est encore 07h00. Un desaccord est journalise
  et c'est la lecture du calendrier qui l'emporte ;
- **la frontiere est l'instant, pas l'etiquette.** « Apres 08h00 » se
  calcule sur la fin de la fenetre de brief du calendrier, seule source de
  verite temporelle du systeme (section 3.10). Rien n'est duplique ici.

Le motif de refus est `NOT_IN_WATCHLIST`, le meme que celui des controles de
session du Risk Engine (`engines/risk/gates.py`) : deux codes differents pour
la meme violation rendraient les statistiques de refus illisibles.
"""

from datetime import datetime
from uuid import UUID

from domain.enums import NoTradeReason, TradingPhase
from engines.calendar import TradingCalendarService
from infrastructure.logging import get_logger

_logger = get_logger("morning-brief.dependency")


def require_brief_reference(
    *,
    at: datetime,
    phase: TradingPhase,
    brief_id: UUID | None,
    watchlist_entry_id: UUID | None,
    conditional_plan_id: UUID | None,
    calendar: TradingCalendarService,
    critical_asian_event: bool = False,
) -> NoTradeReason | None:
    """Verifie les trois references obligatoires (ROUTINE-007).

    Rend `None` quand l'entree est en regle, et `NOT_IN_WATCHLIST` sinon.

    Avant l'heure du brief, la seule porte ouverte est l'evenement critique
    asiatique : une entree nocturne sans evenement **et** sans contexte n'est
    pas une exception, c'est une entree hors discipline.
    """
    actual = calendar.current_phase(at)
    if actual is not phase:
        _logger.warning(
            "phase declaree differente de l'horloge",
            declared=phase.value,
            actual=actual.value,
            at=at.isoformat(),
        )

    if brief_id is not None and watchlist_entry_id is not None and conditional_plan_id is not None:
        return None

    if _is_before_brief(at, calendar=calendar) and critical_asian_event:
        # Section 7.8 : le brief n'existe pas encore, il ne peut pas etre
        # cite. L'evenement critique est la seule justification admise.
        return None

    missing = [
        name
        for name, value in (
            ("morning_brief_id", brief_id),
            ("watchlist_entry_id", watchlist_entry_id),
            ("conditional_plan_id", conditional_plan_id),
        )
        if value is None
    ]
    _logger.warning(
        "entree sans contexte de brief",
        phase=actual.value,
        missing=missing,
        critical_asian_event=critical_asian_event,
    )
    return NoTradeReason.NOT_IN_WATCHLIST


def _is_before_brief(at: datetime, *, calendar: TradingCalendarService) -> bool:
    """L'instant precede-t-il la fin de la fenetre de Morning Brief ?

    La borne est celle du calendrier (08h00 par defaut), pas une constante
    recopiee : deplacer le brief doit deplacer cette exception avec lui.
    """
    trading_date = calendar.trading_day_id(at)
    return at < calendar.at_local(trading_date, calendar.config.morning_brief.end)


__all__ = ["require_brief_reference"]
