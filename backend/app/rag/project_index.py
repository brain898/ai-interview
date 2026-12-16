"""项目题卡索引的默认路径、构建和加载。"""
from __future__ import annotations

from functools import lru_cache
from pathlib import Path

from ..config import KNOWLEDGE_BASE_DIR
from ..interview.question_bank import QuestionBank
from .embedding import EmbeddingClient
from .project_questions import Encoder, QuestionIndex

DEFAULT_PROJECT_INDEX_PATH = KNOWLEDGE_BASE_DIR / "project_question_index.json"


def build_project_index(bank: QuestionBank, path: Path = DEFAULT_PROJECT_INDEX_PATH,
                        encoder: Encoder | None = None) -> QuestionIndex:
    """用 BAAI/bge-m3 生成 155 条题卡向量并写入本地矩阵。"""
    return QuestionIndex.build(bank, path, encoder or EmbeddingClient())


@lru_cache(maxsize=4)
def load_project_index(bank: QuestionBank,
                       path: Path = DEFAULT_PROJECT_INDEX_PATH) -> QuestionIndex:
    """加载默认题卡索引；同一题库对象只读一次磁盘矩阵。"""
    return QuestionIndex.load(bank, path)


if __name__ == "__main__":
    loaded = build_project_index(QuestionBank.load())
    print(f"已生成 {len(loaded.entries)} 条题卡向量")
