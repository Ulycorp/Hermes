"""Driver du jour : assemblage, jamais decision (plan sections 6.2 et 7.4).

    > Quelle histoire le marche est-il en train de trader aujourd'hui ?

    « Hermes choisit le driver final a partir des rapports. Le composeur peut
      assembler les informations, mais ne decide pas a la place d'Hermes. »
      (section 7.4)

D'ou le nom de la seule methode publique : `propose_driver`. Le moteur classe
des candidats, expose leurs poids, leurs contradictions et les alternatives
ecartees, puis s'arrete. Rien dans ce module ne construit un `DriverOfDay` —
cet objet-la porte le choix d'Hermes et se persiste ailleurs. Garder les deux
distincts est ce qui permettra, apres coup, de comparer ce qui avait ete
propose a ce qui a ete retenu.

Le classement est deterministe : chaque source produit un candidat pondere, les
poids sont multiplies par les coefficients de calibration de la configuration,
et le candidat le plus lourd l'emporte. Quand les deux premiers se tiennent a
moins de `mixed_driver_margin`, le verdict est `MIXED` — deux histoires se
disputent la journee, et le dire vaut mieux que trancher a pile ou face.

Aucune horloge murale, aucun calcul d'heure de Paris : l'instant vient de
`DriverInputs.as_of`, la fenetre de validite du `TradingCalendarService`.
"""

from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from decimal import Decimal

from domain.clock import ensure_utc
from domain.enums import DataQualityStatus, DriverType, FundamentalBias, SafeHavenContext
from domain.models import CentralBankData, EconomicRelease, Pair
from domain.models.fundamental import ChinaContext, CommodityContext, DriverProposal
from engines.calendar import TradingCalendarService
from engines.fundamental.config import DEFAULT_FUNDAMENTAL_CONFIG, FundamentalEngineConfig
from engines.fundamental.liquidity import pairs_involving
from engines.fundamental.safe_haven import assess_safe_haven, expected_reactions
from engines.fundamental.versions import FUNDAMENTAL_ENGINE_VERSION

_ZERO = Decimal(0)
_ONE = Decimal(1)

#: Nombre de candidats exposes dans `alternatives` : assez pour montrer ce qui
#: a ete ecarte, assez peu pour rester lisible dans un brief de 07h00.
_MAX_ALTERNATIVES = 4

#: Entrees suivies par `_missing_inputs`. Sert a distinguer « partiellement
#: alimente » (STALE) de « rien du tout » (MISSING).
_TRACKED_INPUTS = (
    "asia_summary",
    "two_year_repricing_bp",
    "releases",
    "central_banks",
    "risk_context",
    "commodity",
    "china",
)

#: Format des instants cites dans les evidences et les declencheurs.
_INSTANT_FORMAT = "%Y-%m-%dT%H:%MZ"

#: Pas d'arrondi des poids de candidats. Sans lui, un rapport de deux entiers
#: (8 pb sur une reference de 15) s'affiche avec vingt-huit decimales dans le
#: brief, et deux executions n'ecrivent pas forcement la meme chaine.
_WEIGHT_QUANTUM = Decimal("0.0001")


@dataclass(frozen=True, slots=True)
class DriverInputs:
    """Entrees du driver du jour, telles que la section 6.2 les enumere.

    Toutes sont optionnelles et leur absence est **comptee** : une entree
    manquante rejoint `missing_inputs` dans la proposition et degrade
    `data_quality`. Un driver propose sur deux sources vivantes n'a pas la meme
    valeur qu'un driver propose sur sept, et cela doit se lire.
    """

    as_of: datetime
    #: Recap de la session asiatique (section 7.3).
    asia_summary: str | None = None
    #: Repricing overnight du 2 ans, en points de base, par devise.
    two_year_repricing_bp: Mapping[str, Decimal] = field(default_factory=dict)
    #: Calendrier et publications reunis : un `EconomicRelease` sans `actual`
    #: est une echeance a venir, avec `actual` une publication tombee.
    releases: Sequence[EconomicRelease] = ()
    central_banks: Sequence[CentralBankData] = ()
    risk_context: SafeHavenContext = SafeHavenContext.UNKNOWN
    commodity: CommodityContext | None = None
    china: ChinaContext | None = None
    intermarket_notes: Sequence[str] = ()
    #: Mouvements purement techniques ou de liquidite (fin de mois, fixing,
    #: chasse aux stops) : driver de dernier recours, volontairement leger.
    technical_liquidity_notes: Sequence[str] = ()


