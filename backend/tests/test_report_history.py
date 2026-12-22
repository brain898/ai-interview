"""报告并发、历史记录和重启续面的回归测试。"""
from __future__ import annotations

import json
import sqlite3
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient

from app import main
from app.config import settings
from app.evaluation import routes
from app.evaluation.routes import generate_report
from app.schemas import Report, TurnEvaluation
from app.storage import db as store

SAMPLES = Path(__file__).resolve().parents[2] / "docs" / "接口样例"


def _sample(name: str) -> dict:
    return json.loads((SAMPLES / name).read_text(encoding="utf-8"))


def test_session_snapshot_prefers_memory_over_stale_database(monkeypatch):
    class MemorySession:
        def __init__(self):
            self.lock = threading.Lock()

        def snapshot(self):
            return {"session_id": "s_memory", "finished": True, "source": "memory"}

    monkeypatch.setattr(main, "SESSIONS", {"s_memory": MemorySession()})
    monkeypatch.setattr(store, "load_session", lambda _: {
        "session_id": "s_memory",
        "finished": False,
        "source": "database",
    })

    assert routes._session_snapshot("s_memory")["source"] == "memory"


def test_report_restores_finished_snapshot_for_history(monkeypatch):
    record = _sample("session_record.json")
    sid = record["session_id"]
    record["finished"] = True
    store.save_session(sid, {**record, "finished": False, "turns": []}, "u1")
    session = SimpleNamespace(lock=threading.Lock(), snapshot=lambda: record)
    monkeypatch.setattr(main, "SESSIONS", {sid: session})
    monkeypatch.setattr(settings, "llm_api_key", "")

    with TestClient(main.app) as client:
        result = client.post(f"/api/interviews/{sid}/report")
        assert result.status_code == 200
        main.SESSIONS.clear()
        assert store.load_session(sid) == record
        rows = client.get("/api/history", params={"user_id": "u1", "position": record["position"]}).json()
        assert len(rows) == 1
        assert rows[0]["report_id"] == result.json()["report_id"]
        assert rows[0]["total_score"] == result.json()["total_score"]
        assert store.list_history("anonymous") == []
        assert client.post(f"/api/interviews/{sid}/report").json() == result.json()


def test_report_write_failure_rolls_back_snapshot():
    before = {"session_id": "s1", "position": "java_backend", "finished": False}
    store.save_session("s1", before, "u1")
    # 模拟第二条写入被 SQLite 拒绝，不能留下只更新了一半的记录。
    with store._connect() as conn:
        conn.execute("""CREATE TRIGGER reject_report BEFORE INSERT ON reports
                        BEGIN SELECT RAISE(ABORT, 'report rejected'); END""")
    with pytest.raises(sqlite3.IntegrityError, match="report rejected"):
        store.save_report({"report_id": "r1", "session_id": "s1"},
                          snapshot={**before, "finished": True})
    assert store.load_session("s1") == before
    assert store.get_report_by_session("s1") is None


def test_count_sessions_ignores_unfinished(tmp_path, monkeypatch):
    monkeypatch.setattr(store, "DB_PATH", tmp_path / "count.db")
    store.save_session(
        "s_finished", {"position": "java_backend", "created_at": "2026-12-01T10:00:00+08:00", "finished": True}, "u1"
    )
    store.save_session(
        "s_unfinished", {"position": "java_backend", "created_at": "2026-12-01T11:00:00+08:00", "finished": False}, "u1"
    )

    assert store.count_sessions("u1", "java_backend") == 1


def test_history_keeps_finished_interview_without_report(tmp_path, monkeypatch):
    monkeypatch.setattr(store, "DB_PATH", tmp_path / "history.db")
    store.save_session(
        "s_no_report", {"position": "java_backend", "created_at": "2026-12-01T10:00:00+08:00", "finished": True}, "u1"
    )
    store.save_session(
        "s_with_report", {"position": "java_backend", "created_at": "2026-12-01T11:00:00+08:00", "finished": True}, "u1"
    )
    store.save_report(
        {"report_id": "r_1", "session_id": "s_with_report", "position": "java_backend",
         "created_at": "2026-12-01T11:05:00+08:00", "total_score": 80, "report_json": "{}"},
        "u1",
    )

    rows = store.list_history("u1")
    assert [row["session_id"] for row in rows] == ["s_with_report", "s_no_report"]
    by_id = {row["session_id"]: row for row in rows}
    assert by_id["s_no_report"]["report_id"] is None
    assert by_id["s_no_report"]["total_score"] is None
    assert by_id["s_with_report"]["total_score"] == 80


