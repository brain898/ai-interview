"""调用大模型。只用 OpenAI 兼容的 /chat/completions，换哪家模型只改 .env。"""
from __future__ import annotations

import json
import re

import httpx

from .config import settings


class LLMError(RuntimeError):
    pass


def chat(messages: list[dict], *, temperature: float = 0.7, max_tokens: int = 800,
         json_mode: bool = False, timeout: float = 60, asr: bool = False) -> str:
    if asr:
        if not settings.asr_api_key:
            raise LLMError("没有配置语音识别密钥")
        # 语音接口只接收音频消息，不发送文本模型的思考和采样参数。
        return _complete({"model": "qwen3-asr-flash", "messages": messages, "stream": False},
                         settings.asr_base_url, settings.asr_api_key, timeout)
    if not settings.llm_api_key:
        raise LLMError("没有配置 LLM_API_KEY，请在仓库根目录的 .env 里填写")
    body: dict = {
        "model": settings.llm_model,
        "messages": messages,
        "temperature": temperature,
        "max_tokens": max_tokens,
        # 百炼的 DeepSeek 默认先「思考」再回答，面试官说一句话用不着，关掉能快一半
        "enable_thinking": False,
    }
    if json_mode:
        body["response_format"] = {"type": "json_object"}
    return _complete(body, settings.llm_base_url, settings.llm_api_key, timeout)


def _complete(body: dict, base_url: str, api_key: str, timeout: float) -> str:
    limits = httpx.Timeout(timeout, connect=min(5, timeout))
    try:
        with httpx.Client(timeout=limits, trust_env=settings.llm_use_proxy) as client:
            r = client.post(
                base_url.rstrip("/") + "/chat/completions",
                headers={"Authorization": f"Bearer {api_key}"},
                json=body,
            )
    except httpx.HTTPError as e:
        raise LLMError(f"连不上大模型接口：{e}") from e
    if r.status_code != 200:
        raise LLMError(f"大模型接口返回 {r.status_code}：{r.text[:300]}")
    try:
        content = r.json()["choices"][0]["message"]["content"]
    except (ValueError, TypeError, KeyError, IndexError) as exc:
        raise LLMError("模型响应格式异常") from exc
    if not isinstance(content, str):
        raise LLMError("模型没有返回文字")
    return content


def chat_json(messages: list[dict], **kwargs) -> dict:
    """要求模型输出 JSON 并解析。模型偶尔会包一层 ```json，这里剥掉。"""
    text = chat(messages, json_mode=True, temperature=kwargs.pop("temperature", 0.2), **kwargs)
    text = re.sub(r"^```(?:json)?\s*|\s*```$", "", text.strip())
    try:
        return json.loads(text)
    except json.JSONDecodeError as e:
        raise LLMError(f"模型没有按 JSON 输出：{text[:200]}") from e
