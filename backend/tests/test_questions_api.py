"""题库浏览接口：筛选、共用行为题、详情、空结果、错误和原有入口回归。"""
from __future__ import annotations

import json
from pathlib import Path

from fastapi import FastAPI
from fastapi.testclient import TestClient
import pytest

from app import main
from app.api.questions import create_questions_router
from app.interview.question_bank import QuestionBank
from app.schemas import Question

URL = "/api/questions"
SAMPLES = Path(__file__).resolve().parents[2] / "docs" / "接口样例"


@pytest.fixture
def client():
    with TestClient(main.app) as test_client:
        yield test_client


def sorted_questions(questions, position=None):
    """按接口约定的顺序排列题目，供逐项对照。"""
    position_order = {name: index for index, name in enumerate(main.POSITION_NAMES)}
    type_order = {name: index for index, name in enumerate(main.QTYPE_NAMES)}
    common_rank = len(position_order)

    def key(item: Question):
        if position is not None:
            position_rank = 0 if item.position == position else 1
        else:
            position_rank = position_order.get(item.position, common_rank)
        return position_rank, type_order.get(item.type, len(type_order)), item.id

    return sorted(questions, key=key)


@pytest.mark.parametrize("position", list(main.POSITION_NAMES))
@pytest.mark.parametrize("qtype", list(main.QTYPE_NAMES))
def test_two_positions_and_four_types_match_bank(client, position, qtype):
    expected = sorted_questions(
        [item for item in main.BANK.questions
         if item.position in (position, "common") and item.type == qtype],
        position,
    )

    response = client.get(URL, params={"position": position, "type": qtype})

    assert response.status_code == 200
    assert response.json() == [item.model_dump() for item in expected]
    assert expected, f"{position} 的 {qtype} 筛选结果不能为空"


@pytest.mark.parametrize("position", list(main.POSITION_NAMES))
def test_position_filter_includes_common_behavior(client, position):
    response = client.get(URL, params={"position": position})

    assert response.status_code == 200
    body = response.json()
    expected = sorted_questions(
        [item for item in main.BANK.questions if item.position in (position, "common")],
        position,
    )
    assert body == [item.model_dump() for item in expected]
    assert any(item["position"] == "common" and item["type"] == "behavior" for item in body)
    assert all(item["position"] in (position, "common") for item in body)


def test_question_detail_matches_bank_by_id(client):
    response = client.get(URL, params={"position": "java_backend", "type": "tech"})

    assert response.status_code == 200
    item = next(question for question in response.json() if question["id"] == "java-tech-001")
    assert item == main.BANK.by_id["java-tech-001"].model_dump()
    assert item["key_points"] and item["follow_ups"]


def test_without_filters_returns_all_questions_in_order(client):
    response = client.get(URL)

    assert response.status_code == 200
    expected = sorted_questions(main.BANK.questions)
    assert response.json() == [item.model_dump() for item in expected]


def test_type_only_filter_returns_matching_questions(client):
    response = client.get(URL, params={"type": "behavior"})

    assert response.status_code == 200
    expected = sorted_questions([item for item in main.BANK.questions if item.type == "behavior"])
    assert response.json() == [item.model_dump() for item in expected]
    assert expected and all(item.position == "common" for item in expected)


def small_router(questions):
    bank = QuestionBank(questions)
    app = FastAPI()
    app.include_router(create_questions_router(
        bank,
        {"java_backend": "Java 后端开发", "web_frontend": "Web 前端开发"},
        {"tech": "技术题", "project": "项目深挖模板", "scene": "场景题", "behavior": "行为题"},
    ))
    return app


def question(question_id, qtype, position="java_backend"):
    return Question(id=question_id, position=position, type=qtype, topic="t",
                    difficulty=2, question="?")


def test_empty_filter_returns_200_empty_list():
    app = small_router([question("java-tech-001", "tech")])
    with TestClient(app) as client:
        response = client.get(URL, params={"position": "java_backend", "type": "behavior"})

    assert response.status_code == 200
    assert response.json() == []


@pytest.mark.parametrize("params", [
    {"position": "unknown"},
    {"position": "common"},
    {"position": ""},
    {"type": "unknown"},
    {"type": ""},
    {"position": "java_backend", "type": "quiz"},
])
def test_invalid_parameter_returns_400_with_detail(client, params):
    response = client.get(URL, params=params)

    assert response.status_code == 400
    assert isinstance(response.json()["detail"], str)


def test_questions_sample_is_a_valid_question_list():
    items = json.loads((SAMPLES / "questions.json").read_text(encoding="utf-8"))

    assert isinstance(items, list) and items
    parsed = [Question(**item) for item in items]
    assert all(item.id for item in parsed)


def test_existing_positions_entry_still_works(client):
    response = client.get("/api/positions")

    assert response.status_code == 200
    assert [item["id"] for item in response.json()] == list(main.POSITION_NAMES)
