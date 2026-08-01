"""Module Chine : CNH, PMI et sentiment asiatique -> AUD et NZD (section 6.10).

Trois sources, trois roles distincts, jamais fusionnes en un chiffre unique :

- **USD/CNH** : le taux administre sert de soupape. Un yuan plus faible
  (USD/CNH en hausse) pese sur les devises du bloc asiatique ;
- **PMI Chine** : la frontiere 50 separe expansion et contraction. C'est une
  convention universelle, pas un reglage de ce depot ;
- **sentiment asiatique** : le regime de risque lu a l'open de la session
  d'Asie, qui peut contredire les deux precedents.

Chaque source manquante reste manquante. En particulier `pmi_expansion` vaut
`None` quand le PMI n'a pas ete publie : le deduire du CNH reviendrait a
fabriquer une donnee macro a partir d'un prix.
"""

from decimal import Decimal

from domain.enums import SafeHavenContext
from domain.models.fundamental import ChinaContext
from engines.fundamental.config import DEFAULT_FUNDAMENTAL_CONFIG, FundamentalEngineConfig

#: Devises du bloc, exposees a la demande chinoise (minerai de fer pour l'AUD,
#: produits agricoles pour le NZD — strategie fondamentale section 21).
CHINA_LINKED_CURRENCIES: tuple[str, ...] = ("AUD", "NZD")


def assess_china_context(
    *,
    cnh_change_pct: Decimal | None = None,
    china_pmi: Decimal | None = None,
    asian_sentiment: SafeHavenContext = SafeHavenContext.UNKNOWN,
    config: FundamentalEngineConfig = DEFAULT_FUNDAMENTAL_CONFIG,
) -> ChinaContext:
    """Contexte Chine pour AUD et NZD.

    `cnh_change_pct` est la variation de **USD/CNH** : une hausse est un yuan
    plus faible. Les signaux sont agreges par vote simple — chaque source
    soutient ou penalise le bloc — et le bloc n'est retenu comme soutenu ou
    sous pression que si les sources qui se prononcent vont dans le meme sens.
    Une contradiction laisse les deux listes vides et se lit dans `evidence` :
    mieux vaut aucun signal qu'un signal moyenne qui n'existe nulle part.
    """
    evidence: list[str] = []
    votes: list[int] = []

    if cnh_change_pct is None:
        evidence.append("SOURCE_UNAVAILABLE: variation USD/CNH indisponible")
    elif abs(cnh_change_pct) >= config.cnh_significant_move_pct:
        weaker_yuan = cnh_change_pct > 0
        votes.append(-1 if weaker_yuan else 1)
        evidence.append(
            f"USD/CNH {cnh_change_pct} % : yuan {'plus faible' if weaker_yuan else 'plus ferme'}"
        )
    else:
        evidence.append(f"USD/CNH {cnh_change_pct} % : mouvement non significatif")

    pmi_expansion: bool | None = None
    if china_pmi is None:
        evidence.append("SOURCE_UNAVAILABLE: PMI Chine indisponible")
    else:
        pmi_expansion = china_pmi >= config.china_pmi_neutral
        votes.append(1 if pmi_expansion else -1)
        evidence.append(
            f"PMI Chine {china_pmi} : "
            f"{'expansion' if pmi_expansion else 'contraction'} "
            f"(frontiere {config.china_pmi_neutral})"
        )

    if asian_sentiment is SafeHavenContext.RISK_ON:
        votes.append(1)
        evidence.append("sentiment asiatique risk-on")
    elif asian_sentiment is SafeHavenContext.RISK_OFF:
        votes.append(-1)
        evidence.append("sentiment asiatique risk-off")
    elif asian_sentiment is SafeHavenContext.UNKNOWN:
        evidence.append("SOURCE_UNAVAILABLE: sentiment asiatique non mesure")

    supported: tuple[str, ...] = ()
    pressured: tuple[str, ...] = ()
    if votes and all(vote > 0 for vote in votes):
        supported = CHINA_LINKED_CURRENCIES
    elif votes and all(vote < 0 for vote in votes):
        pressured = CHINA_LINKED_CURRENCIES
    elif votes:
        evidence.append("signaux Chine contradictoires : aucun effet retenu sur AUD/NZD")

    return ChinaContext(
        cnh_change_pct=cnh_change_pct,
        china_pmi=china_pmi,
        pmi_expansion=pmi_expansion,
        asian_sentiment=asian_sentiment,
        supported_currencies=supported,
        pressured_currencies=pressured,
        evidence=tuple(evidence),
    )


__all__ = [
    "CHINA_LINKED_CURRENCIES",
    "assess_china_context",
]