def test_concurrent_report_requests_build_once(tmp_path, monkeypatch):
    monkeypatch.setattr(store, "DB_PATH", tmp_path / "report.db")
    session_id = "s_concurrent"
    record = _sample("session_record.json")
    record["session_id"] = session_id
    record["finished"] = True
    report_data = _sample("report.json")
    report_data["session_id"] = session_id
    report_data["report_id"] = "r_concurrent"

    calls = 0

    def fake_build(*args, **kwargs):
        nonlocal calls
        calls += 1
        time.sleep(0.15)
        return Report(**report_data)

    monkeypatch.setattr(routes, "_session_snapshot", lambda sid: record)
    monkeypatch.setattr(routes, "build_report", fake_build)
    routes._REPORT_LOCKS.clear()

    with ThreadPoolExecutor(max_workers=4) as pool:
        results = list(pool.map(lambda _: generate_report(session_id), range(4)))

    assert calls == 1
    assert len({getattr(item, "report_id", None) or item["report_id"] for item in results}) == 1


def test_restart_can_continue_unfinished_interview(tmp_path, monkeypatch):
    monkeypatch.setattr(store, "DB_PATH", tmp_path / "resume.db")
    monkeypatch.setattr(settings, "llm_api_key", "")
    monkeypatch.setattr(main, "SESSIONS", {})

    with TestClient(main.app) as client:
        started = client.post("/api/interviews", json={"position": "java_backend", "user_id": "u_resume"})
        path = "/api/interviews/" + started.json()["session_id"]
        first = client.post(path + "/answer", json={
            "text": "我是软件工程专业大二学生，做过一个校园二手交易平台项目。",
            "expected_turns": 1,
        })
        assert first.status_code == 200

        before = client.get(path).json()
        main.SESSIONS.clear()

        assert client.get(path).status_code == 200
        continued = client.post(path + "/answer", json={
            "text": "数组、链表和红黑树，还有 hash 扰动。",
            "expected_turns": 3,
        })
        assert continued.status_code == 200
        assert len(client.get(path).json()["turns"]) > len(before["turns"])


def test_project_question_matches_message_after_restart_and_in_report(tmp_path, monkeypatch):
    monkeypatch.setattr(store, "DB_PATH", tmp_path / "project.db")
    monkeypatch.setattr(settings, "llm_api_key", "")
    monkeypatch.setattr(main, "SESSIONS", {})

    with TestClient(main.app) as client:
        started = client.post("/api/interviews", json={"position": "java_backend"}).json()
        sid = started["session_id"]
        path = f"/api/interviews/{sid}"
        msg = client.post(path + "/answer", json={
            "text": "我是浙江工商大学软件工程专业学生，用 Spring Boot 做了一个校园二手交易平台。",
        }).json()["message"]
        assert msg["stage"] == "project"
        data = store.load_session(sid)
        saved_question = data["questions"][-1]["question"]
        assert "校园二手交易平台" in saved_question and saved_question in msg["text"]
        main.SESSIONS.clear()
        assert main._get(sid).current.question == saved_question
        while not msg["finished"]:
            msg = client.post(path + "/answer", json={"text": "跳过" if msg["stage"] == "project" else "不会"}).json()["message"]
        report = client.post(path + "/report").json()
        project = next(q for q in report["per_question"] if q["question_id"] == data["questions"][-1]["question_id"])
        assert project["question"] == saved_question


def test_restart_does_not_repeat_bank_follow_up(tmp_path, monkeypatch):
    monkeypatch.setattr(store, "DB_PATH", tmp_path / "follow_up.db")
    monkeypatch.setattr(settings, "llm_api_key", "")
    monkeypatch.setattr(main, "SESSIONS", {})

    def evaluate(self, question, answer, chunks, context=None):
        return TurnEvaluation(question_id=question.id, turn_index=0, scores={}, overall=3.0)

    monkeypatch.setattr(main.LLMEvaluator, "evaluate", evaluate)
    with TestClient(main.app) as client:
        sid = client.post("/api/interviews", json={"position": "java_backend", "pressure": True}).json()["session_id"]
        path = f"/api/interviews/{sid}"
        client.post(path + "/answer", json={"text": "我是软件工程专业学生。"})
        # 推进到技术考察阶段验证题库预写追问重启去重
        while main.SESSIONS[sid].stage != "tech":
            if main.SESSIONS[sid].stage == "project":
                client.post(path + "/answer", json={"text": "先跳过项目"})
            else:
                client.post(path + "/answer", json={"text": "略过"})
                if main.SESSIONS[sid].stage != "tech":
                    main.SESSIONS[sid]._advance()
        q = main.SESSIONS[sid].current
        trigger = q.follow_ups[0].trigger[0]
        first = client.post(path + "/answer", json={"text": trigger}).json()["message"]
        assert first["action"] == "follow_up_bank"
        main.SESSIONS.clear()
        restored = main._get(sid)
        assert restored._used_follow_ups == {q.follow_ups[0].question}
        second = client.post(path + "/answer", json={"text": trigger}).json()["message"]
        assert second["text"] != first["text"]
