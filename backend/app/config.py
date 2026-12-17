"""读取配置。优先读环境变量，其次读仓库根目录的 .env。"""
from __future__ import annotations

import os
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[2]
KNOWLEDGE_BASE_DIR = REPO_ROOT / "knowledge_base"
QUESTION_BANK_DIR = KNOWLEDGE_BASE_DIR / "question_bank"
# 岗位清单。岗位还没最终定，换岗位只改这个文件和对应题库，代码不动。
POSITIONS_FILE = KNOWLEDGE_BASE_DIR / "positions.json"


def _load_dotenv(path: Path) -> dict[str, str]:
    values: dict[str, str] = {}
    if not path.exists():
        return values
    for line in path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, _, value = line.partition("=")
        values[key.strip()] = value.strip().strip('"').strip("'")
    return values


_DOTENV = _load_dotenv(REPO_ROOT / ".env")


def get(key: str, default: str = "") -> str:
    return os.environ.get(key) or _DOTENV.get(key) or default


class Settings:
    llm_base_url = get("LLM_BASE_URL", "https://dashscope.aliyuncs.com/compatible-mode/v1")
    llm_api_key = get("LLM_API_KEY") or get("DASHSCOPE_API_KEY")
    llm_model = get("LLM_MODEL", "deepseek-v4.1-flash")
    asr_provider = get("ASR_PROVIDER", "qwen-asr")
    asr_base_url = get("ASR_BASE_URL") or llm_base_url
    # 独立的语音服务必须单配密钥，避免将文本模型密钥发给其他服务。
    asr_api_key = get("ASR_API_KEY") or (llm_api_key if asr_base_url == llm_base_url else "")
    # 独立的 DeepSeek 语音密钥，不复用百炼或文本模型密钥。
    deepseek_asr_api_key = get("DEEPSEEK_ASR_API_KEY")
    paraformer_dir = Path(get("PARAFORMER_DIR", str(Path.home() / ".cache" / "ai-interview" / "paraformer-zh-en"))).expanduser()
    if not paraformer_dir.is_absolute():
        paraformer_dir = REPO_ROOT / paraformer_dir
    whisper_model = get("WHISPER_MODEL", "small")
    whisper_device = get("WHISPER_DEVICE", "cpu")
    llm_use_proxy = get("LLM_USE_PROXY", "false").lower() == "true"


settings = Settings()
