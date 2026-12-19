"""SQLite 持久化：保存面试快照和评估报告，供历史记录、薄弱考点使用。

数据库文件默认在 backend/data/interview.db（已写进 .gitignore）。
"""
from __future__ import annotations

import json
import sqlite3
import threading
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import datetime
from pathlib import Path
from typing import Any

BASE_DIR = Path(__file__).resolve().parents[2]
DB_PATH = BASE_DIR / "data" / "interview.db"
_LOCK = threading.Lock()


def _now() -> str:
    return datetime.now().astimezone().isoformat(timespec="seconds")


def _open() -> sqlite3.Connection:
    DB_PATH.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(DB_PATH), timeout=10)
    conn.row_factory = sqlite3.Row
    conn.executescript(
        """
        CREATE TABLE IF NOT EXISTS sessions (
            session_id TEXT PRIMARY KEY,
            user_id TEXT NOT NULL,
            position TEXT NOT NULL,
            created_at TEXT NOT NULL,
            finished INTEGER NOT NULL,
            record_json TEXT NOT NULL,
            updated_at TEXT NOT NULL
        );
        CREATE TABLE IF NOT EXISTS reports (
            report_id TEXT PRIMARY KEY,
            session_id TEXT NOT NULL UNIQUE,
            user_id TEXT NOT NULL,
            position TEXT NOT NULL,
            created_at TEXT NOT NULL,
            total_score INTEGER NOT NULL,
            report_json TEXT NOT NULL
        );
        CREATE TABLE IF NOT EXISTS question_retries (
            retry_id TEXT PRIMARY KEY,
            report_id TEXT NOT NULL,
            session_id TEXT NOT NULL,
            user_id TEXT NOT NULL,
            question_id TEXT NOT NULL,
            turn_index INTEGER NOT NULL,
            client_request_id TEXT,
            created_at TEXT NOT NULL,
            result_json TEXT NOT NULL
        );
        CREATE INDEX IF NOT EXISTS idx_sessions_user_position
            ON sessions(user_id, position);
        CREATE INDEX IF NOT EXISTS idx_reports_user_position
            ON reports(user_id, position);
        CREATE INDEX IF NOT EXISTS idx_retries_report
            ON question_retries(report_id, created_at DESC);
        """
    )
    return conn


@contextmanager
def _connect() -> Iterator[sqlite3.Connection]:
    # sqlite3 自带的 with 只提交事务、不关连接，这里提交后显式关闭，避免连接和文件句柄堆积。
    conn = _open()
    try:
        with conn:
            yield conn
    finally:
        conn.close()


def save_session(session_id: str, record: Any, user_id: str | None = None) -> None:
    """保存一场面试的快照。user_id 为 None 时保留原来的用户。"""
    with _LOCK, _connect() as conn:
        _save_session(conn, session_id, record, user_id)


def _save_session(conn: sqlite3.Connection, session_id: str, record: Any, user_id: str | None) -> str:
    """在调用方的事务内保存快照，返回该场面试的用户。"""
    data = record.model_dump() if hasattr(record, "model_dump") else dict(record)
    payload = json.dumps(data, ensure_ascii=False)
    position = str(data.get("position", ""))
    created_at = str(data.get("created_at", ""))
    finished = 1 if data.get("finished") else 0
    owner = (user_id or "").strip()
    if not owner:
        row = conn.execute("SELECT user_id FROM sessions WHERE session_id = ?",
                           (session_id,)).fetchone()
        owner = row["user_id"] if row else "anonymous"
    conn.execute(
        """
        INSERT INTO sessions
            (session_id, user_id, position, created_at, finished, record_json, updated_at)
        VALUES (?, ?, ?, ?, ?, ?, ?)
        ON CONFLICT(session_id) DO UPDATE SET
            user_id = excluded.user_id,
            position = excluded.position,
            created_at = excluded.created_at,
            finished = excluded.finished,
            record_json = excluded.record_json,
            updated_at = excluded.updated_at
        """,
        (session_id, owner, position, created_at, finished, payload, _now()),
    )
    return owner


def load_session(session_id: str) -> dict | None:
    with _connect() as conn:
        row = conn.execute("SELECT record_json FROM sessions WHERE session_id = ?",
                           (session_id,)).fetchone()
    return json.loads(row["record_json"]) if row else None


def get_session_user(session_id: str) -> str | None:
    with _connect() as conn:
        row = conn.execute("SELECT user_id FROM sessions WHERE session_id = ?",
                           (session_id,)).fetchone()
    return row["user_id"] if row else None


def count_sessions(user_id: str, position: str) -> int:
    # 只统计真正完成的面试；开始后直接退出不能把下一场推到更高难度。
    with _connect() as conn:
        row = conn.execute(
            "SELECT COUNT(*) AS n FROM sessions WHERE user_id = ? AND position = ? AND finished = 1",
            (user_id or "anonymous", position),
        ).fetchone()
    return int(row["n"])


