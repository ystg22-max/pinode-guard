"""PiNode Guard — SQLite storage: settings, samples, events and last state.

Everything lives in one file under DATA_DIR (/data in Docker, ./data natively).
No ORM, no dependency: samples are one row per check, which makes the uptime
window a single indexed COUNT.
"""

from __future__ import annotations

import json
import os
import sqlite3
import threading
import time
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional, Tuple

DATA_DIR = Path(os.environ.get("DATA_DIR", "./data"))
DB_PATH = DATA_DIR / "guard.db"
LOCK = threading.RLock()

from . import __version__

VERSION = __version__

# Settings the dashboard may change, with the value used before anything is set.
# The environment (the SoloHost install form) fills these on every start unless
# the dashboard itself saved that key.
DEFAULTS: Dict[str, str] = {
    "node_name": "My Pi Node",
    "node_api_url": "http://host.docker.internal:31401",
    "port_range": "31400-31409",
    "required_ports": "31400,31401",
    "interval": "60",
    "network": "mainnet",
    "reference_url": "",
    "ip_override": "",
    "local_probe_host": "host.docker.internal",
    "sync_max_lag": "5",
    "cpu_alert": "90",
    "mem_alert": "85",
    "disk_alert": "90",
    "telegram_token": "",
    "telegram_chat": "",
    "discord_url": "",
    "custom_url": "",
    "repeat_minutes": "30",
    "alert_lang": "en",
    "shop_url": "https://github.com/ystg22-max/zerofee-local-shop",
    "tip_url": "https://ko-fi.com/studiolimai",
    "banner_url": "https://www.fiverr.com/s/p3lgwDR",
}

# install-form variable  ->  settings key
ENV_MAP: Dict[str, str] = {
    "NODE_NAME": "node_name",
    "NODE_API_URL": "node_api_url",
    "PORT_RANGE": "port_range",
    "REQUIRED_PORTS": "required_ports",
    "CHECK_INTERVAL": "interval",
    "NETWORK": "network",
    "REFERENCE_URL": "reference_url",
    "PUBLIC_IP_OVERRIDE": "ip_override",
    "LOCAL_PROBE_HOST": "local_probe_host",
    "SYNC_MAX_LAG": "sync_max_lag",
    "CPU_ALERT": "cpu_alert",
    "MEM_ALERT": "mem_alert",
    "DISK_ALERT": "disk_alert",
    "TELEGRAM_BOT_TOKEN": "telegram_token",
    "TELEGRAM_CHAT_ID": "telegram_chat",
    "DISCORD_WEBHOOK_URL": "discord_url",
    "CUSTOM_WEBHOOK_URL": "custom_url",
    "ALERT_REPEAT_MINUTES": "repeat_minutes",
    "ALERT_LANG": "alert_lang",
    "SHOP_URL": "shop_url",
    "TIP_URL": "tip_url",
    "BANNER_URL": "banner_url",
}

SECRET_KEYS = ("telegram_token", "discord_url", "custom_url")

SCHEMA = """
CREATE TABLE IF NOT EXISTS settings (
    key    TEXT PRIMARY KEY,
    value  TEXT NOT NULL,
    source TEXT NOT NULL DEFAULT 'env'   -- 'env' = install form, 'user' = dashboard
);
CREATE TABLE IF NOT EXISTS samples (
    ts          REAL PRIMARY KEY,
    cpu         REAL,
    mem         REAL,
    disk        REAL,
    ports_open  INTEGER,
    ports_total INTEGER,
    ports_ok    INTEGER,
    node_ok     INTEGER,
    sync_ok     INTEGER,
    lag         INTEGER,
    healthy     INTEGER,
    state       TEXT
);
CREATE TABLE IF NOT EXISTS events (
    id       INTEGER PRIMARY KEY AUTOINCREMENT,
    ts       INTEGER NOT NULL,
    kind     TEXT NOT NULL,
    severity TEXT NOT NULL,
    target   TEXT,
    detail   TEXT
);
CREATE INDEX IF NOT EXISTS events_ts ON events (ts DESC);
CREATE TABLE IF NOT EXISTS state (
    key   TEXT PRIMARY KEY,
    value TEXT NOT NULL
);
"""

_conn: Optional[sqlite3.Connection] = None


def _db() -> sqlite3.Connection:
    global _conn
    if _conn is None:
        DATA_DIR.mkdir(parents=True, exist_ok=True)
        _conn = sqlite3.connect(DB_PATH, check_same_thread=False, timeout=15)
        _conn.row_factory = sqlite3.Row
        _conn.execute("PRAGMA journal_mode=WAL")
        _conn.execute("PRAGMA synchronous=NORMAL")
    return _conn


