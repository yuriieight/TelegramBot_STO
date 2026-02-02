from __future__ import annotations

import os
import sqlite3
from typing import Any, Iterable


def connect(db_path: str) -> sqlite3.Connection:
    os.makedirs(os.path.dirname(db_path), exist_ok=True)
    con = sqlite3.connect(db_path, check_same_thread=False)
    con.row_factory = sqlite3.Row
    return con


SCHEMA = '''
CREATE TABLE IF NOT EXISTS services (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  category TEXT NOT NULL DEFAULT 'Інше',
  name TEXT NOT NULL,
  duration_min INTEGER NOT NULL,
  price TEXT NOT NULL DEFAULT '',
  active INTEGER NOT NULL DEFAULT 1
);

CREATE TABLE IF NOT EXISTS mechanics (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  name TEXT NOT NULL,
  active INTEGER NOT NULL DEFAULT 1
);

CREATE TABLE IF NOT EXISTS appointments (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  user_id INTEGER NOT NULL,
  user_name TEXT NOT NULL,
  phone TEXT NOT NULL,
  car_info TEXT NOT NULL,
  issue_text TEXT NOT NULL DEFAULT '',
  photos_json TEXT NOT NULL DEFAULT '[]',

  service_id INTEGER NOT NULL,

  bay_id INTEGER NOT NULL,         -- 1..BAYS_COUNT
  mechanic_id INTEGER,             -- nullable

  start_ts INTEGER NOT NULL,
  end_ts INTEGER NOT NULL,

  status TEXT NOT NULL DEFAULT 'pending',  -- pending/confirmed/cancelled/declined/expired

  created_ts INTEGER NOT NULL,
  pending_expire_ts INTEGER,       -- for pending only
  reminder_ts INTEGER,
  reminder_sent INTEGER NOT NULL DEFAULT 0,

  FOREIGN KEY(service_id) REFERENCES services(id),
  FOREIGN KEY(mechanic_id) REFERENCES mechanics(id)
);

CREATE INDEX IF NOT EXISTS idx_appt_start ON appointments(start_ts);
CREATE INDEX IF NOT EXISTS idx_appt_user ON appointments(user_id);
CREATE INDEX IF NOT EXISTS idx_appt_status ON appointments(status);
'''


DEFAULT_SERVICES = [
    ("Діагностика", "Діагностика (комп'ютерна)", 30, "від 400 грн"),
    ("ТО", "Заміна масла та фільтра", 60, "від 600 грн"),
    ("Ходова", "Заміна гальмівних колодок", 120, "від 1200 грн"),
    ("Шини", "Шиномонтаж (комплект)", 60, "від 800 грн"),
    ("Ходова", "Розвал-сходження", 60, "від 900 грн"),
    ("ТО", "Планове ТО", 120, "від 1500 грн"),
    ("Електрика", "Діагностика електрики", 60, "від 700 грн"),
]


DEFAULT_MECHANICS = [
    ("Іван",),
    ("Олег",),
    ("Андрій",),
]


def init_db(con: sqlite3.Connection) -> None:
    con.executescript(SCHEMA)
    con.commit()

    cur = con.execute("SELECT COUNT(*) AS c FROM services")
    if int(cur.fetchone()["c"]) == 0:
        con.executemany(
            "INSERT INTO services(category, name, duration_min, price, active) VALUES(?,?,?,?,1)",
            DEFAULT_SERVICES,
        )
        con.commit()

    cur = con.execute("SELECT COUNT(*) AS c FROM mechanics")
    if int(cur.fetchone()["c"]) == 0:
        con.executemany(
            "INSERT INTO mechanics(name, active) VALUES(?,1)",
            DEFAULT_MECHANICS,
        )
        con.commit()


def fetchall(con: sqlite3.Connection, sql: str, params: Iterable[Any] = ()) -> list[dict]:
    cur = con.execute(sql, params)
    return [dict(r) for r in cur.fetchall()]


def fetchone(con: sqlite3.Connection, sql: str, params: Iterable[Any] = ()) -> dict | None:
    cur = con.execute(sql, params)
    row = cur.fetchone()
    return dict(row) if row else None


def execute(con: sqlite3.Connection, sql: str, params: Iterable[Any] = ()) -> int:
    cur = con.execute(sql, params)
    con.commit()
    return int(cur.lastrowid)
