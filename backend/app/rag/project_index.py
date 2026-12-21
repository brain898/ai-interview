"""项目题卡索引的默认路径、构建和加载。"""
from __future__ import annotations

import logging
from functools import lru_cache
from pathlib import Path
from threading import Lock

from ..config import KNOWLEDGE_BASE_DIR
from ..interview.question_bank import QuestionBank
from ..schemas import Question
from .embedding import EmbeddingClient
from .project_questions import (
    RUBRIC_FILE,
    ContextTurn,
    Encoder,
    Mode,
    PointKey,
    QuestionIndex,
    Rubric,
    SelectedQuestion,
    Selector,
    load_rubrics,
    next_project_turn,
    project_template,
)

DEFAULT_PROJECT_INDEX_PATH = KNOWLEDGE_BASE_DIR / "project_question_index.json"
logger = logging.getLogger(__name__)


def build_project_index(bank: QuestionBank, path: Path = DEFAULT_PROJECT_INDEX_PATH,
                        encoder: Encoder | None = None) -> QuestionIndex:
    """用 BAAI/bge-m3 生成 155 条题卡向量并写入本地矩阵。"""
    return QuestionIndex.build(bank, path, encoder or EmbeddingClient())


@lru_cache(maxsize=4)
def load_project_index(bank: QuestionBank,
                       path: Path = DEFAULT_PROJECT_INDEX_PATH) -> QuestionIndex:
    """加载默认题卡索引；同一题库对象只读一次磁盘矩阵。"""
    return QuestionIndex.load(bank, path)


class ProjectTurnRetriever:
    """面试引擎项目环节的题卡入口。

    默认索引、评分映射和向量客户端在第一次进入项目环节时才加载，加载失败
    或选题失败都退回项目模板，不中断面试。
    """

    def __init__(self, bank: QuestionBank, *, index_path: Path = DEFAULT_PROJECT_INDEX_PATH,
                 rubric_path: Path = RUBRIC_FILE, encoder: Encoder | None = None,
                 ask: Selector | None = None, mode: Mode = "rrf"):
        self.bank = bank
        self.index_path = index_path
        self.rubric_path = rubric_path
        self.mode = mode
        self._encoder = encoder
        self._ask = ask
        self._index: QuestionIndex | None = None
        self._rubrics: list[Rubric] | None = None
        self._resources_loaded = False
        self._lock = Lock()

    @property
    def encoder(self) -> Encoder:
        if self._encoder is None:
            self._encoder = EmbeddingClient()
        return self._encoder

    def _load(self):
        if not self._resources_loaded:
            with self._lock:
                if not self._resources_loaded:
                    try:
                        self._index = load_project_index(self.bank, self.index_path)
                        self._rubrics = load_rubrics(self.bank, self.rubric_path)
                    except Exception:
                        logger.exception("项目题卡索引或评分映射加载失败，项目环节退回项目模板")
                        self._index = None
                        self._rubrics = None
                    self._resources_loaded = True
        return self._index, self._rubrics

    def __call__(self, *, position: str, intro: str, recent: str, project: str,
                 exclude: set[str], difficulty: tuple[int, int],
                 history: tuple[ContextTurn, ...] = (),
                 used_points: tuple[PointKey, ...] = (), rng=None
                 ) -> SelectedQuestion | Question | None:
        try:
            index, rubrics = self._load()
            if index is None or rubrics is None:
                return project_template(self.bank, position, project=project,
                                        exclude=set(exclude), difficulty=difficulty, rng=rng)
            return next_project_turn(
                index, rubrics, position=position, intro=intro, recent=recent,
                project=project, exclude=set(exclude), difficulty=difficulty,
                encoder=self.encoder, history=history, used_points=used_points,
                ask=self._ask, rng=rng, mode=self.mode,
            )
        except Exception:
            logger.exception("项目题卡检索失败，退回项目模板：position=%s", position)
            return project_template(self.bank, position, project=project,
                                    exclude=set(exclude), difficulty=difficulty, rng=rng)


if __name__ == "__main__":
    loaded = build_project_index(QuestionBank.load())
    print(f"已生成 {len(loaded.entries)} 条题卡向量")
