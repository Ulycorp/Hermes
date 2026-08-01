"""Journal des NO_TRADE (plan section 16.2, ROUTINE-031).

    « Un bon refus doit etre journalise. » (plan section 4.9)

Sans ce journal, une journee sans opportunite et une journee ou le systeme
s'est bloque lui-meme sont indiscernables : les deux affichent zero trade. Le
comptage par code est ce qui les separe — dix `NO_EDGE` racontent un marche
sans occasion, dix `WINDOW_CLOSED` racontent des fenetres mal calibrees, dix
`RISK_LOCK` racontent une journee deja verrouillee au matin.

Deux choix explicites.

**L'agregat est exhaustif sur les treize codes.** Un code a zero occurrence
figure quand meme : ici, le zero est une **observation** (« aucune entree n'a
ete refusee pour cause de blackout »), pas une valeur inventee a la place
d'une inconnue. C'est aussi ce qui rend deux journees comparables ligne a
ligne.

**Le caractere « utile » d'un refus ne se decrete pas.** Il se mesure avec le
suivi contrefactuel — ce que le refus a evite, ou coute. Tant que ce suivi
n'est pas actif, le journal compte les refus et dit que leur valeur n'a pas
ete mesuree ; il ne les declare pas bons.
"""

from collections.abc import Sequence
from datetime import date

from pydantic import BaseModel, ConfigDict, Field

from domain.enums import NoTradeReason, TradingPhase
from domain.models import NoTradeDecision
from domain.models.common import SCHEMA_VERSION, SemVer

_FROZEN = ConfigDict(extra="forbid", frozen=True)


class NoTradeCount(BaseModel):
    """Occurrences d'un code de refus (plan section 16.2)."""

    model_config = _FROZEN

    reason: NoTradeReason
    occurrences: int = Field(ge=0)
    #: Paires concernees, sans doublon, dans l'ordre alphabetique.
    pairs: tuple[str, ...] = ()
    #: Phases de journee ou le refus est tombe.
    phases: tuple[TradingPhase, ...] = ()
    #: Refus dont le contrefactuel est suivi : eux seuls pourront un jour etre
    #: qualifies d'utiles ou de couteux.
    counterfactual_tracked: int = Field(default=0, ge=0)


class NoTradeJournal(BaseModel):
    """Agregat des refus d'une journee (plan sections 4.9 et 16.2)."""

    model_config = _FROZEN

    schema_version: SemVer = SCHEMA_VERSION
    trading_date: date | None = None
    total: int = Field(ge=0)
    #: Les treize codes, toujours tous presents, tries par occurrences
    #: decroissantes puis par nom de code.
    counts: tuple[NoTradeCount, ...] = ()
    by_pair: dict[str, int] = Field(default_factory=dict)
    counterfactual_tracked: int = Field(default=0, ge=0)
    warnings: tuple[str, ...] = ()

    def count(self, reason: NoTradeReason) -> int:
        """Occurrences d'un code ; 0 signifie « aucun refus de ce type »."""
        return next((item.occurrences for item in self.counts if item.reason is reason), 0)

    def top(self, limit: int = 3) -> tuple[NoTradeCount, ...]:
        """Codes les plus frequents, ceux a zero exclus.

        Raises:
            ValueError: limite inferieure a 1.
        """
        if limit < 1:
            msg = f"limite invalide : {limit}, attendu >= 1"
            raise ValueError(msg)
        return tuple(item for item in self.counts if item.occurrences)[:limit]

    @property
    def is_silent_day(self) -> bool:
        """Journee sans aucun refus journalise.

        A rapprocher du nombre de trades : une journee sans refus **et** sans
        trade signale un systeme qui n'a rien evalue, pas un marche calme.
        """
        return self.total == 0


def aggregate_no_trade(
    decisions: Sequence[NoTradeDecision], *, trading_date: date | None = None
) -> NoTradeJournal:
    """Agrege les refus par code, paire et phase.

    Args:
        decisions: refus journalises, dans n'importe quel ordre.
        trading_date: journee attendue. Quand elle est fournie, les refus
            d'une autre journee sont **ecartes et signales** plutot que
            melanges : un journal quotidien qui agrege deux journees ne
            documente plus aucune des deux.
    """
    retained = list(decisions)
    warnings: list[str] = []

    if trading_date is not None:
        foreign = [item for item in retained if item.trading_date != trading_date]
        if foreign:
            warnings.append(
                f"HORS_JOURNEE: {len(foreign)} refus dates d'une autre journee, ecartes"
            )
        retained = [item for item in retained if item.trading_date == trading_date]

    counts: list[NoTradeCount] = []
    for reason in NoTradeReason:
        matching = [item for item in retained if item.reason_code is reason]
        counts.append(
            NoTradeCount(
                reason=reason,
                occurrences=len(matching),
                pairs=tuple(sorted({str(item.pair) for item in matching})),
                phases=tuple(
                    sorted({item.trading_phase for item in matching}, key=lambda phase: phase.value)
                ),
                counterfactual_tracked=sum(
                    1 for item in matching if item.counterfactual_tracking_enabled
                ),
            )
        )
    counts.sort(key=lambda item: (-item.occurrences, item.reason.value))

    by_pair: dict[str, int] = {}
    for item in retained:
        by_pair[str(item.pair)] = by_pair.get(str(item.pair), 0) + 1

    tracked = sum(1 for item in retained if item.counterfactual_tracking_enabled)
    if retained and not tracked:
        warnings.append(
            "CONTREFACTUEL_NON_SUIVI: aucun refus n'est suivi, leur valeur reste non mesuree"
        )

    return NoTradeJournal(
        trading_date=trading_date,
        total=len(retained),
        counts=tuple(counts),
        by_pair=dict(sorted(by_pair.items())),
        counterfactual_tracked=tracked,
        warnings=tuple(warnings),
    )


def describe_refusals(journal: NoTradeJournal) -> tuple[str, ...]:
    """Lignes lisibles des refus, pour la revue de plan et le dashboard.

    Chaque ligne porte le code, le compte et l'etat du suivi contrefactuel.
    La mention explicite du suivi evite qu'un lecteur presse compte les refus
    comme autant de pertes evitees — personne ne l'a verifie.
    """
    lines: list[str] = []
    for item in journal.counts:
        if not item.occurrences:
            continue
        tracking = (
            f"{item.counterfactual_tracked} suivi(s)"
            if item.counterfactual_tracked
            else "contrefactuel non suivi"
        )
        pairs = ", ".join(item.pairs) if item.pairs else "aucune paire"
        lines.append(f"{item.reason.value} x{item.occurrences} ({pairs}) — {tracking}")
    return tuple(lines)


__all__ = ["NoTradeCount", "NoTradeJournal", "aggregate_no_trade", "describe_refusals"]
