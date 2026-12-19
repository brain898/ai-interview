"""知识库检索接入面试：引擎按题检索、失败兜底，报告列出参考小节。不使用云端密钥。"""
from __future__ import annotations

import json
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app import llm, main, rag
from app.config import settings
from app.evaluation.placeholder import KeywordEvaluator
from app.evaluation.report import build_report, load_weights
from app.interview.engine import InterviewSession
from app.interview.question_bank import QuestionBank
from app.interview.speaker import TemplateSpeaker
from app.schemas import Answer, SessionRecord

BANK = QuestionBank.load()
INTRO = "我是软件工程专业大二学生，做过一个校园二手交易平台项目，用了 Spring Boot 和 Redis。"
SAMPLES = Path(__file__).resolve().parents[2] / "docs" / "接口样例"


class CaptureEvaluator:
    """记下每轮传给评估器的题目和检索片段，评分交给关键词评估器。"""

    def __init__(self):
        self.calls = []
        self._real = KeywordEvaluator(BANK.questions)

    def evaluate(self, question, answer, chunks):
        self.calls.append((question, list(chunks)))
        return self._real.evaluate(question, answer, chunks)


def new_session(retriever, evaluator=None) -> InterviewSession:
    return InterviewSession(position="java_backend", bank=BANK, evaluator=evaluator or CaptureEvaluator(),
                            speaker=TemplateSpeaker(), retriever=retriever, seed=1)


def test_tech_answer_gets_same_topic_chunks_first():
    s = new_session(rag.search)
    s.start()
    s.answer(Answer(text=INTRO))
    while s.stage != "tech":
        s.answer(Answer(text="跳过" if s.stage == "project" else "不会"))
    question = s.current
    assert question.type == "tech"
    s.answer(Answer(text="我不太确定，大概和缓存有关。"))

    _, chunks = s.evaluator.calls[-1]
    assert chunks and chunks[0].topic == question.topic
    assert all(c.position == "java_backend" for c in chunks)
    student = next(t for t in reversed(s.turns) if t["role"] == "student")
    assert student["references"] == [c.chunk_id for c in chunks]


def test_query_contains_topic_question_and_answer():
    queries = []
    s = new_session(lambda query, position, top_k: queries.append((query, position, top_k)) or [])
    s.start()
    s.answer(Answer(text=INTRO))
    question = s.current
    s.answer(Answer(text="用数组加链表"))
    query, position, top_k = queries[-1]
    assert question.topic in query and question.question in query and "用数组加链表" in query
    assert position == "java_backend" and top_k > 0


def test_self_intro_and_behavior_are_not_retrieved():
    s = new_session(rag.search)
    msg = s.start()
    msg = s.answer(Answer(text=INTRO))
    guard = 0
    while not msg.finished:
        msg = s.answer(Answer(text="不会"))
        guard += 1
        assert guard < 50
    calls = s.evaluator.calls
    assert calls[0][0].id == "self_intro" and calls[0][1] == []
    behavior = [chunks for q, chunks in calls if q.type == "behavior"]
    assert behavior and all(chunks == [] for chunks in behavior)
    assert any(chunks for q, chunks in calls if q.type in ("tech", "scene"))


def test_retriever_failure_does_not_break_interview():
    def broken(*args):
        raise OSError("知识库目录不可读")

    s = new_session(broken)
    s.start()
    s.answer(Answer(text=INTRO))
    msg = s.answer(Answer(text="用数组加链表"))
    assert msg.text
    assert s.evaluator.calls[-1][1] == []
    assert "references" not in next(t for t in reversed(s.turns) if t["role"] == "student")


@pytest.fixture
def client(monkeypatch):
    monkeypatch.setattr(settings, "llm_api_key", "")
    monkeypatch.setattr(main, "SESSIONS", {})
    with TestClient(main.app) as c:
        yield c


def test_api_interview_records_references(client):
    start = client.post("/api/interviews", json={"position": "web_frontend"})
    sid = start.json()["session_id"]
    assert main.SESSIONS[sid].retriever is rag.search
    path = f"/api/interviews/{sid}"
    assert client.post(path + "/answer", json={"text": INTRO, "input_type": "text"}).status_code == 200
    assert client.post(path + "/answer", json={"text": "浏览器会先查缓存", "input_type": "text"}).status_code == 200

    record = SessionRecord(**client.get(path).json())
    tech_turn = record.turns[-2]
    assert tech_turn.role == "student" and tech_turn.references
    assert all(ref.startswith("web_frontend/") for ref in tech_turn.references)


def test_report_lists_reference_sections(monkeypatch):
    def fail(*args, **kwargs):
        raise llm.LLMError("汇总接口超时")

    monkeypatch.setattr("app.evaluation.report.llm.chat_json", fail)
    data = json.loads((SAMPLES / "session_record.json").read_text(encoding="utf-8"))
    qid = data["questions"][0]["question_id"]
    turn = next(t for t in data["turns"] if t["role"] == "student" and t.get("question_id") == qid)
    turn["references"] = ["java_backend/Redis.md#Redis#常见误区", "java_backend/Redis.md#Redis#常见误区",
                          "java_backend/Redis.md#Redis#优秀回答范例"]

    report = build_report(SessionRecord(**data), load_weights("java_backend"))
    item = next(q for q in report.per_question if q.question_id == qid)
    assert item.references == ["Redis · 常见误区", "Redis · 优秀回答范例"]
    others = [q for q in report.per_question if q.question_id != qid]
    assert all(q.references == [] for q in others)
