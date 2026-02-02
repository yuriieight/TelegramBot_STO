from __future__ import annotations

import time
import json
from datetime import datetime, timedelta, date, time as dtime
from zoneinfo import ZoneInfo

from db import fetchall, fetchone, execute


def get_categories(con) -> list[str]:
    rows = fetchall(con, "SELECT DISTINCT category FROM services WHERE active=1 ORDER BY category")
    return [r["category"] for r in rows]


def get_services_by_category(con, category: str) -> list[dict]:
    return fetchall(
        con,
        "SELECT id, category, name, duration_min, price FROM services WHERE active=1 AND category=? ORDER BY id",
        (category,),
    )


def get_service(con, service_id: int) -> dict | None:
    return fetchone(con, "SELECT id, category, name, duration_min, price FROM services WHERE id=? AND active=1", (service_id,))


def get_mechanics(con) -> list[dict]:
    return fetchall(con, "SELECT id, name FROM mechanics WHERE active=1 ORDER BY id")


def get_mechanic(con, mechanic_id: int) -> dict | None:
    return fetchone(con, "SELECT id, name FROM mechanics WHERE id=? AND active=1", (mechanic_id,))


def _utc_ts_to_local(ts: int, tz: ZoneInfo) -> datetime:
    return datetime.fromtimestamp(ts, tz=ZoneInfo("UTC")).astimezone(tz)


def _parse_hm(hm: str) -> tuple[int, int]:
    try:
        h, m = hm.split(":")
        return int(h), int(m)
    except Exception:
        return 13, 0


def _overlaps(a_start: int, a_end: int, b_start: int, b_end: int) -> bool:
    return a_start < b_end and a_end > b_start


def list_available_times(
    con,
    tz: ZoneInfo,
    service_duration_min: int,
    target_date: date,
    work_start_h: int,
    work_end_h: int,
    step_min: int,
    bays_count: int,
    mechanic_id: int | None,
    working_days: list[int],
    break_start: str,
    break_end: str,
) -> list[str]:
    if target_date.weekday() not in set(working_days):
        return []

    start_local = datetime.combine(target_date, dtime(hour=work_start_h, minute=0), tzinfo=tz)
    end_local = datetime.combine(target_date, dtime(hour=work_end_h, minute=0), tzinfo=tz)

    day_start_utc = int(start_local.astimezone(ZoneInfo("UTC")).timestamp())
    day_end_utc = int(end_local.astimezone(ZoneInfo("UTC")).timestamp())

    busy = fetchall(
        con,
        "SELECT start_ts, end_ts, bay_id, mechanic_id FROM appointments "
        "WHERE status IN ('pending','confirmed') AND start_ts < ? AND end_ts > ?",
        (day_end_utc, day_start_utc),
    )

    now_utc = int(datetime.now(tz=ZoneInfo("UTC")).timestamp())

    bsh, bsm = _parse_hm(break_start)
    beh, bem = _parse_hm(break_end)
    break_start_local = datetime.combine(target_date, dtime(hour=bsh, minute=bsm), tzinfo=tz)
    break_end_local = datetime.combine(target_date, dtime(hour=beh, minute=bem), tzinfo=tz)

    times: list[str] = []
    cur = start_local
    dur = timedelta(minutes=service_duration_min)
    step = timedelta(minutes=step_min)

    mechanics = get_mechanics(con)
    mech_ids = [m["id"] for m in mechanics]

    while cur + dur <= end_local:
        slot_start_utc = int(cur.astimezone(ZoneInfo("UTC")).timestamp())
        slot_end_utc = int((cur + dur).astimezone(ZoneInfo("UTC")).timestamp())

        if slot_start_utc <= now_utc:
            cur += step
            continue

        if cur < break_end_local and (cur + dur) > break_start_local:
            cur += step
            continue

        free_bay = None
        for bay in range(1, max(1, bays_count) + 1):
            occupied = any((b["bay_id"] == bay) and _overlaps(slot_start_utc, slot_end_utc, b["start_ts"], b["end_ts"]) for b in busy)
            if not occupied:
                free_bay = bay
                break
        if free_bay is None:
            cur += step
            continue

        if mechanic_id is not None:
            occupied = any((b["mechanic_id"] == mechanic_id) and _overlaps(slot_start_utc, slot_end_utc, b["start_ts"], b["end_ts"]) for b in busy)
            if occupied:
                cur += step
                continue
        else:
            if mech_ids:
                ok = False
                for mid in mech_ids:
                    occupied = any((b["mechanic_id"] == mid) and _overlaps(slot_start_utc, slot_end_utc, b["start_ts"], b["end_ts"]) for b in busy)
                    if not occupied:
                        ok = True
                        break
                if not ok:
                    cur += step
                    continue

        times.append(cur.strftime("%H:%M"))
        cur += step

    return times


