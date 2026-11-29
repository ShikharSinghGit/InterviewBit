"""M9: stale-job sweeper releases rows left behind by a dead worker."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

from app.core.db import Database
from app.modules.jobs.models import BackgroundJob
from app.modules.jobs.sweeper import MESSAGE, sweep
from app.modules.kits.models import PrepKit
from tests.conftest import ClientFactory, register


async def test_sweeper_fails_stale_jobs_and_unblocks_their_rows(
    client_factory: ClientFactory, database: Database
) -> None:
    alice = await register(client_factory())
    uid = alice.user["id"]
    now = datetime.now(UTC)
    async with database.session_factory() as db:
        stale = BackgroundJob(user_id=uid, kind="kits.generate", status="running", progress=40)
        fresh = BackgroundJob(user_id=uid, kind="kits.generate", status="running", progress=10)
        old_queued = BackgroundJob(user_id=uid, kind="practice.evaluate", status="queued")
        db.add_all([stale, fresh, old_queued])
        await db.flush()
        kit = PrepKit(
            user_id=uid,
            status="generating",
            generation_job_id=stale.id,
            title="Kit",
            duration_days=14,
        )
        db.add(kit)
        await db.commit()
        stale.updated_at = now - timedelta(minutes=45)
        old_queued.created_at = now - timedelta(hours=4)
        await db.commit()

        swept = await sweep(db, now)
        assert set(swept) == {stale.id, old_queued.id}
        for j in (stale, fresh, old_queued, kit):
            await db.refresh(j)
        assert stale.status == "failed" and stale.error == MESSAGE and stale.finished_at
        assert old_queued.status == "failed"
        assert fresh.status == "running"
        assert kit.status == "failed"  # user can generate a new kit again
        assert await sweep(db, now) == []  # idempotent
