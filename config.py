from __future__ import annotations

import os
from dataclasses import dataclass
from zoneinfo import ZoneInfo

from dotenv import load_dotenv

load_dotenv()


@dataclass(frozen=True)
class Settings:
    bot_token: str
    admin_ids: list[int]
    db_path: str
    tz: ZoneInfo

    # Working hours
    work_start: int
    work_end: int

    # Slot step (minutes)
    slot_step_min: int

    # How many days ahead to show
    days_ahead: int

    # Reminder (minutes before start) - scheduled only after admin confirms
    reminder_before_min: int

    # STO capacity / resources
    bays_count: int  # number of posts/lifts
    pending_expire_min: int  # auto-expire pending bookings

    # Work calendar
    working_days: list[int]  # 0=Mon .. 6=Sun
    break_start: str  # "HH:MM"
    break_end: str    # "HH:MM"


def _parse_int_list(s: str) -> list[int]:
    out: list[int] = []
    for part in (s or "").split(","):
        part = part.strip()
        if not part:
            continue
        try:
            out.append(int(part))
        except ValueError:
            continue
    return out


def _parse_working_days(s: str) -> list[int]:
    # e.g. "0,1,2,3,4,5"
    days = _parse_int_list(s)
    days = [d for d in days if 0 <= d <= 6]
    return days or [0, 1, 2, 3, 4, 5]  # default Mon-Sat


def get_settings() -> Settings:
    token = os.getenv("BOT_TOKEN", "").strip()
    if not token:
        raise RuntimeError("BOT_TOKEN is missing in .env")

    admin_ids = _parse_int_list(os.getenv("ADMIN_IDS", ""))
    tz_name = os.getenv("TZ", "Europe/Kyiv")
    tz = ZoneInfo(tz_name)

    db_path = os.getenv("DB_PATH", "data/booking.db")

    work_start = int(os.getenv("WORK_START", "9"))
    work_end = int(os.getenv("WORK_END", "19"))
    slot_step_min = int(os.getenv("SLOT_STEP_MIN", "30"))
    days_ahead = int(os.getenv("DAYS_AHEAD", "14"))

    reminder_before_min = int(os.getenv("REMINDER_BEFORE_MIN", "120"))

    bays_count = int(os.getenv("BAYS_COUNT", "2"))
    pending_expire_min = int(os.getenv("PENDING_EXPIRE_MIN", "60"))

    working_days = _parse_working_days(os.getenv("WORKING_DAYS", "0,1,2,3,4,5"))
    break_start = os.getenv("BREAK_START", "13:00").strip()
    break_end = os.getenv("BREAK_END", "14:00").strip()

    return Settings(
        bot_token=token,
        admin_ids=admin_ids,
        db_path=db_path,
        tz=tz,
        work_start=work_start,
        work_end=work_end,
        slot_step_min=slot_step_min,
        days_ahead=days_ahead,
        reminder_before_min=reminder_before_min,
        bays_count=bays_count,
        pending_expire_min=pending_expire_min,
        working_days=working_days,
        break_start=break_start,
        break_end=break_end,
    )