def pick_resources(con, slot_start_utc: int, slot_end_utc: int, bays_count: int, mechanic_id: int | None):
    busy = fetchall(
        con,
        "SELECT start_ts, end_ts, bay_id, mechanic_id FROM appointments "
        "WHERE status IN ('pending','confirmed') AND start_ts < ? AND end_ts > ?",
        (slot_end_utc, slot_start_utc),
    )

    bay_choice = None
    for bay in range(1, max(1, bays_count) + 1):
        occupied = any((b["bay_id"] == bay) and _overlaps(slot_start_utc, slot_end_utc, b["start_ts"], b["end_ts"]) for b in busy)
        if not occupied:
            bay_choice = bay
            break
    if bay_choice is None:
        return None

    mech_choice = mechanic_id
    if mech_choice is None:
        mechanics = get_mechanics(con)
        mech_ids = [m["id"] for m in mechanics]
        if mech_ids:
            for mid in mech_ids:
                occupied = any((b["mechanic_id"] == mid) and _overlaps(slot_start_utc, slot_end_utc, b["start_ts"], b["end_ts"]) for b in busy)
                if not occupied:
                    mech_choice = mid
                    break
            if mech_choice is None:
                return None
        else:
            mech_choice = None
    else:
        occupied = any((b["mechanic_id"] == mech_choice) and _overlaps(slot_start_utc, slot_end_utc, b["start_ts"], b["end_ts"]) for b in busy)
        if occupied:
            return None

    return bay_choice, mech_choice


def create_pending_appointment(
    con,
    tz: ZoneInfo,
    user_id: int,
    name: str,
    phone: str,
    car_info: str,
    issue_text: str,
    photos: list[str],
    service_id: int,
    local_dt: datetime,
    duration_min: int,
    bays_count: int,
    mechanic_id: int | None,
    pending_expire_min: int,
) -> int | None:
    start_ts = int(local_dt.astimezone(ZoneInfo("UTC")).timestamp())
    end_ts = int((local_dt + timedelta(minutes=duration_min)).astimezone(ZoneInfo("UTC")).timestamp())
    created_ts = int(time.time())
    pending_expire_ts = created_ts + max(5, pending_expire_min) * 60

    res = pick_resources(con, start_ts, end_ts, bays_count=bays_count, mechanic_id=mechanic_id)
    if not res:
        return None
    bay_id, mech_id = res

    photos_json = json.dumps(photos[:3], ensure_ascii=False)

    try:
        appt_id = execute(
            con,
            "INSERT INTO appointments(user_id, user_name, phone, car_info, issue_text, photos_json, service_id, "
            "bay_id, mechanic_id, start_ts, end_ts, status, created_ts, pending_expire_ts, reminder_ts, reminder_sent) "
            "VALUES(?,?,?,?,?, ?, ?, ?, ?, ?, ?, 'pending', ?, ?, NULL, 0)",
            (user_id, name, phone, car_info, issue_text, photos_json, service_id, bay_id, mech_id, start_ts, end_ts, created_ts, pending_expire_ts),
        )
        return appt_id
    except Exception:
        return None


def get_appointment(con, tz: ZoneInfo, appt_id: int) -> dict | None:
    r = fetchone(
        con,
        "SELECT a.id, a.user_id, a.start_ts, a.end_ts, a.status, a.user_name, a.phone, a.car_info, a.issue_text, a.photos_json, "
        "a.bay_id, a.mechanic_id, m.name AS mechanic_name, "
        "s.category, s.name AS service_name, s.duration_min, s.price, a.reminder_ts, a.service_id "
        "FROM appointments a JOIN services s ON s.id=a.service_id "
        "LEFT JOIN mechanics m ON m.id=a.mechanic_id "
        "WHERE a.id=?",
        (appt_id,),
    )
    if not r:
        return None
    r["dt_local"] = _utc_ts_to_local(r["start_ts"], tz)
    try:
        r["photos"] = json.loads(r.get("photos_json") or "[]")
    except Exception:
        r["photos"] = []
    return r


