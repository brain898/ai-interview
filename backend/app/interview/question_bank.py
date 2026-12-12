"""读题库、按条件挑题。题库文件格式见 docs/接口约定.md 第一节第 1 条。"""
from __future__ import annotations

import json
import random
from pathlib import Path

from ..config import QUESTION_BANK_DIR
from ..schemas import Question


class QuestionBank:
    def __init__(self, questions: list[Question]):
        self.questions = questions
        self.by_id = {q.id: q for q in questions}

    @classmethod
    def load(cls, directory: Path = QUESTION_BANK_DIR) -> "QuestionBank":
        questions: list[Question] = []
        for path in sorted(directory.glob("*.json")):
            for item in json.loads(path.read_text(encoding="utf-8")):
                questions.append(Question(**item))
        ids = [q.id for q in questions]
        dup = {i for i in ids if ids.count(i) > 1}
        if dup:
            raise ValueError(f"题库里有重复的 id：{sorted(dup)}")
        return cls(questions)

    def pick(self, *, position: str, qtype: str, difficulty: tuple[int, int],
             exclude: set[str], prefer_topics: list[str] | None = None,
             rng: random.Random | None = None) -> Question | None:
        """挑一道题。

        顺序：先在难度范围内找薄弱考点的题，没有就在难度范围内随机，
        难度范围内题用完了再放宽到任意难度，都没有返回 None。
        行为题两个岗位共用（position 为 common）。
        """
        rng = rng or random.Random()
        positions = {position, "common"}
        pool = [q for q in self.questions
                if q.type == qtype and q.position in positions and q.id not in exclude]
        in_range = [q for q in pool if difficulty[0] <= q.difficulty <= difficulty[1]]
        if prefer_topics:
            weak = [q for q in in_range if q.topic in prefer_topics]
            if weak:
                return rng.choice(weak)
        if in_range:
            return rng.choice(in_range)
        return rng.choice(pool) if pool else None
