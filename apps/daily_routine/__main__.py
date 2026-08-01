"""Point d'entree de la routine quotidienne : `python -m apps.daily_routine`.

Quatrieme processus de fond, aux cotes du watcher, du scheduler et de
l'event worker. Il ne decide rien : il fait avancer la journee au rythme du
calendrier et declenche les travaux de chaque jalon.
"""

import asyncio
import sys

from apps.runtime import serve

if __name__ == "__main__":
    sys.exit(asyncio.run(serve("daily-routine")))
