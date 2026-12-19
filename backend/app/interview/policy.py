"""每答完一轮，决定下一步做什么。纯函数，不调大模型，方便写单测、答辩时讲清楚。"""
from __future__ import annotations

from dataclasses import dataclass

from ..schemas import Question, TurnEvaluation
from .rules import GAVE_UP_MAX_SCORE, GIVE_UP_SCORE


@dataclass
class Decision:
    action: str                 # follow_up_bank / follow_up_missing / follow_up_hint / pull_back / next
    follow_up_text: str = ""    # 预写追问的原文，或要追问的遗漏要点/方向提示词
    reason: str = ""            # 写进日志和报告，答辩时能指出每一步为什么这样走


def decide(question: Question, evaluation: TurnEvaluation, *, answer_text: str,
           follow_ups_done: int, limit: int, used_follow_ups: set[str],
           pulled_back: bool, style: str = "standard", hint_given: bool = False) -> Decision:
    """规则按顺序判断，命中第一条就返回。

    1. 练习模式下首次卡住（明确放弃或低分）：给一句方向提示，不泄露答案。
    2. 明确放弃、均分低于 2.0 且没有命中要点：换题。
    3. 跑题：这道题还没拉回过就拉回原题，拉回过还跑题就换题。
    4. 均分低于 1.5：基本没答上，换题。
    5. 追问次数已到上限：换题。
    6. 回答里出现了预写追问的触发词：按题库追问。
    7. 有遗漏的要点：针对第一条遗漏追问。
    8. 都没有：换题。
    """
    stuck = (
        (evaluation.gave_up and evaluation.overall < GAVE_UP_MAX_SCORE and not evaluation.hit_points)
        or (not evaluation.off_topic and evaluation.overall < GIVE_UP_SCORE)
    )
    if (
        style == "practice"
        and stuck
        and not hint_given
        and follow_ups_done < limit
        and question.type != "behavior"
    ):
        hint_direction = question.topic or "核心原理与使用场景"
        return Decision(
            "follow_up_hint",
            follow_up_text=hint_direction,
            reason=f"练习模式下暂未答出（均分 {evaluation.overall}），围绕「{hint_direction}」给一句方向提示",
        )

    if evaluation.gave_up and evaluation.overall < GAVE_UP_MAX_SCORE and not evaluation.hit_points:
        return Decision("next", reason=f"基本没答上（均分 {evaluation.overall}），换题")

    if evaluation.off_topic:
        if not pulled_back:
            return Decision("pull_back", reason="回答跑题，拉回原题")
        return Decision("next", reason="拉回后仍然跑题，换题")

    if evaluation.overall < GIVE_UP_SCORE:
        return Decision("next", reason=f"基本没答上（均分 {evaluation.overall}），换题")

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
