"""Agent 的长期记忆、会话与运行审计。

单独建表，不改动原有的采集 / 手账表。所有内容仍在本机 SQLite。
"""
from __future__ import annotations

import json
import re
import uuid
from typing import Any

from ..db import Database
from ..utils import now_ts

SCHEMA = [
    """
    CREATE TABLE IF NOT EXISTS agent_memory (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        kind TEXT NOT NULL DEFAULT 'fact',
        text TEXT NOT NULL UNIQUE,
        tags TEXT DEFAULT '',
        importance INTEGER DEFAULT 3,
        created_ts INTEGER,
        updated_ts INTEGER,
        last_used_ts INTEGER
    )
    """,
    "CREATE INDEX IF NOT EXISTS idx_agent_memory_updated ON agent_memory(updated_ts)",
    """
    CREATE TABLE IF NOT EXISTS agent_sessions (
        id TEXT PRIMARY KEY,
        title TEXT,
        summary TEXT DEFAULT '',
        created_ts INTEGER,
        updated_ts INTEGER
    )
    """,
    """
    CREATE TABLE IF NOT EXISTS agent_messages (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        session_id TEXT NOT NULL,
        role TEXT NOT NULL,
        content TEXT,
        created_ts INTEGER
    )
    """,
    "CREATE INDEX IF NOT EXISTS idx_agent_msg_session ON agent_messages(session_id, id)",
    """
    CREATE TABLE IF NOT EXISTS agent_runs (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        session_id TEXT,
        task TEXT,
        mode TEXT,
        status TEXT,
        steps INTEGER DEFAULT 0,
        answer TEXT,
        detail TEXT,
        created_ts INTEGER
    )
    """,
    "CREATE INDEX IF NOT EXISTS idx_agent_run_created ON agent_runs(created_ts)",
]


