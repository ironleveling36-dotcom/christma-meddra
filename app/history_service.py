"""Site-wide search history: one shared list for every visitor (no user ids, no IPs).

Stores the search text plus a counter and last-seen time in SQLite.
Path comes from HISTORY_DB_PATH (default data/history.db). On ephemeral hosts
(e.g. Render free) the file resets on redeploy; point HISTORY_DB_PATH at a
persistent disk if you need it to survive.
"""
import os
import sqlite3
import threading
import time

HERE = os.path.dirname(os.path.abspath(__file__))
DB_PATH = os.getenv("HISTORY_DB_PATH", os.path.join(HERE, "..", "data", "history.db"))
MAX_TERM = 200

_lock = threading.Lock()
_conn: sqlite3.Connection | None = None


def _db() -> sqlite3.Connection:
    global _conn
    if _conn is None:
        os.makedirs(os.path.dirname(os.path.abspath(DB_PATH)), exist_ok=True)
        _conn = sqlite3.connect(DB_PATH, check_same_thread=False)
        _conn.execute(
            "CREATE TABLE IF NOT EXISTS searches ("
            " key TEXT PRIMARY KEY, term TEXT NOT NULL,"
            " count INTEGER NOT NULL DEFAULT 0, last INTEGER NOT NULL)"
        )
        _conn.execute("CREATE INDEX IF NOT EXISTS idx_searches_last ON searches(last)")
        _conn.execute("CREATE INDEX IF NOT EXISTS idx_searches_count ON searches(count)")
        _conn.commit()
    return _conn


def record(term: str) -> None:
    clean = " ".join((term or "").split())[:MAX_TERM]
    if not clean:
        return
    key = clean.lower()
    now_ms = int(time.time() * 1000)
    with _lock:
        c = _db()
        c.execute(
            "INSERT INTO searches (key, term, count, last) VALUES (?, ?, 1, ?) "
            "ON CONFLICT(key) DO UPDATE SET count = count + 1, last = excluded.last, term = excluded.term",
            (key, clean, now_ms),
        )
        c.commit()


def _rows(sql: str, n: int) -> list[dict]:
    with _lock:
        cur = _db().execute(sql + " LIMIT ?", (n,))
        return [{"term": t, "count": cnt, "last": last} for t, cnt, last in cur.fetchall()]


def recent(n: int = 15) -> list[dict]:
    return _rows("SELECT term, count, last FROM searches ORDER BY last DESC", n)


def popular(n: int = 10) -> list[dict]:
    return _rows("SELECT term, count, last FROM searches ORDER BY count DESC, last DESC", n)


def total() -> int:
    with _lock:
        return _db().execute("SELECT COUNT(*) FROM searches").fetchone()[0]


def snapshot(n_recent: int = 15, n_popular: int = 10) -> dict:
    return {"recent": recent(n_recent), "popular": popular(n_popular), "total": total()}
