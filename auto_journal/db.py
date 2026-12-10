"""SQLite 持久层：WAL、线程本地连接、批量写入与统计查询。"""
from __future__ import annotations

import json
import os
import sqlite3
import threading
import time
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import Any, Iterable

from .utils import day_to_date, now_ts, today_str, ts_to_day

SCHEMA = [
    """
    CREATE TABLE IF NOT EXISTS activity_minutes (
        minute INTEGER PRIMARY KEY,
        day TEXT NOT NULL,
        active_seconds INTEGER NOT NULL DEFAULT 0,
        idle_seconds INTEGER NOT NULL DEFAULT 0,
        keystrokes INTEGER NOT NULL DEFAULT 0
    )
    """,
    "CREATE INDEX IF NOT EXISTS idx_activity_day ON activity_minutes(day)",
    """
    CREATE TABLE IF NOT EXISTS window_sessions (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        start_ts INTEGER NOT NULL,
        end_ts INTEGER NOT NULL,
        seconds INTEGER NOT NULL,
        day TEXT NOT NULL,
        app TEXT,
        exe TEXT,
        title TEXT,
        category TEXT,
        is_private INTEGER DEFAULT 0
    )
    """,
    "CREATE INDEX IF NOT EXISTS idx_window_day ON window_sessions(day)",
    "CREATE INDEX IF NOT EXISTS idx_window_start ON window_sessions(start_ts)",
    """
    CREATE TABLE IF NOT EXISTS music_plays (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        start_ts INTEGER NOT NULL,
        end_ts INTEGER NOT NULL,
        seconds INTEGER NOT NULL,
        day TEXT NOT NULL,
        app TEXT,
        title TEXT,
        artist TEXT,
        song TEXT
    )
    """,
    "CREATE INDEX IF NOT EXISTS idx_music_day ON music_plays(day)",
    "CREATE INDEX IF NOT EXISTS idx_music_start ON music_plays(start_ts)",
    """
    CREATE TABLE IF NOT EXISTS screenshots (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        path TEXT NOT NULL UNIQUE,
        ts INTEGER NOT NULL,
        day TEXT NOT NULL,
        folder TEXT,
        size INTEGER DEFAULT 0
    )
    """,
    "CREATE INDEX IF NOT EXISTS idx_shot_day ON screenshots(day)",
    """
    CREATE TABLE IF NOT EXISTS clipboard_items (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        ts INTEGER NOT NULL,
        day TEXT NOT NULL,
        text TEXT NOT NULL,
        hash TEXT NOT NULL UNIQUE,
        app TEXT,
        title TEXT
    )
    """,
    "CREATE INDEX IF NOT EXISTS idx_clip_day ON clipboard_items(day)",
    """
    CREATE TABLE IF NOT EXISTS weather (
        day TEXT PRIMARY KEY,
        fetched_ts INTEGER,
        payload TEXT,
        summary TEXT,
        temp_max REAL,
        temp_min REAL,
        code INTEGER
    )
    """,
    """
    CREATE TABLE IF NOT EXISTS journals (
        day TEXT PRIMARY KEY,
        path TEXT,
        cover TEXT,
        title TEXT,
        mood TEXT,
        mood_score INTEGER,
        summary TEXT,
        tags TEXT,
        data TEXT,
        created_ts INTEGER,
        status TEXT DEFAULT 'ok',
        error TEXT
    )
    """,
    "CREATE INDEX IF NOT EXISTS idx_journal_created ON journals(created_ts)",
    """
    CREATE TABLE IF NOT EXISTS reports (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        kind TEXT NOT NULL,
        period TEXT NOT NULL,
        path TEXT,
        created_ts INTEGER,
        mood_score INTEGER,
        data TEXT,
        UNIQUE(kind, period)
    )
    """,
    "CREATE INDEX IF NOT EXISTS idx_report_kind ON reports(kind, period)",
    """
    CREATE TABLE IF NOT EXISTS achievements (
        code TEXT PRIMARY KEY,
        earned_ts INTEGER,
        meta TEXT
    )
    """,
    """
    CREATE TABLE IF NOT EXISTS job_runs (
        job TEXT NOT NULL,
        run_key TEXT NOT NULL,
        ts INTEGER,
        PRIMARY KEY (job, run_key)
    )
    """,
    """
    CREATE TABLE IF NOT EXISTS capsules (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        created_ts INTEGER,
        open_day TEXT,
        content TEXT,
        opened INTEGER DEFAULT 0,
        opened_ts INTEGER
    )
    """,
    "CREATE INDEX IF NOT EXISTS idx_capsule_open ON capsules(open_day, opened)",
    """
    CREATE TABLE IF NOT EXISTS app_meta (
        key TEXT PRIMARY KEY,
        value TEXT
    )
    """,
]