class AgentStore:
    def __init__(self, db: Database):
        self.db = db
        self._ready = False

    def init(self) -> None:
        if self._ready:
            return
        conn = self.db.conn()
        with conn:
            for statement in SCHEMA:
                conn.execute(statement)
        self._ready = True

    # ------------------------------------------------------------------
    # 记忆
    # ------------------------------------------------------------------
    def remember(
        self,
        text: str,
        *,
        kind: str = "fact",
        tags: str = "",
        importance: int = 3,
    ) -> dict[str, Any]:
        self.init()
        value = (text or "").strip()
        if not value:
            raise ValueError("记忆内容不能为空")
        value = value[:2000]
        kind = (kind or "fact").strip()[:32] or "fact"
        tags = (tags or "").strip()[:200]
        importance = max(1, min(5, int(importance or 3)))
        ts = now_ts()
        with self.db.conn() as conn:
            conn.execute(
                """
                INSERT INTO agent_memory(kind, text, tags, importance, created_ts, updated_ts, last_used_ts)
                VALUES(?,?,?,?,?,?,?)
                ON CONFLICT(text) DO UPDATE SET
                    kind=excluded.kind,
                    tags=excluded.tags,
                    importance=MAX(agent_memory.importance, excluded.importance),
                    updated_ts=excluded.updated_ts
                """,
                (kind, value, tags, importance, ts, ts, ts),
            )
            row = conn.execute(
                "SELECT * FROM agent_memory WHERE text=?", (value,)
            ).fetchone()
        return dict(row) if row else {"text": value}

    def search_memory(self, query: str, limit: int = 8) -> list[dict[str, Any]]:
        self.init()
        limit = max(1, min(30, int(limit or 8)))
        query = (query or "").strip()
        terms = re.findall(r"[\w一-鿿]{2,}", query)[:8]
        terms = list(dict.fromkeys(terms))
        if not terms:
            rows = self.db.fetch_all(
                "SELECT * FROM agent_memory ORDER BY importance DESC, updated_ts DESC LIMIT ?",
                (limit,),
            )
        else:
            clauses = []
            params: list[Any] = []
            for term in terms:
                clauses.append("(text LIKE ? OR tags LIKE ?)")
                like = f"%{term}%"
                params.extend([like, like])
            params.append(limit)
            rows = self.db.fetch_all(
                "SELECT * FROM agent_memory WHERE "
                + " OR ".join(clauses)
                + " ORDER BY importance DESC, updated_ts DESC LIMIT ?",
                params,
            )
        if rows:
            ids = [row["id"] for row in rows]
            placeholders = ",".join("?" for _ in ids)
            try:
                self.db.execute(
                    f"UPDATE agent_memory SET last_used_ts=? WHERE id IN ({placeholders})",
                    [now_ts(), *ids],
                )
            except Exception:
                pass
        return rows

    def recent_memory(self, limit: int = 10) -> list[dict[str, Any]]:
        self.init()
        return self.db.fetch_all(
            "SELECT * FROM agent_memory ORDER BY updated_ts DESC LIMIT ?",
            (max(1, min(50, int(limit or 10))),),
        )

    # ------------------------------------------------------------------
    # 会话
    # ------------------------------------------------------------------
    def ensure_session(self, title: str, session_id: str | None = None) -> str:
        self.init()
        sid = (session_id or "").strip() or uuid.uuid4().hex[:12]
        ts = now_ts()
        existing = self.db.fetch_one("SELECT id FROM agent_sessions WHERE id=?", (sid,))
        if existing:
            self.db.execute(
                "UPDATE agent_sessions SET updated_ts=? WHERE id=?", (ts, sid)
            )
        else:
            self.db.execute(
                """
                INSERT INTO agent_sessions(id, title, summary, created_ts, updated_ts)
                VALUES(?,?,?,?,?)
                """,
                (sid, (title or "未命名对话")[:80], "", ts, ts),
            )
        return sid

    def messages(self, session_id: str, limit: int = 20) -> list[dict[str, Any]]:
        self.init()
        rows = self.db.fetch_all(
            "SELECT role, content, created_ts FROM agent_messages "
            "WHERE session_id=? ORDER BY id DESC LIMIT ?",
            (session_id, max(1, min(60, int(limit or 20)))),
        )
        return list(reversed(rows))

    def append_message(self, session_id: str, role: str, content: str) -> None:
        self.init()
        self.db.execute(
            "INSERT INTO agent_messages(session_id, role, content, created_ts) VALUES(?,?,?,?)",
            (session_id, role, (content or "")[:12000], now_ts()),
        )

    def list_sessions(self, limit: int = 10) -> list[dict[str, Any]]:
        self.init()
        return self.db.fetch_all(
            "SELECT * FROM agent_sessions ORDER BY updated_ts DESC LIMIT ?",
            (max(1, min(50, int(limit or 10))),),
        )

    # ------------------------------------------------------------------
    # 审计
    # ------------------------------------------------------------------
    def log_run(
        self,
        *,
        session_id: str,
        task: str,
        mode: str,
        status: str,
        answer: str,
        steps: list[dict[str, Any]],
        error: str = "",
    ) -> None:
        self.init()
        self.db.execute(
            """
            INSERT INTO agent_runs(session_id, task, mode, status, steps, answer, detail, created_ts)
            VALUES(?,?,?,?,?,?,?,?)
            """,
            (
                session_id,
                (task or "")[:4000],
                mode,
                status,
                len(steps),
                (answer or "")[:8000],
                json.dumps({"steps": steps, "error": error[:1000]}, ensure_ascii=False),
                now_ts(),
            ),
        )

    def recent_runs(self, limit: int = 10) -> list[dict[str, Any]]:
        self.init()
        rows = self.db.fetch_all(
            "SELECT * FROM agent_runs ORDER BY created_ts DESC LIMIT ?",
            (max(1, min(50, int(limit or 10))),),
        )
        for row in rows:
            try:
                row["detail"] = json.loads(row.get("detail") or "{}")
            except Exception:
                row["detail"] = {}
        return rows
