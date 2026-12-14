"""每答完一轮，决定下一步做什么。纯函数，不调大模型，方便写单测、答辩时讲清楚。"""
from __future__ import annotations

from dataclasses import dataclass

from ..schemas import Question, TurnEvaluation
from .rules import GIVE_UP_SCORE


@dataclass
class Decision:
    action: str                 # follow_up_bank / follow_up_missing / pull_back / next
    follow_up_text: str = ""    # 预写追问的原文，或要追问的遗漏要点
    reason: str = ""            # 写进日志和报告，答辩时能指出每一步为什么这样走


def decide(question: Question, evaluation: TurnEvaluation, *, answer_text: str,
           follow_ups_done: int, limit: int, used_follow_ups: set[str],
           pulled_back: bool) -> Decision:
    """规则按顺序判断，命中第一条就返回。

    1. 基本没答上（说不会，或平均分低于门槛）：不追，换题。
    2. 跑题：这道题还没拉回过就拉回原题，拉回过还跑题就换题。
    3. 追问次数已到上限：换题。
    4. 回答里出现了预写追问的触发词：按题库追问。
    5. 有遗漏的要点：针对第一条遗漏追问。
    6. 都没有：换题。
    """
    if evaluation.gave_up or evaluation.overall < GIVE_UP_SCORE:
        return Decision("next", reason=f"基本没答上（均分 {evaluation.overall}），换题")

    if evaluation.off_topic:
        if not pulled_back:
            return Decision("pull_back", reason="回答跑题，拉回原题")
        return Decision("next", reason="拉回后仍然跑题，换题")

    if follow_ups_done >= limit:
        return Decision("next", reason=f"本题已追问 {follow_ups_done} 次，达到上限 {limit}")

    haystack = answer_text.lower() + " " + " ".join(evaluation.keywords).lower()
    for fu in question.follow_ups:
        if fu.question in used_follow_ups:
            continue
        hit = next((t for t in fu.trigger if t.lower() in haystack), None)
        if hit:
            return Decision("follow_up_bank", follow_up_text=fu.question,
                            reason=f"回答提到「{hit}」，按题库追问")

    if evaluation.missed_points:
        point = evaluation.missed_points[0]
        return Decision("follow_up_missing", follow_up_text=point,
                        reason=f"漏了要点「{point}」，针对追问")

    return Decision("next", reason="要点基本答全，换题")