def confirm_appointment(con, tz: ZoneInfo, appt_id: int, reminder_before_min: int) -> dict | None:
    appt = get_appointment(con, tz, appt_id)
    if not appt or appt["status"] != "pending":
        return None

    start_ts = appt["start_ts"]
    created_ts = int(time.time())
    reminder_ts = start_ts - reminder_before_min * 60
    if reminder_ts < created_ts:
        reminder_ts = None

    execute(con, "UPDATE appointments SET status='confirmed', pending_expire_ts=NULL, reminder_ts=? WHERE id=?", (reminder_ts, appt_id))
    return get_appointment(con, tz, appt_id)


def decline_appointment(con, appt_id: int) -> None:
    execute(con, "UPDATE appointments SET status='declined', pending_expire_ts=NULL WHERE id=?", (appt_id,))


def cancel_appointment(con, appt_id: int) -> bool:
    try:
        execute(con, "UPDATE appointments SET status='cancelled', pending_expire_ts=NULL WHERE id=?", (appt_id,))
        return True
    except Exception:
        return False


def expire_pending(con) -> list[int]:
    now_utc = int(time.time())
    rows = fetchall(
        con,
        "SELECT id FROM appointments WHERE status='pending' AND pending_expire_ts IS NOT NULL AND pending_expire_ts <= ?",
        (now_utc,),
    )
    ids = [r["id"] for r in rows]
    if ids:
        con.executemany("UPDATE appointments SET status='expired', pending_expire_ts=NULL WHERE id=?", [(i,) for i in ids])
        con.commit()
    return ids


def list_user_upcoming(con, tz: ZoneInfo, user_id: int) -> list[dict]:
    now_utc = int(datetime.now(tz=ZoneInfo("UTC")).timestamp())
    rows = fetchall(
        con,
        "SELECT a.id, a.start_ts, a.end_ts, a.status, s.category, s.name AS service_name, s.duration_min, s.price, "
        "a.user_name, a.phone, a.car_info, a.issue_text, a.photos_json, a.bay_id, a.mechanic_id, m.name AS mechanic_name "
        "FROM appointments a JOIN services s ON s.id=a.service_id "
        "LEFT JOIN mechanics m ON m.id=a.mechanic_id "
        "WHERE a.user_id=? AND a.status IN ('pending','confirmed') AND a.end_ts>? "
        "ORDER BY a.start_ts ASC",
        (user_id, now_utc),
    )
    for r in rows:
        r["dt_local"] = _utc_ts_to_local(r["start_ts"], tz)
        try:
            r["photos"] = json.loads(r.get("photos_json") or "[]")
        except Exception:
            r["photos"] = []
    return rows


def list_admin_range(con, tz: ZoneInfo, start_local: datetime, end_local: datetime, statuses: tuple[str, ...]) -> list[dict]:
    start_utc = int(start_local.astimezone(ZoneInfo("UTC")).timestamp())
    end_utc = int(end_local.astimezone(ZoneInfo("UTC")).timestamp())
    qmarks = ",".join(["?"] * len(statuses))
    rows = fetchall(
        con,
        f"SELECT a.id, a.start_ts, a.end_ts, a.status, s.category, s.name AS service_name, s.duration_min, s.price, "
        f"a.user_name, a.phone, a.car_info, a.issue_text, a.photos_json, a.bay_id, a.mechanic_id, m.name AS mechanic_name "
        f"FROM appointments a JOIN services s ON s.id=a.service_id "
        f"LEFT JOIN mechanics m ON m.id=a.mechanic_id "
        f"WHERE a.status IN ({qmarks}) AND a.start_ts>=? AND a.start_ts<? "
        f"ORDER BY a.start_ts ASC",
        (*statuses, start_utc, end_utc),
    )
    for r in rows:
        r["dt_local"] = _utc_ts_to_local(r["start_ts"], tz)
        try:
            r["photos"] = json.loads(r.get("photos_json") or "[]")
        except Exception:
            r["photos"] = []
    return rows


def list_pending_reminders(con) -> list[dict]:
    now_utc = int(datetime.now(tz=ZoneInfo('UTC')).timestamp())
    return fetchall(
        con,
        "SELECT id, user_id, reminder_ts FROM appointments "
        "WHERE status='confirmed' AND reminder_sent=0 AND reminder_ts IS NOT NULL AND reminder_ts > ?",
        (now_utc,),
    )


def mark_reminder_sent(con, appt_id: int) -> None:
    execute(con, "UPDATE appointments SET reminder_sent=1 WHERE id=?", (appt_id,))


def delete_user_data(con, user_id: int) -> int:
    row = fetchone(con, "SELECT COUNT(*) AS n FROM appointments WHERE user_id=?", (user_id,))
    n = int(row["n"]) if row else 0
    execute(con, "DELETE FROM appointments WHERE user_id=?", (user_id,))
    return n
