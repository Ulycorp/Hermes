"""Point d'entree de l'Event Worker : `python -m apps.event_worker`."""

import asyncio
import sys

from apps.runtime import serve

if __name__ == "__main__":
    sys.exit(asyncio.run(serve("event-worker")))