@dataclass(frozen=True, slots=True)
class DriverCandidate:
    """Une histoire candidate, son poids et ce qui la soutient."""

    driver_type: DriverType
    weight: Decimal
    currencies: tuple[str, ...]
    evidence: tuple[str, ...]

    def label(self) -> str:
        return f"{self.driver_type.value} (poids {self.weight})"


def _matches(indicator: str, keywords: Sequence[str]) -> bool:
    upper = indicator.upper()
    return any(keyword in upper for keyword in keywords)


def _classify_release(
    release: EconomicRelease, *, config: FundamentalEngineConfig
) -> DriverType | None:
    """Histoire portee par une publication, `None` si le libelle est inconnu.

    Ne jamais rattacher une publication non reconnue a `MIXED` ou a `NONE` : un
    indicateur inconnu n'est pas une histoire faible, c'est une histoire non
    identifiee, et la compter fausserait le poids relatif des autres.
    """
    if _matches(release.indicator, config.central_bank_keywords):
        return DriverType.CENTRAL_BANK
    if _matches(release.indicator, config.inflation_keywords):
        return DriverType.INFLATION
    if _matches(release.indicator, config.employment_keywords):
        return DriverType.EMPLOYMENT
    return None


def _reactions_from(
    supported: Sequence[str], pressured: Sequence[str]
) -> dict[str, FundamentalBias]:
    return {
        **dict.fromkeys(supported, FundamentalBias.BULLISH),
        **dict.fromkeys(pressured, FundamentalBias.BEARISH),
    }


def _describe(release: EconomicRelease) -> str:
    return f"{release.indicator} ({release.currency}) le {release.scheduled_at:{_INSTANT_FORMAT}}"


