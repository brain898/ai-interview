"""INT-01 应用入口验证：正式面试注入 search，并在检索失败时继续。"""
from __future__ import annotations

from fastapi.testclient import TestClient

from app import main
from app.config import settings

INTRO = "我是软件工程专业大二学生，做过一个校园二手交易平台项目。"


def _start(client: TestClient) -> str:
    response = client.post("/api/interviews", json={"position": "java_backend"})
    assert response.status_code == 200
    return "/api/interviews/" + response.json()["session_id"]


def test_interview_api_injects_search_and_skips_intro(monkeypatch):
    calls: list[tuple[str, str, int]] = []

    def fake_search(query: str, position: str, top_k: int):
        calls.append((query, position, top_k))
        return []

    monkeypatch.setattr(main, "search", fake_search)
    monkeypatch.setattr(main, "SESSIONS", {})
    monkeypatch.setattr(settings, "llm_api_key", "")

    with TestClient(main.app) as client:
        path = _start(client)
        intro = client.post(path + "/answer", json={"text": INTRO})
        assert intro.status_code == 200
        assert calls == []

        question = main.BANK.by_id[intro.json()["message"]["question_id"]]
        answer_text = "热点商品过期后会并发回源"
        assert client.post(path + "/answer", json={"text": answer_text}).status_code == 200
        assert calls == [(f"{question.topic} {question.question} {answer_text}", "java_backend", 4)]


def test_interview_api_continues_when_search_fails(monkeypatch):
    def failing_search(query: str, position: str, top_k: int):
        raise OSError("模拟知识库读取失败")

    monkeypatch.setattr(main, "search", failing_search)
    monkeypatch.setattr(main, "SESSIONS", {})
    monkeypatch.setattr(settings, "llm_api_key", "")

    with TestClient(main.app) as client:
        path = _start(client)
        assert client.post(path + "/answer", json={"text": INTRO}).status_code == 200
        response = client.post(path + "/answer", json={"text": "这里回答一个技术点"})

        assert response.status_code == 200
        assert response.json()["message"]["role"] == "interviewer"