def init() -> None:
    with LOCK:
        db = _db()
        db.executescript(SCHEMA)
        db.commit()
        apply_env_defaults()


def apply_env_defaults() -> None:
    """Install-form values refresh every start; dashboard-saved keys are kept."""
    with LOCK:
        db = _db()
        rows = {r["key"]: r for r in db.execute("SELECT key, value, source FROM settings")}
        for env_key, setting_key in ENV_MAP.items():
            value = os.environ.get(env_key)
            if value is None:
                continue
            row = rows.get(setting_key)
            if row is not None and row["source"] == "user":
                continue
            db.execute(
                "INSERT INTO settings (key, value, source) VALUES (?, ?, 'env') "
                "ON CONFLICT(key) DO UPDATE SET value=excluded.value, source='env'",
                (setting_key, str(value)),
            )
        for key, value in DEFAULTS.items():
            if key not in rows:
                db.execute(
                    "INSERT OR IGNORE INTO settings (key, value, source) VALUES (?, ?, 'env')",
                    (key, value),
                )
        db.commit()


def get_settings() -> Dict[str, str]:
    with LOCK:
        out = dict(DEFAULTS)
        for row in _db().execute("SELECT key, value FROM settings"):
            out[row["key"]] = row["value"]
        return out


def set_settings(values: Dict[str, Any]) -> Dict[str, str]:
    with LOCK:
        db = _db()
        for key, value in values.items():
            if key not in DEFAULTS:
                continue
            db.execute(
                "INSERT INTO settings (key, value, source) VALUES (?, ?, 'user') "
                "ON CONFLICT(key) DO UPDATE SET value=excluded.value, source='user'",
                (key, str(value)),
            )
        db.commit()
        return get_settings()


def public_settings() -> Dict[str, Any]:
    """Settings safe to hand the browser: secrets reduced to a yes/no plus a hint."""
    s = get_settings()
    out: Dict[str, Any] = {k: v for k, v in s.items() if k not in SECRET_KEYS}
    tg = s.get("telegram_token", "")
    dc = s.get("discord_url", "")
    cu = s.get("custom_url", "")
    out["telegram_configured"] = bool(tg and s.get("telegram_chat"))
    out["telegram_token_hint"] = ("…" + tg[-4:]) if len(tg) >= 8 else ("set" if tg else "")
    out["discord_configured"] = bool(dc)
    out["discord_host"] = _host(dc)
    out["custom_configured"] = bool(cu)
    out["custom_host"] = _host(cu)
    return out


def _host(url: str) -> str:
    if not url:
        return ""
    try:
        from urllib.parse import urlparse
        parsed = urlparse(url)
        return parsed.hostname or ""
    except Exception:
        return ""


# ---------- samples ----------

def add_sample(ts: float, cpu: float, mem: float, disk: float, ports_open: int,
               ports_total: int, ports_ok: bool, node_ok: bool, sync_ok: bool,
               lag: Optional[int], healthy: bool, state: str) -> None:
    with LOCK:
        db = _db()
        db.execute(
            "INSERT OR REPLACE INTO samples (ts, cpu, mem, disk, ports_open, ports_total,"
            " ports_ok, node_ok, sync_ok, lag, healthy, state) VALUES (?,?,?,?,?,?,?,?,?,?,?,?)",
            (float(ts), float(cpu), float(mem), float(disk), int(ports_open), int(ports_total),
             1 if ports_ok else 0, 1 if node_ok else 0, 1 if sync_ok else 0,
             int(lag) if lag is not None else None, 1 if healthy else 0, state),
        )
        db.commit()


def samples_since(ts: float) -> List[sqlite3.Row]:
    with LOCK:
        return list(_db().execute(
            "SELECT ts, cpu, mem, disk, ports_open, ports_total, healthy, state "
            "FROM samples WHERE ts >= ? ORDER BY ts", (float(ts),)))


def latest_sample() -> Optional[sqlite3.Row]:
    with LOCK:
        rows = list(_db().execute("SELECT * FROM samples ORDER BY ts DESC LIMIT 1"))
        return rows[0] if rows else None


