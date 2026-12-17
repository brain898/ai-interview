"""检索调试接口的请求契约和挂载回归。"""
import os
from pathlib import Path
import subprocess
import sys

from fastapi import FastAPI
from fastapi.testclient import TestClient
import pytest

from app import rag
from app.rag.routes import router

URL = "/api/rag/search"
BODY = {"query": "热点商品过期后并发回源", "position": "java_backend"}


@pytest.fixture
def client():
    app = FastAPI()
    app.include_router(router)
    with TestClient(app) as client:
        yield client


@pytest.mark.parametrize("override,top_k", [({}, 5), ({"top_k": 1}, 1), ({"top_k": 20}, 20)])
def test_search_matches_python_entry_in_order(client, override, top_k):
    response = client.post(URL, json=BODY | override)
    expected = rag.search(BODY["query"], BODY["position"], top_k)

    assert response.status_code == 200
    assert expected[0].chunk_id == "java_backend/Redis.md#Redis#核心讲解"
    assert len(expected) <= top_k
    assert response.json() == [chunk.model_dump() for chunk in expected]


def test_no_matches_return_empty_array(client):
    response = client.post(URL, json=BODY | {"query": "海王星喷气羽流"})

    assert response.status_code == 200
    assert response.json() == []


@pytest.mark.parametrize("override", [
    {"query": " \t "},
    {"query": None},
    {"position": "unknown"},
    {"position": "../java_backend"},
    {"top_k": 0},
    {"top_k": 21},
    {"top_k": "1"},
    {"top_k": True},
    {"top_k": 1.0},
])
def test_invalid_search_has_string_detail(client, override):
    response = client.post(URL, json=BODY | override)

    assert response.status_code == 400
    assert isinstance(response.json()["detail"], str)


def test_missing_and_malformed_body_have_string_detail(client):
    missing = client.post(URL, json={"position": "java_backend"})
    malformed = client.post(URL, content="{", headers={"Content-Type": "application/json"})

    for response in (missing, malformed):
        assert response.status_code == 400
        assert isinstance(response.json()["detail"], str)


def test_index_failure_returns_503(client, monkeypatch, tmp_path):
    monkeypatch.setattr(rag, "KNOWLEDGE_DIR", tmp_path / "missing")

    response = client.post(URL, json=BODY)

    assert response.status_code == 503
    assert response.json() == {"detail": "知识库暂不可用，请稍后重试"}


def test_invalid_position_file_returns_503(client, monkeypatch, tmp_path):
    invalid_positions = tmp_path / "positions.json"
    invalid_positions.write_text("{}", encoding="utf-8")
    monkeypatch.setattr(rag, "POSITIONS_FILE", invalid_positions)

    response = client.post(URL, json=BODY)

    assert response.status_code == 503
    assert isinstance(response.json()["detail"], str)


@pytest.mark.parametrize("enabled,status", [("0", 404), ("1", 200)])
def test_debug_mount_on_actual_app(enabled, status):
    script = """
import sys
from fastapi.testclient import TestClient
from app.main import app

with TestClient(app) as client:
    response = client.post("/api/rag/search", json={"query": "Redis", "position": "java_backend"})
    assert response.status_code == int(sys.argv[1]), response.text
    if response.status_code == 200:
        assert response.json()[0]["position"] == "java_backend"
"""
    subprocess.run(
        [sys.executable, "-B", "-c", script, str(status)],
        cwd=Path(__file__).resolve().parents[1],
        env={**os.environ, "RAG_DEBUG_ENABLED": enabled},
        check=True,
    )
