"""Point d'entree du Scheduler : `python -m apps.scheduler` (PLAN section 120)."""

import asyncio
import sys

from apps.runtime import serve

if __name__ == "__main__":
    sys.exit(asyncio.run(serve("scheduler")))
