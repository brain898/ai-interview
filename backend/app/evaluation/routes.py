"""报告、历史记录和薄弱考点接口。负责人：项旭。

路径与 docs/接口约定.md 第二节一致。报告生成是同步的，同一场面试重复调用返回同一份。
"""
from __future__ import annotations

import logging
import threading

from fastapi import APIRouter, HTTPException

from ..schemas import SessionRecord
from ..storage import db as store
from .report import build_report, load_weights

log = logging.getLogger(__name__)
router = APIRouter(prefix="/api", tags=["report"])

# 同一场面试的重复报告请求串行处理：第一个请求生成并保存，后到的请求直接读已保存的报告。
_REPORT_LOCKS: dict[str, threading.Lock] = {}
_REPORT_LOCKS_GUARD = threading.Lock()


def _report_lock(session_id: str) -> threading.Lock:
    with _REPORT_LOCKS_GUARD:
        return _REPORT_LOCKS.setdefault(session_id, threading.Lock())


def _session_snapshot(session_id: str) -> dict | None:
    data = store.load_session(session_id)
    if data is not None:
        return data
    # 测试或持久化暂时失败时，仍可以从内存里的当前会话生成报告。
    from .. import main

    session = getattr(main, "SESSIONS", {}).get(session_id)
    if session is None:
        return None
    with session.lock:
        return session.snapshot()


@router.post("/interviews/{session_id}/report")
def generate_report(session_id: str):
    # 检查和写入放在同一把锁里，否则并发请求会各调一次模型，返回两份不同的报告。
    with _report_lock(session_id):
        existing = store.get_report_by_session(session_id)
        if existing is not None:
            return existing
        data = _session_snapshot(session_id)
        if data is None:
            raise HTTPException(404, "找不到这场面试，可能是后端重启过，请重新开始")
        if not data.get("finished"):
            raise HTTPException(409, "面试还没结束，不能生成报告")
        try:
            record = SessionRecord(**data)
            weights = load_weights(record.position)
        except (ValueError, TypeError) as exc:
            raise HTTPException(400, f"无法生成报告：{exc}") from exc

        report = build_report(record, weights)
        user_id = store.get_session_user(session_id) or "anonymous"
        try:
            store.save_report(report, user_id)
        except Exception:  # 数据库写失败不吞掉报告本身，至少让用户看到结果
            log.exception("保存报告失败：session_id=%s", session_id)
        return report


@router.get("/reports/{report_id}")
def get_report(report_id: str):
    data = store.load_report(report_id)
    if data is None:
        raise HTTPException(404, "找不到这份报告")
    return data


@router.get("/history")
def history(user_id: str = "anonymous", position: str | None = None):
    return store.list_history(user_id, position or None)


@router.get("/weak-topics")
def weak_topics(user_id: str = "anonymous", position: str | None = None):
    return store.weak_topics(user_id, position or None)
