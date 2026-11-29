"""Background worker process.

Run (dev):  uv run python -m app.worker

Concurrency is 1 on purpose: on a 16 GB Mac, running two local-model jobs at once would
make both slower and risk memory pressure. Raise it for light (non-AI) queues later.
"""

from __future__ import annotations

import asyncio

import structlog

from app.core.config import get_settings
from app.core.logging import configure_logging
from app.modules.jobs.queue import queue_app
from app.runtime import build_resources, set_worker_resources

log = structlog.get_logger(__name__)


async def main() -> None:
    settings = get_settings()
    configure_logging(settings.log_level, json=settings.log_json)
    resources = build_resources(settings)
    await resources.open()
    set_worker_resources(resources)
    log.info("worker.starting", queues=["ai", "default"])
    try:
        async with queue_app.open_async():
            await queue_app.run_worker_async(queues=["ai", "default"], concurrency=1)
    finally:
        await resources.aclose()
        set_worker_resources(None)


if __name__ == "__main__":
    asyncio.run(main())
