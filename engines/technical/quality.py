"""Quality Score decorrele (plan d'enrichissement section 8.9).

Quatre composantes de poids fixes :

    Tendance 25 / Localisation 25 / Timing 20 / Contexte 30 = 100

Le document pose une exigence que ce module traite comme structurelle et non
comme une consigne de redaction :

    « Chaque information ne doit etre comptee qu'une seule fois. »

Elle est garantie par construction, a trois niveaux :

1. `QUALITY_COMPONENT_ITEMS` (config) est la **table unique** qui associe une
   information a sa composante ; une information y figure une fois et une
   seule, et l'import echoue si un nom apparait dans deux composantes.
2. `QualityInputs` porte exactement un champ par information de cette table.
   L'assertion d'import ci-dessous refuse tout ecart : ajouter un champ sans
   l'arbitrer dans la table, ou l'inverse, casse le demarrage.
3. Le calcul parcourt la table, jamais les champs : une information ne peut
   donc pas alimenter deux composantes, meme par erreur de recopie.

Ce que le score ne fait pas : autoriser quoi que ce soit. « Un hard gate ne
peut jamais etre compense par un score de qualite eleve » (TECH-042). Aucun
seuil n'est evalue ici, aucun verdict n'est rendu. Le score informe Hermes,
qui decide, sous veto du Risk Engine.

Fonction pure : (informations, configuration) -> `QualityScore`. Aucune
horloge, aucun I/O, aucun etat.
"""

from decimal import ROUND_HALF_UP, Decimal
from typing import Final

from pydantic import BaseModel, ConfigDict, Field

from domain.models.common import FiniteDecimal
from domain.models.technical import (
    QualityComponentName,
    QualityComponentScore,
    QualityScore,
)
from engines.technical.config import (
    QUALITY_COMPONENT_ITEMS,
    QUALITY_ITEMS,
    QualityConfig,
)
from engines.technical.versions import algorithm_version

_VERSION = algorithm_version("quality")
_ZERO = Decimal(0)

#: Ordre d'evaluation des composantes, fige : il fixe aussi l'ordre de
#: `missing_inputs`, donc la reproductibilite du score a l'octet pres.
_COMPONENT_ORDER: Final[tuple[QualityComponentName, ...]] = (
    "TREND",
    "LOCATION",
    "TIMING",
    "CONTEXT",
)

#: Note normalisee d'une information : 0 = rien d'exploitable, 1 = ideal.
#: `None` = information absente, qui ne vaut ni 0 ni une valeur plausible.
QualityItemValue = FiniteDecimal


class QualityInputs(BaseModel):
    """Les informations du Quality Score, une par champ (section 8.9).

    Chaque champ est deja normalise dans [0, 1] par son producteur : le score
    agrege, il n'interprete pas. `None` signale une information **absente** ;
    elle ne rapporte aucun point, reste au denominateur de sa composante et
    ressort nommee dans `QualityScore.missing_inputs`. Une information absente
    ne devient donc jamais un zero silencieux ni une valeur inventee.

    Les champs sont regroupes par composante, dans l'ordre du document.
    """

    model_config = ConfigDict(extra="forbid", frozen=True)

    # -- Tendance (25) : Dow, structure H4/H1, EMA -------------------------
    #: Regime Dow du timeframe directeur.
    dow: QualityItemValue | None = Field(default=None, ge=0, le=1)
    #: Alignement de la structure H4 et H1 avec le sens envisage.
    h4_h1_structure: QualityItemValue | None = Field(default=None, ge=0, le=1)
    #: Alignement des EMA 20/50/200. Jamais un substitut a Dow (TECH-014).
    ema: QualityItemValue | None = Field(default=None, ge=0, le=1)

    # -- Localisation (25) : zone, PDH/PDL, range Asie, VWAP, post-news ----
    #: Qualite de la zone structurelle sur laquelle se joue l'entree.
    zone: QualityItemValue | None = Field(default=None, ge=0, le=1)
    pdh_pdl: QualityItemValue | None = Field(default=None, ge=0, le=1)
    asia_range: QualityItemValue | None = Field(default=None, ge=0, le=1)
    vwap: QualityItemValue | None = Field(default=None, ge=0, le=1)
    post_news_level: QualityItemValue | None = Field(default=None, ge=0, le=1)

    # -- Timing (20) : chandelier, confirmation, retest, session -----------
    candlestick: QualityItemValue | None = Field(default=None, ge=0, le=1)
    #: Bougie de confirmation. Le score la mesure ; le hard gate TECH-024 est
    #: applique ailleurs et ne se negocie pas avec des points.
    confirmation: QualityItemValue | None = Field(default=None, ge=0, le=1)
    retest: QualityItemValue | None = Field(default=None, ge=0, le=1)
    #: Adequation de la session en cours au setup (fenetres prime).
    session: QualityItemValue | None = Field(default=None, ge=0, le=1)

    # -- Contexte (30) : fondamental, driver, volatilite, spread, blackout,
    #    temps restant ----------------------------------------------------
    fundamental: QualityItemValue | None = Field(default=None, ge=0, le=1)
    #: Coherence avec le driver du jour.
    driver: QualityItemValue | None = Field(default=None, ge=0, le=1)
    volatility: QualityItemValue | None = Field(default=None, ge=0, le=1)
    spread: QualityItemValue | None = Field(default=None, ge=0, le=1)
    #: Eloignement des fenetres de blackout. Le blackout lui-meme reste un
    #: hard gate horaire du calendrier : ces points ne le rachetent pas.
    blackout: QualityItemValue | None = Field(default=None, ge=0, le=1)
    #: Temps restant avant entry lock et flat obligatoire.
    time_remaining: QualityItemValue | None = Field(default=None, ge=0, le=1)

    def value_of(self, item: str) -> Decimal | None:
        """Valeur d'une information par son nom ; KeyError si inconnue."""
        if item not in QUALITY_ITEMS:
            msg = f"information inconnue du Quality Score : {item}"
            raise KeyError(msg)
        value: Decimal | None = getattr(self, item)
        return value


