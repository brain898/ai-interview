"""项目题卡的查询向量编码。只使用已有 httpx，不引入新依赖。"""
from __future__ import annotations

import time
from collections.abc import Sequence
from math import isfinite

import httpx

from ..config import get
from .project_questions import DIMENSION, MODEL, ProjectQuestionError

DEFAULT_BASE_URL = "https://api.siliconflow.cn/v1"


class EmbeddingClient:
    """OpenAI 兼容的 embeddings 客户端，校验模型、顺序和向量维数。"""

    def __init__(self, *, api_key: str | None = None, base_url: str | None = None,
                 model: str | None = None, timeout: float = 25.0,
                 retry_delays: Sequence[float] = (1.5, 3.0, 6.0),
                 client: httpx.Client | None = None):
        self.api_key = api_key if api_key is not None else get("RAG_EMBED_API_KEY")
        self.base_url = (base_url or get("RAG_EMBED_BASE_URL", DEFAULT_BASE_URL)).rstrip("/")
        self.model = model or MODEL
        self.timeout = timeout
        self.retry_delays = tuple(retry_delays)
        self._client = client

    def _make_client(self) -> httpx.Client:
        return httpx.Client(
            base_url=self.base_url,
            headers={"Authorization": f"Bearer {self.api_key}"},
            timeout=self.timeout,
            trust_env=get("RAG_EMBED_USE_PROXY", "false").lower() == "true",
        )

    def _parse(self, response: httpx.Response, count: int) -> list[list[float]]:
        try:
            payload = response.json()
        except ValueError as exc:
            raise ProjectQuestionError("向量接口没有返回 JSON") from exc
        if not isinstance(payload, dict) or payload.get("model") != self.model:
            raise ProjectQuestionError("向量服务模型不符")
        rows = payload.get("data")
        if not isinstance(rows, list) or len(rows) != count:
            raise ProjectQuestionError("向量接口返回数量异常")
        try:
            rows = sorted(rows, key=lambda row: row["index"])
        except (KeyError, TypeError) as exc:
            raise ProjectQuestionError("向量接口返回顺序异常") from exc
        if [row.get("index") for row in rows] != list(range(count)):
            raise ProjectQuestionError("向量接口返回顺序异常")
        vectors = []
        for row in rows:
            vector = row.get("embedding")
            if not isinstance(vector, list) or len(vector) != DIMENSION:
                raise ProjectQuestionError("题卡向量维数不符")
            if any(type(value) not in (float, int) or not isfinite(value) for value in vector):
                raise ProjectQuestionError("题卡向量含无效分量")
            if all(value == 0 for value in vector):
                raise ProjectQuestionError("无效题卡向量模长")
            vectors.append(vector)
        return vectors

    def __call__(self, texts: list[str]) -> list[list[float]]:
        if not texts:
            return []
        if not self.api_key:
            raise ProjectQuestionError("没有配置 RAG_EMBED_API_KEY")
        payload = {"model": self.model, "input": list(texts), "encoding_format": "float"}
        client = self._client or self._make_client()
        owns_client = self._client is None
        try:
            attempts = len(self.retry_delays) + 1
            for attempt in range(attempts):
                try:
                    response = client.post("/embeddings", json=payload)
                except httpx.TransportError as exc:
                    if attempt + 1 >= attempts:
                        raise ProjectQuestionError("向量接口连接失败") from exc
                else:
                    if response.status_code == 200:
                        return self._parse(response, len(texts))
                    if (response.status_code not in (408, 409, 429)
                            and response.status_code < 500):
                        raise ProjectQuestionError(f"向量接口 HTTP {response.status_code}")
                    if attempt + 1 >= attempts:
                        raise ProjectQuestionError(f"向量接口 HTTP {response.status_code}")
                time.sleep(self.retry_delays[attempt])
            raise ProjectQuestionError("向量接口调用失败")
        finally:
            if owns_client:
                client.close()
