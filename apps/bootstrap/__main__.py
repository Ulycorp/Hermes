"""Verification de demarrage isolee : `python -m apps.bootstrap`.

Utile avant de lancer la pile (`make up`) ou apres un reboot du VPS : la
sequence de PLAN section 123 s'execute seule et rend un code de sortie
exploitable par systemd ou par un script d'exploitation.

    0  systeme verifie, trading autorise
    1  base injoignable : rien n'est verifiable
    2  systeme demarrable mais trading bloque (verification en echec ou
       kill switch actif)
"""

import asyncio
import sys

from apps.bootstrap.sequence import render_startup_report
from apps.runtime import run_startup_checks
from infrastructure.config import get_settings
from infrastructure.db import create_engine, create_session_factory
from infrastructure.logging import configure_logging


async def main() -> int:
    settings = get_settings()
    configure_logging(
        service=settings.service_name or "bootstrap",
        level=settings.log_level,
        output=settings.log_format,
    )
    engine = create_engine(settings)
    try:
        report = await run_startup_checks(engine, create_session_factory(engine), settings)
    finally:
        await engine.dispose()

    print(render_startup_report(report))  # noqa: T201 - sortie destinee a l'operateur
    if report.halted:
        return 1
    return 0 if report.trading_enabled else 2


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