def prune(days: int = 8) -> int:
    cutoff = time.time() - days * 86400
    with LOCK:
        db = _db()
        cur = db.execute("DELETE FROM samples WHERE ts < ?", (cutoff,))
        db.execute(
            "DELETE FROM events WHERE id NOT IN (SELECT id FROM events ORDER BY id DESC LIMIT 5000)"
        )
        db.commit()
        return cur.rowcount


def uptime(seconds: int) -> Dict[str, Any]:
    """Healthy share of the samples inside the window, plus the window's samples."""
    since = time.time() - seconds
    with LOCK:
        row = _db().execute(
            "SELECT COUNT(*) AS n, SUM(healthy) AS ok, MIN(ts) AS first, MAX(ts) AS last "
            "FROM samples WHERE ts >= ?", (since,)).fetchone()
    n = int(row["n"] or 0)
    ok = int(row["ok"] or 0)
    return {
        "samples": n,
        "healthy": ok,
        "pct": round(ok / n * 100, 2) if n else None,
        "first": row["first"],
        "last": row["last"],
        "window_seconds": seconds,
    }


def timeline(seconds: int, buckets: int) -> List[Dict[str, Any]]:
    """Healthy share per fixed bucket, oldest first; empty buckets are null."""
    now = time.time()
    start = int(now - seconds)
    width = max(1, seconds // buckets)
    grid = [{"ts": start + i * width, "samples": 0, "healthy": 0, "pct": None} for i in range(buckets)]
    with LOCK:
        rows = list(_db().execute(
            "SELECT ts, healthy FROM samples WHERE ts >= ? ORDER BY ts", (start,)))
    for row in rows:
        idx = int((int(row["ts"]) - start) // width)
        idx = min(buckets - 1, max(0, idx))
        cell = grid[idx]
        cell["samples"] += 1
        cell["healthy"] += int(row["healthy"] or 0)
    for cell in grid:
        if cell["samples"]:
            cell["pct"] = round(cell["healthy"] / cell["samples"] * 100, 1)
    return grid


# ---------- events ----------

def add_event(kind: str, severity: str, target: str = "", detail: Optional[Dict[str, Any]] = None,
              ts: Optional[int] = None) -> int:
    with LOCK:
        db = _db()
        cur = db.execute(
            "INSERT INTO events (ts, kind, severity, target, detail) VALUES (?,?,?,?,?)",
            (int(ts or time.time()), kind, severity, target,
             json.dumps(detail, ensure_ascii=False) if detail else None),
        )
        db.commit()
        return int(cur.lastrowid)


def events(limit: int = 40, kind: Optional[str] = None) -> List[Dict[str, Any]]:
    with LOCK:
        if kind:
            rows = list(_db().execute(
                "SELECT * FROM events WHERE kind = ? ORDER BY id DESC LIMIT ?", (kind, limit)))
        else:
            rows = list(_db().execute(
                "SELECT * FROM events ORDER BY id DESC LIMIT ?", (limit,)))
    out = []
    for row in rows:
        item = {k: row[k] for k in ("id", "ts", "kind", "severity", "target")}
        try:
            item["detail"] = json.loads(row["detail"]) if row["detail"] else {}
        except ValueError:
            item["detail"] = {}
        out.append(item)
    return out


# ---------- last state ----------

def get_state(key: str = "last") -> Dict[str, Any]:
    with LOCK:
        rows = list(_db().execute("SELECT value FROM state WHERE key = ?", (key,)))
    if not rows:
        return {}
    try:
        return json.loads(rows[0]["value"])
    except ValueError:
        return {}


def set_state(value: Dict[str, Any], key: str = "last") -> None:
    with LOCK:
        db = _db()
        db.execute(
            "INSERT INTO state (key, value) VALUES (?, ?) "
            "ON CONFLICT(key) DO UPDATE SET value=excluded.value",
            (key, json.dumps(value, ensure_ascii=False)),
        )
        db.commit()


def stats() -> Dict[str, Any]:
    with LOCK:
        db = _db()
        counts = db.execute(
            "SELECT (SELECT COUNT(*) FROM events) AS events,"
            " (SELECT COUNT(*) FROM samples) AS samples").fetchone()
    last = latest_sample()
    return {
        "events": int(counts["events"]),
        "samples": int(counts["samples"]),
        "first_sample": first_sample_ts(),
        "last_sample": last["ts"] if last else None,
        "version": VERSION,
    }


def first_sample_ts() -> Optional[int]:
    with LOCK:
        row = _db().execute("SELECT MIN(ts) AS ts FROM samples").fetchone()
    return row["ts"] if row and row["ts"] is not None else None