def save_report(report: Any, user_id: str = "anonymous", *, snapshot: dict | None = None) -> None:
    data = report.model_dump() if hasattr(report, "model_dump") else dict(report)
    payload = json.dumps(data, ensure_ascii=False)
    with _LOCK, _connect() as conn:
        if snapshot is not None:
            # 最后一轮写库可能失败。用同一事务补存最终快照，保留原用户，确保历史页能查到报告。
            if snapshot.get("session_id") != data["session_id"] or not snapshot.get("finished"):
                raise ValueError("报告需要同一场已结束面试的快照")
            user_id = _save_session(conn, data["session_id"], snapshot, None)
        conn.execute(
            """
            INSERT INTO reports
                (report_id, session_id, user_id, position, created_at, total_score, report_json)
            VALUES (?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(session_id) DO UPDATE SET
                report_id = excluded.report_id,
                user_id = excluded.user_id,
                position = excluded.position,
                created_at = excluded.created_at,
                total_score = excluded.total_score,
                report_json = excluded.report_json
            """,
            (
                str(data["report_id"]),
                str(data["session_id"]),
                (user_id or "anonymous").strip() or "anonymous",
                str(data.get("position", "")),
                str(data.get("created_at", "")),
                int(data.get("total_score", 0)),
                payload,
            ),
        )


def load_report(report_id: str) -> dict | None:
    with _connect() as conn:
        row = conn.execute("SELECT report_json FROM reports WHERE report_id = ?",
                           (report_id,)).fetchone()
    return json.loads(row["report_json"]) if row else None


def get_report_by_session(session_id: str) -> dict | None:
    with _connect() as conn:
        row = conn.execute("SELECT report_json FROM reports WHERE session_id = ?",
                           (session_id,)).fetchone()
    return json.loads(row["report_json"]) if row else None


def list_history(user_id: str, position: str | None = None) -> list[dict]:
    # 已结束但还没生成报告的面试也要出现在历史里；报告字段允许为空。
    sql = """
        SELECT s.session_id, r.report_id, s.position, s.created_at, r.total_score
        FROM sessions s
        LEFT JOIN reports r ON r.session_id = s.session_id
        WHERE s.user_id = ? AND s.finished = 1
    """
    params: list[str] = [(user_id or "anonymous").strip() or "anonymous"]
    if position:
        sql += " AND s.position = ?"
        params.append(position)
    sql += " ORDER BY s.created_at DESC, r.created_at DESC"
    with _connect() as conn:
        rows = conn.execute(sql, params).fetchall()
    return [{
        "session_id": row["session_id"],
        "report_id": row["report_id"],
        "position": row["position"],
        "created_at": row["created_at"],
        "total_score": int(row["total_score"]) if row["total_score"] is not None else None,
    } for row in rows]


def weak_topics(user_id: str, position: str | None = None) -> list[str]:
    sql = "SELECT report_json FROM reports WHERE user_id = ?"
    params: list[str] = [(user_id or "anonymous").strip() or "anonymous"]
    if position:
        sql += " AND position = ?"
        params.append(position)
    with _connect() as conn:
        rows = conn.execute(sql, params).fetchall()
    counts: dict[str, int] = {}
    for row in rows:
        try:
            topics = json.loads(row["report_json"]).get("weak_topics", [])
        except (TypeError, ValueError):
            continue
        for topic in topics:
            if isinstance(topic, str) and topic:
                counts[topic] = counts.get(topic, 0) + 1
    return sorted(counts, key=lambda topic: (-counts[topic], topic))


def save_retry(result: Any, user_id: str = "anonymous", *, client_request_id: str | None = None) -> None:
    """单独保存单题重答记录，绝不修改原会话快照或原评估报告。"""
    data = result.model_dump() if hasattr(result, "model_dump") else dict(result)
    payload = json.dumps(data, ensure_ascii=False)
    with _LOCK, _connect() as conn:
        conn.execute(
            """
            INSERT INTO question_retries
                (retry_id, report_id, session_id, user_id, question_id, turn_index,
                 client_request_id, created_at, result_json)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                str(data["retry_id"]),
                str(data["report_id"]),
                str(data["session_id"]),
                (user_id or "anonymous").strip() or "anonymous",
                str(data["question_id"]),
                int(data["turn_index"]),
                client_request_id,
                str(data["created_at"]),
                payload,
            ),
        )


def find_retry_by_request_id(report_id: str, client_request_id: str) -> dict | None:
    if not client_request_id:
        return None
    with _connect() as conn:
        row = conn.execute(
            """
            SELECT result_json FROM question_retries
            WHERE report_id = ? AND client_request_id = ?
            LIMIT 1
            """,
            (report_id, client_request_id),
        ).fetchone()
    return json.loads(row["result_json"]) if row else None


def list_retries(report_id: str) -> list[dict]:
    with _connect() as conn:
        rows = conn.execute(
            """
            SELECT result_json FROM question_retries
            WHERE report_id = ?
            ORDER BY created_at DESC, rowid DESC
            """,
            (report_id,),
        ).fetchall()
    return [json.loads(row["result_json"]) for row in rows]
