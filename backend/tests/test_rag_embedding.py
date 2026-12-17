"""向量客户端和默认题卡索引的离线测试。"""
from __future__ import annotations

import json
from pathlib import Path

import httpx
import pytest

from app.interview.question_bank import QuestionBank
from app.rag.embedding import EmbeddingClient
from app.rag.project_index import (
    DEFAULT_PROJECT_INDEX_PATH,
    build_project_index,
    load_project_index,
)
from app.rag.project_questions import DIMENSION, MODEL, ProjectQuestionError

BANK = QuestionBank.load()


def _unit(index: int) -> list[float]:
    vector = [0.0] * DIMENSION
    vector[index] = 1.0
    return vector


def _client(handler) -> tuple[EmbeddingClient, httpx.Client]:
    http = httpx.Client(
        base_url="https://embedding.test/v1",
        transport=httpx.MockTransport(handler),
    )
    return EmbeddingClient(api_key="test-key", client=http, retry_delays=()), http


def test_embedding_client_validates_and_returns_vectors_in_order():
    def handler(request):
        texts = json.loads(request.content)["input"]
        return httpx.Response(200, json={
            "model": MODEL,
            "data": [
                {"index": i, "embedding": _unit(i + 2)}
                for i in range(len(texts))
            ],
        })

    client, http = _client(handler)
    try:
        result = client(["第一段", "第二段"])
    finally:
        http.close()
    assert result == [_unit(2), _unit(3)]


def test_embedding_client_retries_rate_limit():
    calls = 0

    def handler(request):
        nonlocal calls
        calls += 1
        if calls == 1:
            return httpx.Response(429, json={"error": "busy"})
        return httpx.Response(200, json={
            "model": MODEL,
            "data": [{"index": 0, "embedding": _unit(2)}],
        })

    client, http = _client(handler)
    client.retry_delays = (0.0,)
    try:
        assert client(["第一段"]) == [_unit(2)]
    finally:
        http.close()
    assert calls == 2


@pytest.mark.parametrize("payload", [
    {"model": "other-model", "data": [{"index": 0, "embedding": _unit(2)}]},
    {"model": MODEL, "data": []},
    {"model": MODEL, "data": [{"index": 1, "embedding": _unit(2)}]},
    {"model": MODEL, "data": [{"index": 0, "embedding": [1.0]}]},
    {"model": MODEL, "data": [{"index": 0, "embedding": [0.0] * DIMENSION}]},
])
def test_embedding_client_rejects_invalid_response(payload):
    def handler(request):
        return httpx.Response(200, json=payload)

    client, http = _client(handler)
    try:
        with pytest.raises(ProjectQuestionError):
            client(["第一段"])
    finally:
        http.close()


def test_embedding_client_requires_key():
    client = EmbeddingClient(api_key="", client=httpx.Client(transport=httpx.MockTransport(
        lambda request: httpx.Response(200, json={})
    )))
    try:
        with pytest.raises(ProjectQuestionError):
            client(["第一段"])
    finally:
        client._client.close()


def test_default_project_index_exists_and_loads():
    assert Path(DEFAULT_PROJECT_INDEX_PATH).exists()
    loaded = load_project_index(BANK)
    assert len(loaded.entries) == 155


def test_project_index_build_and_load(tmp_path):
    path = tmp_path / "cards.json"
    built = build_project_index(BANK, path, encoder=lambda batch: [_unit(2) for _ in batch])
    loaded = load_project_index(BANK, path)

    assert len(built.entries) == 155
    assert loaded.entries == built.entries
    assert loaded.vectors == built.vectors
