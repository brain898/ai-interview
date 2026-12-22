"""题量检查：某个岗位的题凑不够一场面试时，开始面试返回 409。

不调大模型：只测「开始面试」这一步，题量不够时在建会话前就返回了。
"""
from __future__ import annotations

from fastapi.testclient import TestClient

from app import main
from app.interview import rules
from app.interview.question_bank import QuestionBank
from app.schemas import Question


def q(qid: str, qtype: str, position: str = "java_backend") -> Question:
    return Question(id=qid, position=position, type=qtype, topic="t", difficulty=2, question="?")


def test_quotas_follow_stages():
    assert rules.QUOTAS == {"project": 1, "scene": 1, "behavior": 1, "tech": 4}


def test_shortage_lists_lacking_types():
    bank = QuestionBank([q("a", "tech"), q("b", "tech"), q("c", "scene")])
    assert bank.shortage("java_backend", {"tech": 4, "scene": 1, "project": 2}) == {
        "tech": (2, 4), "project": (0, 2)}


def test_shortage_counts_common_but_not_other_position():
    bank = QuestionBank([q("a", "behavior", "common"), q("b", "tech", "web_frontend")])
    assert bank.shortage("java_backend", {"behavior": 1, "tech": 1}) == {"tech": (0, 1)}


def test_current_bank_is_enough_for_every_position():
    for pos in main.POSITION_NAMES:
        assert main.BANK.shortage(pos, rules.QUOTAS) == {}, f"{pos} 题量不够一场面试"


def test_start_returns_409_when_bank_too_small(monkeypatch):
    monkeypatch.setattr(main, "BANK", QuestionBank([q("a", "tech")]))
    r = TestClient(main.app).post("/api/interviews", json={"position": "java_backend"})
    assert r.status_code == 409
    assert "技术题有 1 道、需要 4 道" in r.json()["detail"]
