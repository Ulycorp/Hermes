"""Point d'entree du Watcher : `python -m apps.watcher` (PLAN section 120)."""

import asyncio
import sys

from apps.runtime import serve

if __name__ == "__main__":
    sys.exit(asyncio.run(serve("watcher")))
