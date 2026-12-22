"""正式逐题评估器：调用大模型，失败时退回关键词评估器。

输入包含所属主问题、当轮实际问句、同一题组此前问答、已覆盖要点、检索片段和本轮校对后的回答。
不把整份简历或其他题目的答案当作本题证据，也不传入面试官语气评价历史。
"""
from __future__ import annotations

import json
import logging
from typing import Any

from .. import llm
from ..asr import analyze_expression
from ..schemas import Answer, Chunk, EvalContext, Question, TurnEvaluation
from .placeholder import KeywordEvaluator

log = logging.getLogger(__name__)

DIMENSIONS = ("correctness", "depth", "logic", "job_fit", "fluency")
CONTENT_DIMENSIONS = ("correctness", "depth", "logic", "job_fit")

SYSTEM_PROMPT = """你是模拟面试的逐题评估老师，只根据这一轮的实际提问和候选人回答打分。
要求：
- 只输出一个 JSON 对象，不要 Markdown、代码块或多余解释。
- scores 必须包含五个维度，每个维度 1 到 5 分：correctness 正确性、depth 深度、logic 逻辑、job_fit 岗位匹配、fluency 表达。
- fluency 结合 expression_stats 和回答结构判断；duration_estimated 为 true 时语速只是估算，不能因此扣分。
- 首先判断本轮回答是否直接回应了 actual_question（本轮实际展示给候选人的问句）。
- 当 is_follow_up 为 true 时：
  1) 只要候选人正面回答了 actual_question，即使没有重复 main_question 或 prior_qa 里已经讲过的内容，也绝不能判 off_topic=true，也不能因此扣分；
  2) covered_points 中已经答到的要点不要再放进 missed_points，不要重复扣分；
  3) 没有被问到的维度或延伸点不要当作错误。
- hit_points 记录本轮新覆盖或呼应的要点；missed_points 按重要程度排序，只列尚未覆盖且与题目相关的关键要点。
- knowledge_chunks 包含岗位知识库的核心讲解、常见误区、优秀回答范例和打分要点，判断正确性和深度时以它和参考要点为准；只评价本轮问到的范围，打分要点中属于其他追问的要求不作为本轮扣分依据；回答犯了其中列出的常见误区，要在 comment 里点明。片段与题目无关时忽略它。
- keywords 是回答里出现的技术词和项目名；evidence 是支撑打分的原句，必须能在回答原文中找到。
- off_topic 表示回答与 actual_question 无关（自我介绍也要判断）；gave_up 表示候选人说不会、不清楚或基本没答。
- comment 用 2-4 句中文：先指出答得好的地方或最突出的问题，再说明缺少的关键点或原因，最后给 1 条具体、可执行的改进建议。不要编造回答里没有的内容。
- 不要评价面试官，不要假设题目范围以外的经历。"""

RESULT_SHAPE = """{
  "scores": {"correctness": 1-5, "depth": 1-5, "logic": 1-5, "job_fit": 1-5, "fluency": 1-5},
  "hit_points": ["..."],
  "missed_points": ["..."],
  "keywords": ["..."],
  "off_topic": false,
  "gave_up": false,
  "comment": "...",
  "evidence": ["..."]
}"""


def _string_list(value: Any, field: str) -> list[str]:
    if value is None:
        return []
    if isinstance(value, str):
        value = [value]
    if not isinstance(value, list):
        raise ValueError(f"{field} 不是数组")
    result: list[str] = []
    for item in value:
        if not isinstance(item, (str, int, float)):
            raise ValueError(f"{field} 里有非文字内容")
        text = str(item).strip()
        if text and text not in result:
            result.append(text)
    return result


def _score(value: Any, field: str) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float, str)):
        raise ValueError(f"{field} 不是数字")
    try:
        number = float(value)
    except (TypeError, ValueError) as exc:
        raise ValueError(f"{field} 不是数字") from exc
    if not 1 <= number <= 5:
        raise ValueError(f"{field} 不在 1 到 5 之间")
    return round(number, 2)


def _bool(value: Any, field: str) -> bool:
    if not isinstance(value, bool):
        raise ValueError(f"{field} 不是布尔值")
    return value


