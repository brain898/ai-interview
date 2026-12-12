"""占位用的关键词评估器。

只看参考要点里的词有没有出现在回答里，不调大模型。用途：
1. 负责人 D 的大模型评估器写好之前，让引擎能跑通整场面试；
2. 单测里给出可预期的分数；
3. 答辩现场大模型调用失败时兜底。

接口和正式评估器一样：evaluate(question, answer, chunks) -> TurnEvaluation。
"""
from __future__ import annotations

import re

from ..schemas import Answer, Chunk, Question, TurnEvaluation

GIVE_UP_PHRASES = ("不会", "不知道", "不清楚", "没了解过", "没学过", "忘了")
QUOTED_NAME = re.compile(r"[「“\"]([^」”\"]{2,20})[」”\"]")
PROJECT_PATTERN = re.compile(
    r"(?:做过|做了|开发了|负责过?|参与了?)(?:一个|一款)?"
    r"([^，。,.；;「」“”\"]{2,16}?(?:系统|平台|小程序|网站|App|app)|[^，。,.；;「」“”\"]{2,16}?(?=项目))")


def extract_projects(text: str) -> list[str]:
    """从自我介绍里抽项目名。优先取引号里的名字，其次按「做过一个……项目/系统」的说法抽。"""
    names = [n for n in QUOTED_NAME.findall(text)]
    names += [n.strip() for n in PROJECT_PATTERN.findall(text) if n.strip() not in names]
    return list(dict.fromkeys(n for n in names if n))


def _terms(point: str) -> list[str]:
    """把「数组 + 链表 + 红黑树」拆成 [数组, 链表, 红黑树]。"""
    parts = re.split(r"[\s+＋、，,/与和及（）()]+", point)
    return [p for p in parts if len(p) >= 2]


class KeywordEvaluator:
    def __init__(self):
        self._turn = 0

    def evaluate(self, question: Question, answer: Answer, chunks: list[Chunk]) -> TurnEvaluation:
        self._turn += 1
        text = answer.text.strip()
        low = text.lower()

        if question.id == "self_intro":
            projects = extract_projects(text)
            return TurnEvaluation(question_id="self_intro", turn_index=self._turn,
                                  scores={d: 3 for d in ("correctness", "depth", "logic", "job_fit", "fluency")},
                                  overall=3, keywords=projects, comment="占位评估：自我介绍只提取项目名")

        hit, missed = [], []
        for p in question.key_points:
            terms = _terms(p) or [p]
            (hit if any(t.lower() in low for t in terms) else missed).append(p)
        ratio = len(hit) / len(question.key_points) if question.key_points else 0.6

        gave_up = len(text) < 6 or (len(text) < 40 and any(s in text for s in GIVE_UP_PHRASES))
        keywords = sorted({t for fu in question.follow_ups for t in fu.trigger if t.lower() in low}
                          | {t for p in hit for t in _terms(p) if t.lower() in low})

        base = 1 if gave_up else round(1 + 4 * ratio, 1)
        length_bonus = 0.5 if len(text) > 120 else 0
        scores = {
            "correctness": base,
            "depth": max(1.0, round(base - 0.5 + length_bonus, 1)),
            "logic": 1.0 if gave_up else 3.0,
            "job_fit": 1.0 if gave_up else 3.0,
            "fluency": 3.0,
        }
        overall = round(sum(scores[d] for d in ("correctness", "depth", "logic", "job_fit")) / 4, 2)
        return TurnEvaluation(
            question_id=question.id, turn_index=self._turn, scores=scores, overall=overall,
            hit_points=hit, missed_points=missed, keywords=keywords, gave_up=gave_up,
            comment=f"占位评估：命中 {len(hit)}/{len(question.key_points)} 个要点",
        )
