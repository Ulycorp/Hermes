"""Verrou de securite du mode demo.

PLAN section 150 :

    Au demarrage : assert broker_environment == DEMO
    Si non : TRADING_DISABLED

PLAN section 14 : activer le reel exige **plusieurs controles explicites**
simultanes. Ce module implemente ce controle et refuse par defaut.

Ce fichier est volontairement sans dependance (pas de DB, pas de reseau) :
il doit pouvoir s'executer avant tout le reste, y compris en CLI.
"""

from domain.enums import BrokerEnvironment, Environment, TradingMode, TradingStatus
from domain.models.trading import TradingSafety
from infrastructure.config.settings import Settings

#: Phrase exacte exigee dans `HERMES_LIVE_TRADING_CONFIRMATION` pour lever le
#: verrou demo. Choisie longue et explicite : elle ne peut pas etre activee
#: par accident ni par une valeur booleenne generique.
LIVE_CONFIRMATION_PHRASE = "I_UNDERSTAND_LIVE_TRADING_IS_ENABLED"


def evaluate_trading_safety(settings: Settings) -> TradingSafety:
    """Evalue si le systeme a le droit d'emettre des ordres.

    Le resultat est `TRADING_DISABLED` des qu'un seul controle echoue. Toutes
    les raisons sont accumulees pour qu'un incident soit diagnosticable sans
    relire la configuration.
    """
    reasons: list[str] = []

    if settings.broker_environment is BrokerEnvironment.LIVE:
        reasons.extend(_live_blocking_reasons(settings))
    elif not settings.demo_mode:
        # Broker demo mais demo_mode desactive : configuration incoherente,
        # on refuse plutot que de deviner l'intention.
        reasons.append("CONFIG_INCONSISTENT: broker_environment=DEMO alors que demo_mode=false")

    live_mode_on_demo_broker = (
        settings.trading_mode is TradingMode.LIVE
        and settings.broker_environment is BrokerEnvironment.DEMO
    )
    if live_mode_on_demo_broker:
        reasons.append("MODE_MISMATCH: trading_mode=LIVE avec un broker DEMO")

    if reasons:
        return TradingSafety(
            status=TradingStatus.DISABLED,
            reasons=reasons,
            broker_writes_allowed=False,
        )

    return TradingSafety(
        status=TradingStatus.ENABLED,
        reasons=[],
        broker_writes_allowed=settings.trading_mode.allows_broker_writes,
    )


def _live_blocking_reasons(settings: Settings) -> list[str]:
    """Controles cumulatifs exiges pour autoriser un broker LIVE.

    Tous doivent etre satisfaits simultanement. Il n'existe volontairement
    aucun raccourci ni variable unique permettant d'activer le reel.
    """
    reasons: list[str] = []

    if settings.demo_mode:
        reasons.append("LIVE_REFUSED: demo_mode=true (verrou demo actif)")
    if settings.environment is not Environment.LIVE:
        reasons.append(f"LIVE_REFUSED: environment={settings.environment.value} (attendu: live)")
    if not settings.live_trading_unlocked:
        reasons.append("LIVE_REFUSED: live_trading_unlocked=false")
    if settings.trading_mode is not TradingMode.LIVE:
        reasons.append(f"LIVE_REFUSED: trading_mode={settings.trading_mode.value} (attendu: LIVE)")

    confirmation = settings.live_trading_confirmation
    if confirmation is None or confirmation.get_secret_value() != LIVE_CONFIRMATION_PHRASE:
        reasons.append("LIVE_REFUSED: live_trading_confirmation absente ou incorrecte")

    if not reasons:
        # Le reel n'est pas implemente : la phase 1 est verrouillee sur demo
        # (MASTER section 1.5). Meme controles reunis, on refuse tant qu'une
        # procedure de passage au reel n'a pas ete implementee et validee.
        reasons.append("LIVE_REFUSED: mode reel non implemente (phase 1 = demo uniquement)")

    return reasons