class LLMEvaluator:
    """大模型评估器。任何解析或网络失败都退回 KeywordEvaluator，不打断面试。"""

    def __init__(self, questions=None):
        self._turn = 0
        self._fallback = KeywordEvaluator(questions)

    def evaluate(self, question: Question, answer: Answer, chunks: list[Chunk],
                 context: EvalContext | None = None) -> TurnEvaluation:
        self._turn += 1
        try:
            data = self._ask(question, answer, chunks, context)
            return self._parse(data, question, answer, context)
        except Exception as exc:  # 大模型超时、解析失败、字段不合法都用关键词兜底
            log.warning("逐题评估失败，退回关键词评估：%s", exc)
            self._fallback._turn = self._turn - 1
            result = self._fallback.evaluate(question, answer, chunks, context=context)
            result.turn_index = self._turn
            result.comment = "[兜底] " + (result.comment or "评估服务暂不可用，使用关键词评估")
            return result

    def _ask(self, question: Question, answer: Answer, chunks: list[Chunk],
             context: EvalContext | None) -> dict:
        # 语音表达统计看原转写，内容评分看校对后文本
        raw = answer.asr.raw_text if answer.input_type == "voice" and answer.asr else answer.text
        duration = answer.duration_sec if answer.input_type == "voice" else None
        stats = analyze_expression(raw, duration)
        main_q = context.main_question if context and context.main_question else question.question
        actual_q = context.actual_question if context and context.actual_question else question.question
        is_follow_up = bool(context and context.is_follow_up)
        prior_qa = [
            {"question": item.question[:400], "answer": item.answer[:600]}
            for item in (context.prior_qa if context else [])
        ]
        covered = list(context.covered_points) if context else []

        payload = {
            "question": {
                "id": question.id,
                "type": question.type,
                "topic": question.topic,
                "difficulty": question.difficulty,
                "main_question": main_q,
                "actual_question": actual_q,
                "is_follow_up": is_follow_up,
                "key_points": question.key_points,
            },
            "prior_qa": prior_qa,
            "covered_points": covered,
            "answer": answer.text,
            "expression_stats": stats.model_dump(),
            "knowledge_chunks": [
                {
                    "topic": chunk.topic,
                    "section": chunk.section,
                    "text": chunk.text[:1200],
                    "score": chunk.score,
                }
                for chunk in chunks[:5]
            ],
        }
        messages = [
            {"role": "system", "content": SYSTEM_PROMPT + "\n\n输出结构：\n" + RESULT_SHAPE},
            {"role": "user", "content": "请评估这一轮回答：\n" + json.dumps(payload, ensure_ascii=False)},
        ]
        return llm.chat_json(messages, temperature=0.1, max_tokens=1200, timeout=30)

    def _parse(self, data: Any, question: Question, answer: Answer,
               context: EvalContext | None) -> TurnEvaluation:
        if not isinstance(data, dict):
            raise ValueError("模型返回的不是对象")
        raw_scores = data.get("scores")
        if not isinstance(raw_scores, dict):
            raise ValueError("scores 不是对象")
        scores = {dim: _score(raw_scores.get(dim), f"scores.{dim}") for dim in DIMENSIONS}

        covered = set(context.covered_points) if context else set()
        hit_points = _string_list(data.get("hit_points"), "hit_points")
        missed_points = [
            p for p in _string_list(data.get("missed_points"), "missed_points")
            if p not in hit_points and p not in covered
        ]
        keywords = _string_list(data.get("keywords"), "keywords")[:10]
        evidence = _string_list(data.get("evidence"), "evidence")[:5]

        # 只保留确实出现在回答里的证据，避免把模型编的句子写进报告。
        answer_text = answer.text or ""
        evidence = [item for item in evidence if item in answer_text]

        comment = str(data.get("comment", "")).strip()
        if not comment:
            raise ValueError("comment 为空")

        actual_q = context.actual_question if context and context.actual_question else question.question
        overall = round(sum(scores[d] for d in CONTENT_DIMENSIONS) / len(CONTENT_DIMENSIONS), 2)
        return TurnEvaluation(
            question_id=question.id,
            turn_index=self._turn,
            scores=scores,
            overall=overall,
            hit_points=hit_points,
            missed_points=missed_points,
            keywords=keywords,
            off_topic=_bool(data.get("off_topic"), "off_topic"),
            gave_up=_bool(data.get("gave_up"), "gave_up"),
            comment=comment[:600],
            evidence=evidence,
            asked_question=actual_q,
        )
