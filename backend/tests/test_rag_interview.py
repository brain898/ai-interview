"""知识库检索接入面试：引擎按题检索、失败兜底，报告列出参考小节。不使用云端密钥。"""
from __future__ import annotations

import json
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app import llm, main
from app.config import settings
from app.evaluation.placeholder import KeywordEvaluator
from app.evaluation.report import build_report, load_weights
from app.interview.engine import InterviewSession
from app.interview.question_bank import QuestionBank
from app.interview.speaker import TemplateSpeaker
from app.rag.knowledge import TOPIC_SECTIONS, read_topic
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


def new_session(reader=read_topic, evaluator=None) -> InterviewSession:
    return InterviewSession(position="java_backend", bank=BANK, evaluator=evaluator or CaptureEvaluator(),
                            speaker=TemplateSpeaker(), knowledge_reader=reader, seed=1)


def test_question_locks_exact_topic_before_answer():
    reads = []

    def reader(position, topic):
        reads.append((position, topic))
        return read_topic(position, topic)

    s = new_session(reader)
    s.start()
    assert reads == []
    s.answer(Answer(text=INTRO))
    while s.stage != "tech":
        s.answer(Answer(text="跳过" if s.stage == "project" else "不会"))
    question = s.current
    assert question.type == "tech"
    # 新流程会先经过场景延伸等阶段；技术题选题时读到的正文应是最后一次读取。
    assert reads[-1] == (question.position, question.topic)
    locked = s._retrieve()
    s.answer(Answer(text="我不太确定，大概和另一个考点有关。"))

    _, chunks = s.evaluator.calls[-1]
    assert chunks == locked
    assert [c.section for c in chunks] == list(TOPIC_SECTIONS)
    assert all(c.position == question.position and c.topic == question.topic for c in chunks)
    student = next(t for t in reversed(s.turns) if t["role"] == "student")
    assert student["references"] == [c.chunk_id for c in chunks]


def test_scene_uses_exact_topic_and_followups_reuse_the_reference():
    reads = []

    def reader(position, topic):
        reads.append((position, topic))
        return read_topic(position, topic)

    s = new_session(reader)
    s.start()
    question = BANK.by_id["java-scene-003"]
    s._start_question(question, "scene")
    assert reads == [(question.position, question.topic)]
    assert all(c.topic == question.topic for c in s._retrieve())
    assert s._retrieve() == s._retrieve()
    assert len(reads) == 1


def test_self_intro_and_behavior_are_not_retrieved():
    s = new_session()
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


def test_reader_failure_does_not_break_interview():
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
    assert main.SESSIONS[sid].project_retriever is main.PROJECT_TURNS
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