_DECLARED_ITEMS = frozenset(QualityInputs.model_fields)

if _DECLARED_ITEMS != QUALITY_ITEMS:
    _orphans = sorted(_DECLARED_ITEMS - QUALITY_ITEMS)
    _unbound = sorted(QUALITY_ITEMS - _DECLARED_ITEMS)
    _msg = (
        "Quality Score desynchronise : "
        f"champs sans composante {_orphans}, informations sans champ {_unbound}"
    )
    raise ValueError(_msg)


def _score_component(
    name: QualityComponentName,
    inputs: QualityInputs,
    *,
    config: QualityConfig,
) -> tuple[QualityComponentScore, tuple[str, ...]]:
    """Note une composante et retourne aussi ses informations absentes.

    Le denominateur inclut les informations absentes : une donnee manquante
    ne doit pas concentrer le score sur ce qui reste et faire passer une
    configuration mal renseignee pour une configuration excellente.
    """
    items = QUALITY_COMPONENT_ITEMS[name]
    max_points = config.max_points_for(name)

    detail: dict[str, Decimal | None] = {}
    missing: list[str] = []
    weighted = _ZERO
    total_weight = _ZERO

    for item in items:
        weight = config.weight_of(item)
        total_weight += weight
        value = inputs.value_of(item)
        detail[item] = value
        if value is None:
            missing.append(item)
            continue
        weighted += weight * value

    ratio = weighted / total_weight if total_weight > 0 else _ZERO
    return (
        QualityComponentScore(
            name=name,
            points=max_points * ratio,
            max_points=max_points,
            ratio=ratio,
            items=detail,
        ),
        tuple(missing),
    )


def score_quality(inputs: QualityInputs, *, config: QualityConfig) -> QualityScore:
    """Calcule le score et conserve le detail par composante.

    Le total est la somme des quatre composantes, arrondie a l'entier
    (ROUND_HALF_UP, comme le score de zone). Les sous-scores restent non
    arrondis : l'audit doit pouvoir refaire l'addition.
    """
    components: dict[QualityComponentName, QualityComponentScore] = {}
    missing: list[str] = []
    for name in _COMPONENT_ORDER:
        component, absent = _score_component(name, inputs, config=config)
        components[name] = component
        missing.extend(absent)

    points = sum((component.points for component in components.values()), _ZERO)
    total = int(points.quantize(Decimal(1), rounding=ROUND_HALF_UP))

    return QualityScore(
        total=max(0, min(100, total)),
        trend=components["TREND"],
        location=components["LOCATION"],
        timing=components["TIMING"],
        context=components["CONTEXT"],
        missing_inputs=tuple(missing),
        algorithm_version=_VERSION,
    )
