from __future__ import annotations

from datetime import datetime
from zoneinfo import ZoneInfo

from apscheduler.schedulers.asyncio import AsyncIOScheduler
from apscheduler.jobstores.base import JobLookupError


def _job_id(appt_id: int) -> str:
    return f"reminder:{appt_id}"


def schedule_reminder(scheduler: AsyncIOScheduler, appt_id: int, reminder_ts: int, callback) -> None:
    # reminder_ts is UTC unix timestamp
    jid = _job_id(appt_id)
    try:
        scheduler.remove_job(jid)
    except JobLookupError:
        pass

    scheduler.add_job(
        callback,
        "date",
        run_date=datetime.fromtimestamp(reminder_ts, tz=ZoneInfo('UTC')),
        id=jid,
        args=[appt_id],
        replace_existing=True,
        misfire_grace_time=300,
    )


def unschedule_reminder(scheduler: AsyncIOScheduler, appt_id: int) -> None:
    jid = _job_id(appt_id)
    try:
        scheduler.remove_job(jid)
    except JobLookupError:
        pass
