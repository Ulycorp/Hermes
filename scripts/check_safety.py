"""Affiche le verrou de securite demo de la configuration courante.

A executer avant tout demarrage sur VPS, et depuis les runbooks d'incident.
Sortie 0 si TRADING_ENABLED, 1 si TRADING_DISABLED.

Aucun secret n'est affiche : seules les valeurs de controle le sont.
"""

import sys

from infrastructure.config import evaluate_trading_safety, get_settings


def main() -> int:
    settings = get_settings()
    safety = evaluate_trading_safety(settings)

    print(f"environment        : {settings.environment.value}")
    print(f"demo_mode          : {settings.demo_mode}")
    print(f"broker_environment : {settings.broker_environment.value}")
    print(f"trading_mode       : {settings.trading_mode.value}")
    print(f"status             : {safety.status.value}")
    print(f"broker writes      : {safety.broker_writes_allowed}")

    if safety.reasons:
        print("motifs :")
        for reason in safety.reasons:
            print(f"  - {reason}")

    return 0 if safety.is_enabled else 1


if __name__ == "__main__":
    sys.exit(main())
