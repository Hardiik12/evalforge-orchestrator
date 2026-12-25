"""CLI entrypoint for the EvalForge Orchestrator durable dispatch worker.

Run with: `python -m app.worker`
"""

import asyncio
import signal

from app.core.config import get_settings
from app.core.logging import logger
from app.db.session import close_db, get_sessionmaker, init_db
from app.services.dispatch.worker import DispatchWorker


async def _main() -> None:
    settings = get_settings()
    await init_db()
    worker = DispatchWorker(
        session_factory=get_sessionmaker(),
        lease_duration_seconds=settings.DISPATCH_WORKER_LEASE_SECONDS,
        poll_interval_seconds=settings.DISPATCH_WORKER_POLL_INTERVAL_SECONDS,
    )

    loop = asyncio.get_running_loop()
    for sig in (signal.SIGINT, signal.SIGTERM):
        try:
            loop.add_signal_handler(sig, worker.stop)
        except NotImplementedError:
            pass

    logger.info("Durable dispatch worker initialized.")
    try:
        await worker.run_forever()
    finally:
        await close_db()


if __name__ == "__main__":
    asyncio.run(_main())
