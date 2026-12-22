"""面试页、转写和会话记录的联调回归，不使用云端密钥。"""
import json
from pathlib import Path
from unittest.mock import MagicMock

import httpx
import pytest
from fastapi.testclient import TestClient

from app import llm, main
from app.config import settings
from app.schemas import SessionRecord


def sample(name):
    path = Path(__file__).resolve().parents[2] / "docs" / "接口样例" / name
    return json.loads(path.read_text(encoding="utf-8"))


@pytest.fixture
def interview(monkeypatch):
    monkeypatch.setattr(settings, "llm_api_key", "")
    monkeypatch.setattr(main, "SESSIONS", {})
    with TestClient(main.app) as client:
        start = client.post("/api/interviews", json={"position": "java_backend"})
        yield client, "/api/interviews/" + start.json()["session_id"]


def test_voice_record_preserves_raw_speech_and_scores_edited_text(interview):
    client, path = interview
    answer = sample("answer_voice.json")
    answer["expected_turns"] = 1
    answer["text"] = "我做过一个「校园二手交易平台」项目。"
    answer["asr"]["edited"] = False
    assert client.post(path + "/answer", json=answer).status_code == 200
    record = SessionRecord(**client.get(path).json())
    student = record.turns[1]
    assert student.text == answer["text"]
    assert student.asr.raw_text == answer["asr"]["raw_text"]
    assert student.asr.edited and student.asr.provider == "qwen-asr"
    assert student.expression_stats.model_dump() == sample("expression_stats.json")
    assert "校园二手交易平台" in record.evaluations[0].keywords


def test_retry_cannot_answer_the_next_question(interview):
    client, path = interview
    body = {"text": "示例文字回答", "expected_turns": 1}
    assert client.post(path + "/answer", json=body).status_code == 200
    assert client.post(path + "/answer", json=body).status_code == 409
    record = client.get(path).json()
    assert len(record["turns"]) == 3 and len(record["evaluations"]) == 1
    student = record["turns"][1]
    assert student.get("asr") is None and student["duration_sec"] is None
    assert student["expression_stats"]["duration_estimated"]
    assert student["expression_stats"]["speed_cpm"] == 180
    body["expected_turns"] = 3
    assert client.post(path + "/answer", json=body).status_code == 200


def test_finish_requires_a_formal_answer(interview):
    client, path = interview
    expected = {"detail": "请至少回答一道面试题后再结束"}
    response = client.post(path + "/finish")
    assert response.status_code == 409 and response.json() == expected
    client.post(path + "/answer", json={"text": "我是软件工程专业学生。"})
    response = client.post(path + "/finish")
    assert response.status_code == 409 and response.json() == expected


def test_finish_discards_unanswered_question_and_is_idempotent(interview):
    client, path = interview
    client.post(path + "/answer", json={"text": "我是软件工程专业学生。"})
    client.post(path + "/answer", json={"text": "不会"})
    before = client.get(path).json()
    assert len(before["questions"]) == 2 and before["questions"][-1]["score"] == 0

    response = client.post(path + "/finish")
    assert response.status_code == 200
    assert response.json()["message"]["action"] == "end" and response.json()["message"]["finished"]
    after = client.get(path).json()
    assert after["questions"] == before["questions"][:1]
    assert after["decisions"][-1] == {
        "question_id": before["questions"][-1]["question_id"], "action": "end", "reason": "学生提前结束",
    }
    main.SESSIONS.clear()
    assert client.post(path + "/finish").json() == response.json()
    assert client.get(path).json() == after
    report = client.post(path + "/report")
    assert report.status_code == 200
    assert len(report.json()["per_question"]) == 1
    assert report.json()["per_question"][0]["score"] > 0


@pytest.mark.parametrize("fields", [
    {"asr": None}, {"duration_sec": 0}, {"duration_sec": "NaN"},
    {"asr": {"provider": "qwen-asr", "raw_text": " "}}, {"input_type": "text"},
])
def test_invalid_voice_never_advances(interview, fields):
    client, path = interview
    body = sample("answer_voice.json") | {"expected_turns": 1} | fields
    assert client.post(path + "/answer", json=body).status_code == 400
    assert len(client.get(path).json()["turns"]) == 1


@pytest.mark.parametrize("content", [b"not json", b'{"choices":[]}',
                                     b'{"choices":[{"message":{"content":[]}}]}'])
def test_bad_model_reply_uses_template(interview, monkeypatch, content):
    client, path = interview
    monkeypatch.setattr(settings, "llm_api_key", "test-only")
    model = MagicMock()
    model.return_value.__enter__.return_value.post.return_value = httpx.Response(200, content=content)
    monkeypatch.setattr(llm.httpx, "Client", model)
    response = client.post(path + "/answer", json={"text": "我是软件工程专业大二学生，做过一个校园二手交易平台项目。"})
    assert response.status_code == 200
    assert response.json()["message"]["stage"] == "project"
    assert len(client.get(path).json()["turns"]) == 3
