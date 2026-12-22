"""报告、历史记录、薄弱考点与单题重新作答接口。负责人：项旭。

路径与 docs/接口约定.md 第二节一致。报告生成是同步的，同一场面试重复调用返回同一份。
单题重答独立保存，不修改原报告、原快照、总分和历史薄弱点统计。
"""
from __future__ import annotations

import logging
import threading

from fastapi import APIRouter, HTTPException

from ..schemas import RetryAnswerRequest, RetryResult, SessionRecord
from ..storage import db as store
from .report import build_report, load_weights
from .retry import RetryError, execute_retry

log = logging.getLogger(__name__)
router = APIRouter(prefix="/api", tags=["report"])

# 同一场面试的重复报告请求串行处理：第一个请求生成并保存，后到的请求直接读已保存的报告。
_REPORT_LOCKS: dict[str, threading.Lock] = {}
_REPORT_LOCKS_GUARD = threading.Lock()
_RETRY_LOCKS: dict[str, threading.Lock] = {}
_RETRY_LOCKS_GUARD = threading.Lock()


def _report_lock(session_id: str) -> threading.Lock:
    with _REPORT_LOCKS_GUARD:
        return _REPORT_LOCKS.setdefault(session_id, threading.Lock())


def _retry_lock(key: str) -> threading.Lock:
    with _RETRY_LOCKS_GUARD:
        return _RETRY_LOCKS.setdefault(key, threading.Lock())


def _session_snapshot(session_id: str) -> dict | None:
    from .. import main

    session = getattr(main, "SESSIONS", {}).get(session_id)
    if session is not None:
        with session.lock:
            return session.snapshot()
    return store.load_session(session_id)


@router.post("/interviews/{session_id}/report")
def generate_report(session_id: str):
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
        try:
            store.save_report(report, snapshot=data)
        except Exception:
            log.exception("保存报告失败：session_id=%s", session_id)
        return report


@router.get("/reports/{report_id}")
def get_report(report_id: str):
    data = store.load_report(report_id)
    if data is None:
        raise HTTPException(404, "找不到这份报告")
    return data


@router.post("/reports/{report_id}/retry", response_model=RetryResult)
def retry_question(report_id: str, req: RetryAnswerRequest):
    from .. import main

    lock_key = f"{report_id}:{req.question_id}:{req.turn_index}"
    with _retry_lock(lock_key):
        try:
            return execute_retry(report_id, req, bank=main.BANK)
        except RetryError as exc:
            raise HTTPException(exc.status_code, exc.detail) from exc


@router.get("/reports/{report_id}/retries", response_model=list[RetryResult])
def list_question_retries(report_id: str, user_id: str = "anonymous"):
    report_data = store.load_report(report_id)
    if report_data is None:
        raise HTTPException(404, "找不到这份报告")
    session_id = str(report_data.get("session_id", ""))
    owner = store.get_session_user(session_id)
    requester = (user_id or "anonymous").strip() or "anonymous"
    if owner and owner != "anonymous" and requester != owner:
        raise HTTPException(403, "不能跨用户查看其他会话的重答记录")
    return store.list_retries(report_id)


@router.get("/history")
def history(user_id: str = "anonymous", position: str | None = None):
    return store.list_history(user_id, position or None)


@router.get("/weak-topics")
def weak_topics(user_id: str = "anonymous", position: str | None = None):
    return store.weak_topics(user_id, position or None)
