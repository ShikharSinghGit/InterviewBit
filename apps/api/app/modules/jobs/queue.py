"""procrastinate application (PostgreSQL-backed task queue).

How it works: `task.defer_async(...)` INSERTs a row into `procrastinate_jobs` and fires
`NOTIFY`. A worker process (`python -m app.worker`) `LISTEN`s, claims jobs with
`SELECT ... FOR UPDATE SKIP LOCKED` (so two workers never take the same job), runs the
Python function, and records success/failure/retry.

Queues:
- "ai": anything that calls a local model. The worker runs it with concurrency 1 so
  two 5-8 GB model calls never compete for 16 GB of unified memory.
- "default": light tasks.
"""

from __future__ import annotations

import procrastinate

from app.core.config import get_settings

queue_app = procrastinate.App(
    connector=procrastinate.PsycopgConnector(conninfo=get_settings().procrastinate_conninfo),
    import_paths=[
        "app.modules.jobs.tasks",
        "app.modules.jobs.sweeper",
        "app.modules.resumes.tasks",
        "app.modules.kits.tasks",
        "app.modules.practice.tasks",
        "app.modules.interviews.tasks",
        "app.modules.progress.tasks",
        "app.modules.visuals.tasks",
    ],
)