class FundamentalDriverEngine:
    """Assembleur du driver du jour. Sans etat, sans I/O, sans horloge."""

    def __init__(
        self,
        *,
        config: FundamentalEngineConfig | None = None,
        calendar: TradingCalendarService | None = None,
    ) -> None:
        self._config = config or DEFAULT_FUNDAMENTAL_CONFIG
        self._calendar = calendar or TradingCalendarService()

    @property
    def config(self) -> FundamentalEngineConfig:
        return self._config

    # -- Fenetre de validite ----------------------------------------------

    def _validity_window(self, at: datetime) -> datetime:
        """Fin de validite : la plus proche de la duree max et de l'entry lock.

        Une proposition de driver n'a plus d'usage une fois qu'aucune entree
        nouvelle n'est possible. Si l'entry lock est deja passe — brief tardif,
        rejeu de journee — seule la duree maximale s'applique : sans ce garde,
        la fenetre serait vide et la proposition invalide a la construction.
        """
        horizon = at + timedelta(hours=self._config.driver_validity_hours)
        lock = self._calendar.entry_lock(self._calendar.trading_day_id(at))
        return min(horizon, lock) if lock > at else horizon

    # -- Candidats ---------------------------------------------------------

    def _central_bank_candidates(
        self, inputs: DriverInputs, *, at: datetime, window_end: datetime
    ) -> list[DriverCandidate]:
        found = [
            bank
            for bank in inputs.central_banks
            if bank.next_meeting_at is not None and at <= bank.next_meeting_at < window_end
        ]
        if not found:
            return []
        return [
            DriverCandidate(
                driver_type=DriverType.CENTRAL_BANK,
                weight=_ONE,
                currencies=tuple(sorted({bank.currency for bank in found})),
                evidence=tuple(
                    f"{bank.bank} ({bank.currency}) le {bank.next_meeting_at:{_INSTANT_FORMAT}}"
                    for bank in found
                ),
            )
        ]

    def _release_candidates(
        self, inputs: DriverInputs, *, window_start: datetime, window_end: datetime
    ) -> list[DriverCandidate]:
        """Un candidat par histoire, pondere par l'importance des publications.

        Le poids est plafonne a 1 : trois publications d'inflation le meme jour
        racontent une histoire, pas trois.
        """
        weights: dict[DriverType, Decimal] = {}
        currencies: dict[DriverType, set[str]] = {}
        evidence: dict[DriverType, list[str]] = {}

        for release in self._relevant_releases(inputs, start=window_start, end=window_end):
            driver_type = _classify_release(release, config=self._config)
            if driver_type is None:
                continue
            weights[driver_type] = min(
                _ONE, weights.get(driver_type, _ZERO) + Decimal(str(release.importance))
            )
            currencies.setdefault(driver_type, set()).add(release.currency)
            evidence.setdefault(driver_type, []).append(_describe(release))

        return [
            DriverCandidate(
                driver_type=driver_type,
                weight=weight,
                currencies=tuple(sorted(currencies[driver_type])),
                evidence=tuple(evidence[driver_type]),
            )
            for driver_type, weight in weights.items()
        ]

    def _relevant_releases(
        self, inputs: DriverInputs, *, start: datetime, end: datetime
    ) -> list[EconomicRelease]:
        return [
            release
            for release in inputs.releases
            if start <= release.scheduled_at < end
            and release.importance >= self._config.driver_release_min_importance
        ]

    def _rates_candidate(self, inputs: DriverInputs) -> DriverCandidate | None:
        moves = {
            currency: value
            for currency, value in inputs.two_year_repricing_bp.items()
            if abs(value) >= self._config.rates_driver_threshold_bp
        }
        if not moves:
            return None
        largest = max(abs(value) for value in moves.values())
        return DriverCandidate(
            driver_type=DriverType.RATES,
            weight=min(_ONE, largest / self._config.rates_reference_bp),
            currencies=tuple(sorted(moves)),
            evidence=tuple(
                f"2 ans {currency} : {value} pb overnight"
                for currency, value in sorted(moves.items())
            ),
        )

    def _risk_candidate(self, inputs: DriverInputs) -> DriverCandidate | None:
        if inputs.risk_context not in {SafeHavenContext.RISK_ON, SafeHavenContext.RISK_OFF}:
            return None
        assessment = assess_safe_haven(inputs.risk_context, config=self._config)
        driver_type = (
            DriverType.RISK_OFF
            if inputs.risk_context is SafeHavenContext.RISK_OFF
            else DriverType.RISK_ON
        )
        return DriverCandidate(
            driver_type=driver_type,
            weight=_ONE,
            currencies=(*assessment.favoured_currencies, *assessment.pressured_currencies),
            evidence=(f"regime de risque global : {inputs.risk_context.value}",),
        )

    def _module_candidates(self, inputs: DriverInputs) -> list[DriverCandidate]:
        candidates: list[DriverCandidate] = []
        if inputs.commodity is not None and inputs.commodity.has_signal:
            candidates.append(
                DriverCandidate(
                    driver_type=DriverType.COMMODITY,
                    weight=_ONE,
                    currencies=(
                        *inputs.commodity.supported_currencies,
                        *inputs.commodity.pressured_currencies,
                    ),
                    evidence=inputs.commodity.evidence,
                )
            )
        if inputs.china is not None and inputs.china.has_signal:
            candidates.append(
                DriverCandidate(
                    driver_type=DriverType.CHINA,
                    weight=_ONE,
                    currencies=(
                        *inputs.china.supported_currencies,
                        *inputs.china.pressured_currencies,
                    ),
                    evidence=inputs.china.evidence,
                )
            )
        if inputs.technical_liquidity_notes:
            candidates.append(
                DriverCandidate(
                    driver_type=DriverType.TECHNICAL_LIQUIDITY,
                    weight=self._config.technical_liquidity_weight,
                    currencies=(),
                    evidence=tuple(inputs.technical_liquidity_notes),
                )
            )
        return candidates

    def _candidates(
        self, inputs: DriverInputs, *, at: datetime, window_start: datetime, window_end: datetime
    ) -> list[DriverCandidate]:
        candidates = [
            *self._central_bank_candidates(inputs, at=at, window_end=window_end),
            *self._release_candidates(inputs, window_start=window_start, window_end=window_end),
            *self._module_candidates(inputs),
        ]
        for optional in (self._rates_candidate(inputs), self._risk_candidate(inputs)):
            if optional is not None:
                candidates.append(optional)

        weighted = [
            DriverCandidate(
                driver_type=candidate.driver_type,
                weight=(
                    candidate.weight * self._config.driver_weight(candidate.driver_type)
                ).quantize(_WEIGHT_QUANTUM),
                currencies=candidate.currencies,
                evidence=candidate.evidence,
            )
            for candidate in candidates
        ]
        # Tri par poids decroissant puis par nom : deux candidats a egalite
        # doivent produire le meme classement d'une execution a l'autre, sans
        # quoi la proposition ne serait pas rejouable.
        return sorted(
            (candidate for candidate in weighted if candidate.weight > _ZERO),
            key=lambda candidate: (-candidate.weight, candidate.driver_type.value),
        )

    # -- Qualite des entrees -----------------------------------------------

    @staticmethod
    def _missing_inputs(inputs: DriverInputs) -> tuple[str, ...]:
        present = {
            "asia_summary": inputs.asia_summary is not None,
            "two_year_repricing_bp": bool(inputs.two_year_repricing_bp),
            "releases": bool(inputs.releases),
            "central_banks": bool(inputs.central_banks),
            "risk_context": inputs.risk_context is not SafeHavenContext.UNKNOWN,
            "commodity": inputs.commodity is not None,
            "china": inputs.china is not None,
        }
        return tuple(name for name in _TRACKED_INPUTS if not present[name])

    @staticmethod
    def _quality(missing: tuple[str, ...]) -> DataQualityStatus:
        """FRESH si tout est la, MISSING si tout manque, STALE entre les deux.

        `STALE` signifie ici « partiellement alimente » : c'est la nuance que la
        section 5.6 demande de faire remonter a Hermes plutot que de masquer
        derriere un booleen.
        """
        if not missing:
            return DataQualityStatus.FRESH
        if len(missing) >= len(_TRACKED_INPUTS):
            return DataQualityStatus.MISSING
        return DataQualityStatus.STALE

    # -- Reactions attendues et contradictions ------------------------------

    def _expected_reactions(
        self, inputs: DriverInputs, driver_type: DriverType
    ) -> dict[str, FundamentalBias]:
        """Reactions attendues, uniquement quand elles sont deductibles.

        Un driver `INFLATION` ou `EMPLOYMENT` porte sur une publication qui n'a
        pas encore eu lieu : anticiper le sens de la surprise reviendrait a
        inventer le chiffre attendu. La table reste alors vide, ce qui est la
        reponse exacte.
        """
        if driver_type in {DriverType.RISK_ON, DriverType.RISK_OFF}:
            return expected_reactions(assess_safe_haven(inputs.risk_context, config=self._config))
        if driver_type is DriverType.COMMODITY and inputs.commodity is not None:
            return _reactions_from(
                inputs.commodity.supported_currencies, inputs.commodity.pressured_currencies
            )
        if driver_type is DriverType.CHINA and inputs.china is not None:
            return _reactions_from(
                inputs.china.supported_currencies, inputs.china.pressured_currencies
            )
        return {}

    def _contradictions(
        self, inputs: DriverInputs, discarded: Sequence[DriverCandidate]
    ) -> tuple[str, ...]:
        """Ce qui contredit l'histoire retenue.

        Deux sources : un module transverse qui pousse une devise dans le sens
        inverse du regime de risque, et les histoires ecartees. Un driver sans
        contradiction listee est suspect, pas rassurant — c'est aussi ce que
        `DriverOfDay` encode cote persistance.
        """
        found: list[str] = []
        regime = expected_reactions(assess_safe_haven(inputs.risk_context, config=self._config))
        for module, context in (("commodity", inputs.commodity), ("china", inputs.china)):
            if context is None:
                continue
            view = _reactions_from(context.supported_currencies, context.pressured_currencies)
            for currency, bias in view.items():
                opposed = regime.get(currency)
                if opposed is not None and opposed is not bias:
                    found.append(
                        f"{currency} : module {module} dit {bias.value}, "
                        f"regime de risque dit {opposed.value}"
                    )
        found.extend(f"histoire concurrente : {candidate.label()}" for candidate in discarded)
        return tuple(found)

    def _refresh_triggers(
        self, inputs: DriverInputs, *, at: datetime, window_end: datetime
    ) -> tuple[str, ...]:
        """Ce qui obligera a rejouer le driver avant son expiration."""
        triggers = [
            _describe(release)
            for release in self._relevant_releases(inputs, start=at, end=window_end)
        ]
        triggers.append("changement de regime de risque global")
        triggers.append(
            f"repricing du 2 ans superieur a {self._config.rates_driver_threshold_bp} pb"
        )
        return tuple(triggers)

    def _affected_pairs(self, currencies: Sequence[str]) -> tuple[Pair, ...]:
        """Paires tradables exposees aux devises retenues, sans doublon.

        Filtre par le tier de liquidite : une histoire portant sur le TRY ne
        doit pas faire apparaitre une paire que le systeme n'a pas le droit de
        travailler (section 6.12).
        """
        found: list[Pair] = []
        for currency in currencies:
            found.extend(
                pair for pair in pairs_involving(currency, config=self._config) if pair not in found
            )
        return tuple(found)

    # -- API publique -------------------------------------------------------

    def propose_driver(self, inputs: DriverInputs) -> DriverProposal:
        """**Propose** — ne decide pas — le driver du jour (section 7.4).

        Le resultat est une piece de dossier : type propose, narratif, devises
        et paires concernees, reactions attendues quand elles sont deductibles,
        contradictions, alternatives ecartees et fenetre de validite. Hermes lit
        tout cela et tranche ; le moteur n'a pas de voix.

        La confiance est la part de poids du candidat de tete dans le total :
        une mesure de domination d'une histoire sur les autres, pas une
        probabilite de gain, et elle n'entre jamais telle quelle dans le sizing
        (voir `calibration.compress_confidence`).
        """
        at = ensure_utc(inputs.as_of)
        window_end = self._validity_window(at)
        window_start = at - timedelta(hours=self._config.release_lookback_hours)
        candidates = self._candidates(
            inputs, at=at, window_start=window_start, window_end=window_end
        )
        missing = self._missing_inputs(inputs)
        triggers = self._refresh_triggers(inputs, at=at, window_end=window_end)
        quality = self._quality(missing)
        fingerprint = self._config.fingerprint()

        if not candidates:
            return DriverProposal(
                driver_type=DriverType.NONE,
                narrative=(
                    "Aucune histoire identifiable dans les entrees fournies : "
                    "pas de driver propose."
                ),
                valid_from=at,
                valid_until=window_end,
                refresh_triggers=triggers,
                data_quality=quality,
                missing_inputs=missing,
                engine_version=FUNDAMENTAL_ENGINE_VERSION,
                config_fingerprint=fingerprint,
            )

        total = sum((candidate.weight for candidate in candidates), _ZERO)
        leader = candidates[0]
        # Tous les candidats qui se tiennent a portee du leader, pas seulement
        # le second : quand trois histoires sont a egalite, en retenir deux
        # serait un arbitrage arbitraire, et c'est precisement ce que le moteur
        # n'a pas le droit de faire.
        contenders = [
            candidate
            for candidate in candidates
            if (leader.weight - candidate.weight) / leader.weight
            <= self._config.mixed_driver_margin
        ]
        # Les candidats sont tries par poids decroissant et le critere de
        # proximite est monotone : les pretendants forment donc un prefixe.
        discarded = candidates[len(contenders) :]

        if len(contenders) > 1:
            driver_type = DriverType.MIXED
            retained = contenders
            labels = ", ".join(candidate.label() for candidate in contenders)
            narrative = (
                f"Plusieurs histoires se disputent la journee : {labels}. "
                "Aucune ne domine, le driver propose est MIXED."
            )
        else:
            driver_type = leader.driver_type
            retained = [leader]
            narrative = f"Histoire dominante du jour : {leader.label()}."
        # Toujours la part du **candidat de tete**, jamais celle du groupe
        # retenu : sur un driver MIXED, la valeur doit mecaniquement chuter,
        # puisque c'est exactement ce que MIXED constate.
        share = leader.weight / total

        currencies = tuple(
            sorted({currency for candidate in retained for currency in candidate.currencies})
        )
        return DriverProposal(
            driver_type=driver_type,
            narrative=narrative,
            affected_currencies=currencies,
            affected_pairs=self._affected_pairs(currencies),
            expected_reactions=self._expected_reactions(inputs, driver_type),
            confidence=round(float(share), 4),
            supporting_evidence=tuple(
                evidence for candidate in retained for evidence in candidate.evidence
            ),
            contradictions=self._contradictions(inputs, discarded),
            alternatives=tuple(candidate.label() for candidate in discarded[:_MAX_ALTERNATIVES]),
            valid_from=at,
            valid_until=window_end,
            refresh_triggers=triggers,
            data_quality=quality,
            missing_inputs=missing,
            engine_version=FUNDAMENTAL_ENGINE_VERSION,
            config_fingerprint=fingerprint,
        )


__all__ = [
    "DriverCandidate",
    "DriverInputs",
    "FundamentalDriverEngine",
]