def _row_to_dict(row: sqlite3.Row | None) -> dict[str, Any] | None:
    return dict(row) if row is not None else None


class Database:
    def __init__(self, path: Path):
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self._local = threading.local()
        self._schema_lock = threading.Lock()
        self._initialized = False
        self._init_schema()

    # ------------------------------------------------------------------
    # 连接
    # ------------------------------------------------------------------
    def conn(self) -> sqlite3.Connection:
        c: sqlite3.Connection | None = getattr(self._local, "conn", None)
        if c is None:
            c = sqlite3.connect(str(self.path), timeout=30, check_same_thread=True)
            c.row_factory = sqlite3.Row
            c.execute("PRAGMA journal_mode=WAL")
            c.execute("PRAGMA synchronous=NORMAL")
            c.execute("PRAGMA busy_timeout=30000")
            c.execute("PRAGMA cache_size=-8000")
            c.execute("PRAGMA temp_store=MEMORY")
            self._local.conn = c
        return c

    def _init_schema(self) -> None:
        with self._schema_lock:
            if self._initialized:
                return
            conn = self.conn()
            with conn:
                for statement in SCHEMA:
                    conn.execute(statement)
            self._initialized = True

    def close(self) -> None:
        conn = getattr(self._local, "conn", None)
        if conn is not None:
            try:
                conn.close()
            finally:
                self._local.conn = None

    # ------------------------------------------------------------------
    # 通用
    # ------------------------------------------------------------------
    def execute(self, sql: str, params: Iterable[Any] = ()) -> int:
        with self.conn() as c:
            cur = c.execute(sql, tuple(params))
            return cur.rowcount

    def fetch_all(self, sql: str, params: Iterable[Any] = ()) -> list[dict[str, Any]]:
        cur = self.conn().execute(sql, tuple(params))
        return [dict(r) for r in cur.fetchall()]

    def fetch_one(self, sql: str, params: Iterable[Any] = ()) -> dict[str, Any] | None:
        cur = self.conn().execute(sql, tuple(params))
        return _row_to_dict(cur.fetchone())

    def fetch_value(self, sql: str, params: Iterable[Any] = (), default: Any = None) -> Any:
        row = self.conn().execute(sql, tuple(params)).fetchone()
        if row is None:
            return default
        return row[0] if row[0] is not None else default

    # ------------------------------------------------------------------
    # 采集数据
    # ------------------------------------------------------------------
    def add_activity_batch(self, batches: Iterable[tuple[int, str, int, int, int]]) -> None:
        rows = list(batches)
        if not rows:
            return
        with self.conn() as c:
            c.executemany(
                """
                INSERT INTO activity_minutes(minute, day, active_seconds, idle_seconds, keystrokes)
                VALUES(?,?,?,?,?)
                ON CONFLICT(minute) DO UPDATE SET
                    active_seconds = active_seconds + excluded.active_seconds,
                    idle_seconds = idle_seconds + excluded.idle_seconds,
                    keystrokes = keystrokes + excluded.keystrokes
                """,
                rows,
            )

    def add_window_session(
        self,
        start_ts: int,
        end_ts: int,
        app: str,
        exe: str,
        title: str,
        category: str,
        is_private: bool = False,
    ) -> int:
        return self._add_split_session(
            "window_sessions",
            start_ts,
            end_ts,
            [app or "", exe or "", (title or "")[:300], category or "其他", 1 if is_private else 0],
        )

    def add_music_session(
        self, start_ts: int, end_ts: int, app: str, title: str, artist: str, song: str
    ) -> int:
        return self._add_split_session(
            "music_plays",
            start_ts,
            end_ts,
            [app or "", title or "", artist or "", song or ""],
        )

    def _add_split_session(self, table: str, start_ts: int, end_ts: int, extra: list[Any]) -> int:
        if end_ts <= start_ts:
            return 0
        if table == "window_sessions":
            columns = "(start_ts,end_ts,seconds,day,app,exe,title,category,is_private)"
        else:
            columns = "(start_ts,end_ts,seconds,day,app,title,artist,song)"
        inserted = 0
        cursor = start_ts
        with self.conn() as c:
            while cursor < end_ts:
                day = ts_to_day(cursor)
                d = day_to_date(day)
                next_midnight = int(datetime(d.year, d.month, d.day).timestamp()) + 86400
                seg_end = min(end_ts, next_midnight)
                seconds = max(0, seg_end - cursor)
                if seconds > 0:
                    c.execute(
                        f"INSERT INTO {table} {columns} VALUES(?,?,?,?,{','.join('?' * len(extra))})",
                        [cursor, seg_end, seconds, day] + extra,
                    )
                    inserted += 1
                cursor = seg_end
        return inserted

    def add_screenshot(self, path: str, ts: int, folder: str, size: int) -> bool:
        with self.conn() as c:
            cur = c.execute(
                "INSERT OR IGNORE INTO screenshots(path, ts, day, folder, size) VALUES(?,?,?,?,?)",
                (path, int(ts), ts_to_day(ts), folder, int(size)),
            )
            return cur.rowcount > 0

    def add_clipboard(self, ts: int, text: str, hash_value: str, app: str, title: str) -> bool:
        with self.conn() as c:
            cur = c.execute(
                "INSERT OR IGNORE INTO clipboard_items(ts, day, text, hash, app, title) VALUES(?,?,?,?,?,?)",
                (int(ts), ts_to_day(ts), text, hash_value, app or "", title or ""),
            )
            return cur.rowcount > 0

    def set_weather(
        self,
        day: str,
        payload: dict[str, Any],
        summary: str,
        temp_max: float | None,
        temp_min: float | None,
        code: int | None,
    ) -> None:
        with self.conn() as c:
            c.execute(
                """
                INSERT INTO weather(day, fetched_ts, payload, summary, temp_max, temp_min, code)
                VALUES(?,?,?,?,?,?,?)
                ON CONFLICT(day) DO UPDATE SET
                    fetched_ts=excluded.fetched_ts, payload=excluded.payload,
                    summary=excluded.summary, temp_max=excluded.temp_max,
                    temp_min=excluded.temp_min, code=excluded.code
                """,
                (
                    day,
                    now_ts(),
                    json.dumps(payload, ensure_ascii=False),
                    summary,
                    temp_max,
                    temp_min,
                    code,
                ),
            )

    def get_weather(self, day: str) -> dict[str, Any] | None:
        row = self.fetch_one("SELECT * FROM weather WHERE day=?", (day,))
        if not row:
            return None
        try:
            row["payload"] = json.loads(row.get("payload") or "{}")
        except Exception:
            row["payload"] = {}
        return row

    # ------------------------------------------------------------------
    # 手账 / 报告
    # ------------------------------------------------------------------
    def upsert_journal(
        self,
        day: str,
        path: str,
        cover: str | None,
        title: str,
        mood: str,
        mood_score: int,
        summary: str,
        tags: list[str],
        data: dict[str, Any],
        status: str = "ok",
        error: str = "",
    ) -> None:
        with self.conn() as c:
            c.execute(
                """
                INSERT INTO journals(day, path, cover, title, mood, mood_score, summary, tags, data, created_ts, status, error)
                VALUES(?,?,?,?,?,?,?,?,?,?,?,?)
                ON CONFLICT(day) DO UPDATE SET
                    path=excluded.path, cover=excluded.cover, title=excluded.title,
                    mood=excluded.mood, mood_score=excluded.mood_score,
                    summary=excluded.summary, tags=excluded.tags, data=excluded.data,
                    created_ts=excluded.created_ts, status=excluded.status, error=excluded.error
                """,
                (
                    day,
                    path,
                    cover or "",
                    title or "",
                    mood or "",
                    int(mood_score or 0),
                    summary or "",
                    json.dumps(tags, ensure_ascii=False),
                    json.dumps(data, ensure_ascii=False),
                    now_ts(),
                    status,
                    error or "",
                ),
            )

    @staticmethod
    def _parse_journal(row: dict[str, Any] | None) -> dict[str, Any] | None:
        if not row:
            return None
        try:
            row["tags"] = json.loads(row.get("tags") or "[]")
        except Exception:
            row["tags"] = []
        try:
            row["extra"] = json.loads(row.get("data") or "{}")
        except Exception:
            row["extra"] = {}
        return row

    def get_journal(self, day: str) -> dict[str, Any] | None:
        return self._parse_journal(
            self.fetch_one("SELECT * FROM journals WHERE day=?", (day,))
        )

    def list_journals(self, month: str | None = None, limit: int = 400) -> list[dict[str, Any]]:
        if month:
            rows = self.fetch_all(
                "SELECT * FROM journals WHERE day LIKE ? ORDER BY day DESC LIMIT ?",
                (month + "%", limit),
            )
        else:
            rows = self.fetch_all(
                "SELECT * FROM journals ORDER BY day DESC LIMIT ?", (limit,)
            )
        return [self._parse_journal(r) for r in rows if r]  # type: ignore[list-item]

    def journal_months(self) -> list[str]:
        rows = self.fetch_all(
            "SELECT DISTINCT substr(day,1,7) AS month FROM journals ORDER BY month DESC"
        )
        return [r["month"] for r in rows if r.get("month")]

    def set_journal_error(self, day: str, error: str) -> None:
        with self.conn() as c:
            c.execute(
                """
                INSERT INTO journals(day, path, status, error, created_ts)
                VALUES(?, '', 'error', ?, ?)
                ON CONFLICT(day) DO UPDATE SET status='error', error=excluded.error,
                    created_ts=excluded.created_ts
                """,
                (day, error[:1000], now_ts()),
            )

    def upsert_report(
        self,
        kind: str,
        period: str,
        path: str,
        mood_score: int | float | None,
        data: dict[str, Any],
    ) -> None:
        with self.conn() as c:
            c.execute(
                """
                INSERT INTO reports(kind, period, path, created_ts, mood_score, data)
                VALUES(?,?,?,?,?,?)
                ON CONFLICT(kind, period) DO UPDATE SET
                    path=excluded.path, created_ts=excluded.created_ts,
                    mood_score=excluded.mood_score, data=excluded.data
                """,
                (
                    kind,
                    period,
                    path,
                    now_ts(),
                    int(mood_score or 0),
                    json.dumps(data, ensure_ascii=False),
                ),
            )

    @staticmethod
    def _parse_report(row: dict[str, Any] | None) -> dict[str, Any] | None:
        if not row:
            return None
        try:
            row["extra"] = json.loads(row.get("data") or "{}")
        except Exception:
            row["extra"] = {}
        return row

    def get_report(self, kind: str, period: str) -> dict[str, Any] | None:
        return self._parse_report(
            self.fetch_one(
                "SELECT * FROM reports WHERE kind=? AND period=?", (kind, period)
            )
        )

    def list_reports(self, kind: str | None = None, limit: int = 100) -> list[dict[str, Any]]:
        if kind:
            rows = self.fetch_all(
                "SELECT * FROM reports WHERE kind=? ORDER BY period DESC LIMIT ?",
                (kind, limit),
            )
        else:
            rows = self.fetch_all(
                "SELECT * FROM reports ORDER BY created_ts DESC LIMIT ?", (limit,)
            )
        return [self._parse_report(r) for r in rows if r]  # type: ignore[list-item]

    # ------------------------------------------------------------------
    # 成就 / 任务 / 胶囊
    # ------------------------------------------------------------------
    def get_achievements(self) -> dict[str, dict[str, Any]]:
        rows = self.fetch_all("SELECT * FROM achievements")
        result: dict[str, dict[str, Any]] = {}
        for row in rows:
            try:
                row["meta"] = json.loads(row.get("meta") or "{}")
            except Exception:
                row["meta"] = {}
            result[row["code"]] = row
        return result

    def earn_achievement(self, code: str, meta: dict[str, Any] | None = None) -> bool:
        with self.conn() as c:
            cur = c.execute(
                "INSERT OR IGNORE INTO achievements(code, earned_ts, meta) VALUES(?,?,?)",
                (code, now_ts(), json.dumps(meta or {}, ensure_ascii=False)),
            )
            return cur.rowcount > 0

    def job_has_run(self, job: str, run_key: str) -> bool:
        row = self.fetch_one(
            "SELECT 1 FROM job_runs WHERE job=? AND run_key=?", (job, run_key)
        )
        return row is not None

    def mark_job_run(self, job: str, run_key: str) -> None:
        with self.conn() as c:
            c.execute(
                "INSERT OR REPLACE INTO job_runs(job, run_key, ts) VALUES(?,?,?)",
                (job, run_key, now_ts()),
            )

    def add_capsule(self, open_day: str, content: str) -> int:
        with self.conn() as c:
            cur = c.execute(
                "INSERT INTO capsules(created_ts, open_day, content, opened) VALUES(?,?,?,0)",
                (now_ts(), open_day, content),
            )
            return int(cur.lastrowid or 0)

    def due_capsules(self, day: str) -> list[dict[str, Any]]:
        return self.fetch_all(
            "SELECT * FROM capsules WHERE opened=0 AND open_day<=? ORDER BY open_day ASC",
            (day,),
        )

    def list_capsules(self, include_opened: bool = True) -> list[dict[str, Any]]:
        if include_opened:
            return self.fetch_all("SELECT * FROM capsules ORDER BY open_day DESC")
        return self.fetch_all(
            "SELECT * FROM capsules WHERE opened=0 ORDER BY open_day ASC"
        )

    def open_capsule(self, capsule_id: int) -> bool:
        with self.conn() as c:
            cur = c.execute(
                """
                UPDATE capsules SET opened=1, opened_ts=?
                WHERE id=? AND opened=0 AND open_day<=?
                """,
                (now_ts(), capsule_id, today_str()),
            )
            return cur.rowcount > 0

    # ------------------------------------------------------------------
    # Meta / 心跳
    # ------------------------------------------------------------------
    def meta_get(self, key: str, default: Any = None) -> Any:
        row = self.fetch_one("SELECT value FROM app_meta WHERE key=?", (key,))
        if not row:
            return default
        try:
            return json.loads(row["value"])
        except Exception:
            return row["value"]

    def meta_set(self, key: str, value: Any) -> None:
        payload = json.dumps(value, ensure_ascii=False) if not isinstance(value, str) else value
        with self.conn() as c:
            c.execute(
                "INSERT INTO app_meta(key, value) VALUES(?,?) "
                "ON CONFLICT(key) DO UPDATE SET value=excluded.value",
                (key, payload),
            )

    def heartbeat(self, name: str, extra: dict[str, Any] | None = None) -> None:
        payload = {"ts": now_ts(), "pid": os.getpid(), **(extra or {})}
        self.meta_set(f"heartbeat.{name}", payload)

    def heartbeats(self) -> dict[str, dict[str, Any]]:
        rows = self.fetch_all("SELECT key, value FROM app_meta WHERE key LIKE 'heartbeat.%'")
        result: dict[str, dict[str, Any]] = {}
        for row in rows:
            try:
                result[row["key"].split(".", 1)[1]] = json.loads(row["value"])
            except Exception:
                continue
        return result

    # ------------------------------------------------------------------
    # 查询（统计层使用）
    # ------------------------------------------------------------------
    def activity_for_day(self, day: str) -> list[dict[str, Any]]:
        return self.fetch_all(
            "SELECT minute, active_seconds, idle_seconds, keystrokes "
            "FROM activity_minutes WHERE day=? ORDER BY minute",
            (day,),
        )

    def activity_between(self, start_day: str, end_day: str) -> list[dict[str, Any]]:
        return self.fetch_all(
            """
            SELECT day, SUM(active_seconds) AS active, SUM(idle_seconds) AS idle,
                   SUM(keystrokes) AS keystrokes
            FROM activity_minutes WHERE day BETWEEN ? AND ? GROUP BY day ORDER BY day
            """,
            (start_day, end_day),
        )

    def sessions_for_day(self, day: str) -> list[dict[str, Any]]:
        return self.fetch_all(
            "SELECT * FROM window_sessions WHERE day=? AND is_private=0 ORDER BY start_ts",
            (day,),
        )

    def sessions_between(self, start_day: str, end_day: str) -> list[dict[str, Any]]:
        return self.fetch_all(
            """
            SELECT * FROM window_sessions WHERE day BETWEEN ? AND ? AND is_private=0
            ORDER BY day, start_ts
            """,
            (start_day, end_day),
        )

    def category_totals_between(self, start_day: str, end_day: str) -> list[dict[str, Any]]:
        return self.fetch_all(
            """
            SELECT category, SUM(seconds) AS seconds, COUNT(*) AS sessions
            FROM window_sessions WHERE day BETWEEN ? AND ? AND is_private=0
            GROUP BY category ORDER BY seconds DESC
            """,
            (start_day, end_day),
        )

    def app_totals_between(
        self, start_day: str, end_day: str, limit: int = 20
    ) -> list[dict[str, Any]]:
        return self.fetch_all(
            """
            SELECT app, exe, category, SUM(seconds) AS seconds, COUNT(*) AS sessions
            FROM window_sessions WHERE day BETWEEN ? AND ? AND is_private=0
            GROUP BY app ORDER BY seconds DESC LIMIT ?
            """,
            (start_day, end_day, limit),
        )

    def music_for_day(self, day: str) -> list[dict[str, Any]]:
        return self.fetch_all(
            "SELECT * FROM music_plays WHERE day=? ORDER BY start_ts", (day,)
        )

    def music_between(self, start_day: str, end_day: str) -> list[dict[str, Any]]:
        return self.fetch_all(
            "SELECT * FROM music_plays WHERE day BETWEEN ? AND ? ORDER BY day, start_ts",
            (start_day, end_day),
        )

    def music_top_between(
        self, start_day: str, end_day: str, limit: int = 20
    ) -> list[dict[str, Any]]:
        return self.fetch_all(
            """
            SELECT song, artist, app, SUM(seconds) AS seconds, COUNT(*) AS plays
            FROM music_plays WHERE day BETWEEN ? AND ?
            GROUP BY song, artist ORDER BY seconds DESC LIMIT ?
            """,
            (start_day, end_day, limit),
        )

    def screenshots_for_day(self, day: str) -> list[dict[str, Any]]:
        return self.fetch_all(
            "SELECT * FROM screenshots WHERE day=? ORDER BY ts", (day,)
        )

    def screenshots_between(self, start_day: str, end_day: str) -> list[dict[str, Any]]:
        return self.fetch_all(
            "SELECT * FROM screenshots WHERE day BETWEEN ? AND ? ORDER BY ts",
            (start_day, end_day),
        )

    def screenshots_by_day_between(
        self, start_day: str, end_day: str
    ) -> dict[str, int]:
        rows = self.fetch_all(
            """
            SELECT day, COUNT(*) AS n FROM screenshots
            WHERE day BETWEEN ? AND ? GROUP BY day
            """,
            (start_day, end_day),
        )
        return {r["day"]: int(r["n"] or 0) for r in rows}

    def screenshot_by_id(self, shot_id: int) -> dict[str, Any] | None:
        return self.fetch_one("SELECT * FROM screenshots WHERE id=?", (shot_id,))

    def clipboard_for_day(self, day: str) -> list[dict[str, Any]]:
        return self.fetch_all(
            "SELECT * FROM clipboard_items WHERE day=? ORDER BY ts", (day,)
        )

    def clipboard_between(self, start_day: str, end_day: str, limit: int = 2000) -> list[dict[str, Any]]:
        return self.fetch_all(
            "SELECT * FROM clipboard_items WHERE day BETWEEN ? AND ? ORDER BY ts DESC LIMIT ?",
            (start_day, end_day, limit),
        )

    def clipboard_by_day_between(self, start_day: str, end_day: str) -> dict[str, int]:
        rows = self.fetch_all(
            """
            SELECT day, COUNT(*) AS n FROM clipboard_items
            WHERE day BETWEEN ? AND ? GROUP BY day
            """,
            (start_day, end_day),
        )
        return {r["day"]: int(r["n"] or 0) for r in rows}

    def clipboard_search(self, keyword: str, limit: int = 50) -> list[dict[str, Any]]:
        escaped = (
            str(keyword).replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
        )
        return self.fetch_all(
            "SELECT * FROM clipboard_items WHERE text LIKE ? ESCAPE '\\' ORDER BY ts DESC LIMIT ?",
            (f"%{escaped}%", limit),
        )

    def clipboard_all(self, limit: int = 300) -> list[dict[str, Any]]:
        return self.fetch_all(
            "SELECT * FROM clipboard_items ORDER BY ts DESC LIMIT ?", (limit,)
        )

    def journals_between(self, start_day: str, end_day: str) -> list[dict[str, Any]]:
        rows = self.fetch_all(
            "SELECT * FROM journals WHERE day BETWEEN ? AND ? ORDER BY day",
            (start_day, end_day),
        )
        return [self._parse_journal(r) for r in rows if r]  # type: ignore[list-item]

    def active_days_between(self, start_day: str, end_day: str) -> set[str]:
        rows = self.fetch_all(
            """
            SELECT day FROM activity_minutes
            WHERE day BETWEEN ? AND ?
            GROUP BY day HAVING SUM(active_seconds)>=60
            """,
            (start_day, end_day),
        )
        return {r["day"] for r in rows}

    # ------------------------------------------------------------------
    # 维护
    # ------------------------------------------------------------------
    def counts(self) -> dict[str, int]:
        def count(table: str) -> int:
            try:
                return int(self.fetch_value(f"SELECT COUNT(*) FROM {table}", default=0) or 0)
            except Exception:
                return 0

        return {
            "activity_minutes": count("activity_minutes"),
            "window_sessions": count("window_sessions"),
            "music_plays": count("music_plays"),
            "screenshots": count("screenshots"),
            "clipboard_items": count("clipboard_items"),
            "weather": count("weather"),
            "journals": count("journals"),
            "reports": count("reports"),
            "achievements": count("achievements"),
            "capsules": count("capsules"),
            "job_runs": count("job_runs"),
            "agent_sessions": count("agent_sessions"),
            "agent_messages": count("agent_messages"),
            "agent_runs": count("agent_runs"),
            "agent_memory": count("agent_memory"),
        }

    def db_size(self) -> int:
        try:
            total = self.path.stat().st_size
            for suffix in ("-wal", "-shm"):
                p = Path(str(self.path) + suffix)
                if p.exists():
                    total += p.stat().st_size
            return total
        except Exception:
            return 0

    def prune(self, keep_days: int) -> int:
        """删除早于 keep_days 的原始采集数据（手账与报告永远保留）。"""
        if keep_days <= 0:
            return 0
        cutoff_day = (date.today() - timedelta(days=int(keep_days))).strftime("%Y-%m-%d")
        deleted = 0
        with self.conn() as c:
            for table in ("activity_minutes", "window_sessions", "music_plays",
                          "screenshots", "clipboard_items"):
                cur = c.execute(f"DELETE FROM {table} WHERE day < ?", (cutoff_day,))
                deleted += max(0, cur.rowcount)
            c.execute("DELETE FROM job_runs WHERE ts < ?", (now_ts() - keep_days * 86400,))
        try:
            with self.conn() as c:
                c.execute("PRAGMA wal_checkpoint(TRUNCATE)")
        except Exception:
            pass
        return deleted
