"""INT-02 正式评估器消费验证。

使用从项旭评估/报告分支引入的 LLMEvaluator，替换模型调用以便重复验证：
检查模型输入包含检索片段，并确认评估结果能进入追问决策。
"""
from __future__ import annotations

import json

from fastapi.testclient import TestClient

from app import llm, main
from app.config import settings
from app.evaluation.evaluator import LLMEvaluator
from app.schemas import Answer, Chunk, Question

INTRO = "我是软件工程专业大二学生，做过一个校园二手交易平台项目。"
Q = Question(
    id="t-int-01",
    position="java_backend",
    type="tech",
    topic="Redis",
    difficulty=2,
    question="缓存击穿怎么处理？",
    key_points=["缓存空值", "互斥锁"],
)
CHUNK = Chunk(
    chunk_id="java_backend/Redis.md#Redis#核心讲解",
    position="java_backend",
    topic="Redis",
    section="核心讲解",
    text="缓存击穿可加互斥锁，拿锁后二次检查缓存。",
    score=0.8,
    source="knowledge_base/knowledge/java_backend/Redis.md",
)


def context_from(messages: list[dict]) -> dict:
    return json.loads(messages[1]["content"].split("\n", 1)[1])


def model_reply(missed: list[str], keywords: list[str]) -> dict:
    return {
        "scores": {"correctness": 3, "depth": 3, "logic": 3, "job_fit": 3, "fluency": 3},
        "hit_points": [],
        "missed_points": missed,
        "keywords": keywords,
        "off_topic": False,
        "gave_up": False,
        "comment": "回答给出了基本思路，具体机制还需要展开。建议补充加锁后的二次检查。",
        "evidence": [],
    }


def test_llm_evaluator_sends_knowledge_chunks_to_model(monkeypatch):
    contexts: list[dict] = []

    def fake_chat_json(messages, **kwargs):
        contexts.append(context_from(messages))
        return model_reply(["互斥锁"], ["互斥锁"])

    monkeypatch.setattr(llm, "chat_json", fake_chat_json)

    result = LLMEvaluator().evaluate(Q, Answer(text="我会用缓存空值处理"), [CHUNK])

    assert not result.comment.startswith("[兜底]")
    assert result.missed_points == ["互斥锁"]
    chunks = contexts[0]["knowledge_chunks"]
    assert len(chunks) == 1
    assert chunks[0]["section"] == "核心讲解"
    assert "互斥" in chunks[0]["text"]


def test_interview_api_formal_evaluator_receives_chunks_and_triggers_follow_up(monkeypatch):
    contexts: list[dict] = []

    def fake_chat_json(messages, **kwargs):
        context = context_from(messages)
        contexts.append(context)
        if context["question"]["id"] == "self_intro":
            return model_reply([], ["校园二手交易平台"])
        return model_reply(["互斥锁"], [])

    def fake_search(query: str, position: str, top_k: int):
        return [CHUNK]

    monkeypatch.setattr(main, "search", fake_search)
    monkeypatch.setattr(main, "SESSIONS", {})
    monkeypatch.setattr(settings, "llm_api_key", "")
    monkeypatch.setattr(llm, "chat_json", fake_chat_json)

    with TestClient(main.app) as client:
        started = client.post("/api/interviews", json={"position": "java_backend"})
        assert started.status_code == 200
        path = "/api/interviews/" + started.json()["session_id"]

        first = client.post(path + "/answer", json={"text": INTRO})
        assert first.status_code == 200
        question_id = first.json()["message"]["question_id"]
        question = main.BANK.by_id[question_id]
        triggers = [trigger.lower() for follow in question.follow_ups for trigger in follow.trigger]
        answer_text = "我按自己的理解先说到这里"
        assert all(trigger not in answer_text.lower() for trigger in triggers)

        second = client.post(path + "/answer", json={"text": answer_text})

        assert second.status_code == 200
        assert second.json()["message"]["action"] == "follow_up_missing"
        last_context = contexts[-1]
        assert last_context["question"]["id"] == question_id
        assert any("互斥" in chunk["text"] for chunk in last_context["knowledge_chunks"])
