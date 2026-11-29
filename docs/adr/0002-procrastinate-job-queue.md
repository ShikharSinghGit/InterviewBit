# ADR-0002: Background jobs with procrastinate (PostgreSQL)

- **Status:** Accepted (owner chose procrastinate over an in-house queue)

## How it is integrated
- `app/modules/jobs/queue.py` defines the procrastinate `App` (psycopg connector, conninfo derived
  from `DATABASE_URL`).
- **Two tables, two concerns.** procrastinate's `procrastinate_jobs` handles *delivery*
  (claiming via `SELECT … FOR UPDATE SKIP LOCKED`, LISTEN/NOTIFY wake-ups, retries, locks).
  Our `background_jobs` handles *what the user sees* (owner `user_id`, status, progress %,
  message, result). Authorization and UX never depend on the library's internals.
- Tasks receive **only IDs** and re-read data from the DB, so no private payloads sit in the queue.
- `JobReporter.start()` is idempotent: a re-delivered job that already finished is skipped.
- **Schema via Alembic:** procrastinate ships its migrations as an Alembic branch; `alembic.ini`
  lists `procrastinate.contrib.alembic:versions`. Upgrading procrastinate = `uv lock --upgrade-package
  procrastinate` + `alembic upgrade heads`.
- Worker: `python -m app.worker`, queues `ai` + `default`, **concurrency 1** (two local model
  calls at once would compete for 16 GB unified memory).
- Progress to the browser: SSE endpoint polling `background_jobs` once per second.

## Trade-offs
| + | − |
|---|---|
| No Redis/broker: Postgres is already required | Throughput far below Redis/Kafka (irrelevant at our scale) |
| Jobs survive restarts; inspectable with SQL | Our row and procrastinate's row are written on different connections, so they are not atomic. We commit ours first and mark it failed if deferring fails. A crash in between leaves a harmless "queued" row (sweeper: future work). Outbox pattern if ever needed |
| Mature retry/lock/periodic features | Extra dependency + psycopg alongside asyncpg (two drivers) |
| Async-native API | Worker stalls: procrastinate tracks worker heartbeats; we still need a sweeper to mark *our* rows failed when a job is abandoned (future work) |
