"""评估报告生成。

build_report(record, weights) 对应 docs/接口约定.md 第一节第 8 条。
汇总调用大模型失败时，只用逐题结果拼一份简版报告，并把 degraded 设为 true。
"""
from __future__ import annotations

import json
import logging
import uuid
from datetime import datetime
from pathlib import Path
from typing import Any

from .. import llm
from ..config import QUESTION_BANK_DIR
from ..schemas import (PerQuestion, Problem, Report, SessionRecord,
                       Suggestion, TurnEvaluation)

log = logging.getLogger(__name__)

DIMENSIONS = ("correctness", "depth", "logic", "job_fit", "fluency")
DIMENSION_LABELS = {
    "correctness": "正确性",
    "depth": "深度",
    "logic": "逻辑",
    "job_fit": "岗位匹配",
    "fluency": "表达",
}
WEIGHTS_FILE = Path(__file__).with_name("weights.json")

SUMMARY_PROMPT = """你是模拟面试的报告分析老师。请根据逐题评估结果写报告摘要。
只输出一个 JSON 对象，不要 Markdown 或解释：
{
  "highlights": ["最多 3 条具体亮点"],
  "problems": [{"question_id": "题号", "quote": "学生原话", "issue": "具体问题"}],
  "suggestions": [{"priority": "P0 或 P1 或 P2", "text": "可执行建议"}]
}
要求：
- problems 最多 5 条；每条 quote 必须逐字摘自对应学生的回答，不能改写或编造。
- question_id 必须来自给定的题目列表。
- issue 要写清具体漏了什么、说错什么或结构哪里有问题，并说明它如何影响回答效果；不要只写“不够深入”“需要加强”。
- suggestions 最多 5 条；每条要说明先做什么、补什么、怎么练，至少包含一个可以直接执行的动作。P0 只给最关键的问题，没有 P0 就不写 P0。
- highlights 必须来自真实回答，不要空泛夸赞。"""


def load_weights(position: str) -> dict[str, float]:
    data = json.loads(WEIGHTS_FILE.read_text(encoding="utf-8"))
    if position not in data:
        raise ValueError(f"weights.json 没有岗位 {position} 的权重")
    raw = data[position]
    weights = {dim: float(raw.get(dim, 0)) for dim in DIMENSIONS}
    if set(raw) != set(DIMENSIONS):
        raise ValueError(f"{position} 的权重维度不完整")
    if abs(sum(weights.values()) - 1) > 1e-6:
        raise ValueError(f"{position} 的权重加起来不是 1")
    return weights


def _load_question_meta() -> dict[str, dict]:
    meta: dict[str, dict] = {}
    if not QUESTION_BANK_DIR.exists():
        return meta
    for path in sorted(QUESTION_BANK_DIR.glob("*.json")):
        for item in json.loads(path.read_text(encoding="utf-8")):
            meta[item["id"]] = item
    return meta


def _valid_topics(meta: dict[str, dict], position: str) -> set[str]:
    # 只接受当前岗位（以及共用题库）的技术题、场景题考点，避免跨岗位同名考点混入薄弱点。
    return {item.get("topic", "") for item in meta.values()
            if item.get("type") in ("tech", "scene")
            and item.get("position") in (position, "common")
            and item.get("topic")}


def _project_names(record: SessionRecord) -> list[str]:
    from .placeholder import extract_projects

    for turn in record.turns:
        if turn.role == "student" and turn.question_id == "self_intro":
            return extract_projects(turn.text)
    return []


def _question_texts(record: SessionRecord, meta: dict[str, dict]) -> dict[str, str]:
    names = _project_names(record)
    project_index = 0
    texts: dict[str, str] = {}
    for q in record.questions:
        bank = meta.get(q.question_id)
        text = bank.get("question", "") if bank else ""
        if q.question:
            texts[q.question_id] = q.question
            if "{project}" in text:
                project_index += 1
            continue
        if text and "{project}" in text:
            name = names[project_index % len(names)] if names else "你做过的一个项目"
            project_index += 1
            text = text.replace("{project}", name)
        if not text:
            # 题库里查不到时，退回面试官第一次问这道题的原话。
            for turn in record.turns:
                if turn.role == "interviewer" and turn.question_id == q.question_id:
                    text = turn.text
                    break
        texts[q.question_id] = text
    return texts


def _student_turns(record: SessionRecord):
    return [t for t in record.turns
            if t.role == "student" and t.question_id != "reverse_qa"]


def _evaluation_pairs(record: SessionRecord) -> list[tuple[TurnEvaluation, Any]]:
    """逐题评估和对应的学生回答。两者顺序一致，按顺序配对。"""
    students = _student_turns(record)
    return list(zip(record.evaluations, students))


def _answers_by_question(pairs: list[tuple[TurnEvaluation, Any]]) -> dict[str, str]:
    result: dict[str, str] = {}
    for ev, turn in pairs:
        result[ev.question_id] = (result.get(ev.question_id, "") + "\n" + turn.text).strip()
    return result


def _clean_comment(comment: str) -> str:
    text = (comment or "").strip()
    while True:
        for prefix in ("占位评估：", "[兜底]"):
            if text.startswith(prefix):
                text = text[len(prefix):].strip()
                break
        else:
            break
    return text[:600]


def _dimension_scores(evaluations: list[TurnEvaluation]) -> dict[str, float]:
    if not evaluations:
        return {dim: 1.0 for dim in DIMENSIONS}
    result: dict[str, float] = {}
    for dim in DIMENSIONS:
        values = [e.scores[dim] for e in evaluations if dim in e.scores]
        result[dim] = round(sum(values) / len(values), 1) if values else 1.0
    return result


def _total_score(dimensions: dict[str, float], weights: dict[str, float]) -> int:
    # 线性换算：1 分对应 0，5 分对应 100，再按岗位权重加权。
    score = sum(weights[d] * (dimensions.get(d, 1.0) - 1) / 4 * 100 for d in DIMENSIONS)
    return max(0, min(100, round(score)))


def _reference_label(chunk_id: str) -> str:
    """chunk_id 形如 java_backend/Redis.md#Redis#常见误区，报告里显示「Redis · 常见误区」。"""
    parts = chunk_id.split("#")
    return f"{parts[1]} · {parts[2]}" if len(parts) >= 3 else chunk_id


def _references(record: SessionRecord) -> dict[str, list[str]]:
    result: dict[str, list[str]] = {}
    for turn in _student_turns(record):
        labels = result.setdefault(turn.question_id or "", [])
        for chunk_id in turn.references:
            label = _reference_label(chunk_id)
            if label not in labels:
                labels.append(label)
    return result


def _per_question(record: SessionRecord, texts: dict[str, str],
                  meta: dict[str, dict], pairs: list[tuple[TurnEvaluation, Any]]) -> list[dict]:
    comments: dict[str, list[str]] = {}
    for ev, _ in pairs:
        text = _clean_comment(ev.comment)
        if text and text not in comments.setdefault(ev.question_id, []):
            comments[ev.question_id].append(text)
    references = _references(record)
    result = []
    for q in record.questions:
        topic = q.topic or meta.get(q.question_id, {}).get("topic", "")
        result.append({
            "question_id": q.question_id,
            "question": texts.get(q.question_id, ""),
            "topic": topic,
            "score": round(q.score, 2),
            "comment": "\n".join(comments.get(q.question_id, []))[:1200],
            "references": references.get(q.question_id, [])[:3],
        })
    return result


def _fallback_problems(record: SessionRecord, pairs: list[tuple[TurnEvaluation, Any]],
                       limit: int = 5) -> list[Problem]:
    worst: dict[str, tuple[TurnEvaluation, str, str]] = {}
    for ev, turn in pairs:
        answer = (turn.text or "").strip()
        if not answer:
            continue
        is_problem = ev.gave_up or ev.off_topic or bool(ev.missed_points) or ev.overall < 3
        if not is_problem:
            continue
        old = worst.get(ev.question_id)
        if old is None or ev.overall < old[0].overall:
            quote = ev.evidence[0] if ev.evidence and ev.evidence[0] in answer else answer[:100]
            if ev.gave_up:
                issue = "没有作答，无法体现掌握程度"
            elif ev.off_topic:
                issue = "回答与问题无关"
            elif ev.missed_points:
                issue = "漏掉要点：" + "、".join(ev.missed_points[:3]) + "，导致回答缺少关键细节"
            else:
                issue = _clean_comment(ev.comment) or "回答不完整，需要补充细节"
            worst[ev.question_id] = (ev, quote, issue)  # type: ignore[assignment]
    ordered = sorted(worst.items(), key=lambda item: item[1][0].overall)[:limit]
    return [Problem(question_id=qid, quote=item[1], issue=item[2]) for qid, item in ordered]


def _positive_comment_text(comment: str) -> str:
    """从点评里取出亮点部分，避免把“漏掉要点/建议补充”误当成亮点。"""
    text = _clean_comment(comment)
    for marker in ("。建议", "；建议", "，建议", "。但", "，但", "但漏", "。不过", "，不过"):
        index = text.find(marker)
        if index > 0:
            text = text[:index].strip()
            break
    if text.startswith(("建议", "需要", "应该", "下一步")):
        return ""
    # 「可以准确区分」「先解释了」也可能在描述学生已经做到的事。
    if text.startswith(("可以先", "可以再", "可以补充", "可以尝试", "可以考虑", "可以进一步",
                        "可以结合", "可以改为", "可以多", "可以用")):
        return ""
    if text.startswith("先") and "了" not in text.split("。", 1)[0].replace("了解", ""):
        return ""
    return text


def _fallback_highlights(per_question: list[dict], pairs: list[tuple[TurnEvaluation, Any]]) -> list[str]:
    result: list[str] = []
    for item in sorted(per_question, key=lambda x: x["score"], reverse=True):
        # 分数不高时，逐题点评里主要是问题描述；不能仅因为没有“命中”二字就当作亮点。
        if item["score"] < 3.5:
            continue
        comments = [ev.comment for ev, _ in pairs if ev.question_id == item["question_id"]]
        for raw in comments:
            text = _positive_comment_text(raw)
            if text and "命中" not in text and text not in result:
                result.append(text)
                break
        if len(result) >= 3:
            break
    return result


def _fallback_suggestions(per_question: list[dict], pairs: list[tuple[TurnEvaluation, Any]]) -> list[Suggestion]:
    result: list[Suggestion] = []
    seen: set[str] = set()
    for item in sorted(per_question, key=lambda x: x["score"]):
        evs = [ev for ev, _ in pairs if ev.question_id == item["question_id"]]
        if not evs:
            continue
        ev = min(evs, key=lambda x: x.overall)
        parts: list[str] = []
        if ev.gave_up:
            parts.append("先复述题目，按“结论—要点—例子”分点回答；不会的部分标出来，先讲清掌握的内容")
        if ev.off_topic:
            parts.append("先复述并正面回答问题，再补充相关经历，检查每句话是否在回应题目")
        if ev.missed_points:
            parts.append("补齐：" + "、".join(ev.missed_points[:3])
                         + "；先用自己的话复述每个要点的作用，再结合一个项目例子说明")
        if not parts:
            if ev.overall >= 3:
                continue
            # 低分但模型没有给出漏要点、跑题或放弃标记时，也要给一条能执行的建议。
            weakest = min(DIMENSIONS, key=lambda dim: ev.scores.get(dim, 0))
            label = DIMENSION_LABELS.get(weakest, weakest)
            parts.append(f"先用“结论—要点—例子”重答一遍，重点补强{label}：逐点说明原因，"
                         "再选一个要点结合项目或练习中的例子说明")
        topic = item.get("topic") or "这道题"
        text = f"复习「{topic}」：" + "；".join(parts)
        if text in seen:
            continue
        seen.add(text)
        result.append(Suggestion(priority="P0" if item["score"] < 2.5 else "P1", text=text))
        if len(result) >= 5:
            break
    return result


def _summary_input(record: SessionRecord, per_question: list[dict],
                   texts: dict[str, str], pairs: list[tuple[TurnEvaluation, Any]]) -> dict:
    by_question: dict[str, list[dict]] = {}
    for ev, turn in pairs:
        by_question.setdefault(ev.question_id, []).append({
            "scores": ev.scores,
            "overall": ev.overall,
            "hit_points": ev.hit_points,
            "missed_points": ev.missed_points,
            "off_topic": ev.off_topic,
            "gave_up": ev.gave_up,
            "comment": _clean_comment(ev.comment),
            "answer": (turn.text or "")[:800],
        })
    return {
        "position": record.position,
        "tier_trace": [item.model_dump() for item in record.tier_trace],
        "per_question": [{
            "question_id": item["question_id"],
            "question": texts.get(item["question_id"], item["question"]),
            "topic": item["topic"],
            "score": item["score"],
            "evaluations": by_question.get(item["question_id"], []),
        } for item in per_question],
        "all_answers": [{
            "question_id": ev.question_id,
            "answer": (turn.text or "")[:800],
        } for ev, turn in pairs],
    }


def _parse_summary(data: Any, known_ids: set[str], answers: dict[str, str]
                   ) -> tuple[list[str], list[Problem], list[Suggestion]]:
    if not isinstance(data, dict) or not all(k in data for k in ("highlights", "problems", "suggestions")):
        raise ValueError("报告摘要缺少字段")
    if not all(isinstance(data[k], list) for k in ("highlights", "problems", "suggestions")):
        raise ValueError("报告摘要字段不是数组")

    highlights = [str(x).strip() for x in data["highlights"] if str(x).strip()][:3]
    problems: list[Problem] = []
    for item in data["problems"]:
        if not isinstance(item, dict):
            raise ValueError("problems 里有非对象")
        qid = str(item.get("question_id", "")).strip()
        quote = str(item.get("quote", "")).strip()
        issue = str(item.get("issue", "")).strip()
        if qid not in known_ids or not quote or not issue:
            raise ValueError("problems 字段不合法")
        if quote not in answers.get(qid, ""):
            raise ValueError("problems 的 quote 不是学生原话")
        problems.append(Problem(question_id=qid, quote=quote, issue=issue[:500]))
        if len(problems) >= 5:
            break

    suggestions: list[Suggestion] = []
    for item in data["suggestions"]:
        if not isinstance(item, dict):
            raise ValueError("suggestions 里有非对象")
        priority = str(item.get("priority", "")).upper()
        text = str(item.get("text", "")).strip()
        if priority not in ("P0", "P1", "P2") or not text:
            raise ValueError("suggestions 字段不合法")
        suggestions.append(Suggestion(priority=priority, text=text[:600]))
        if len(suggestions) >= 5:
            break
    return highlights, problems, suggestions


def _llm_summary(record: SessionRecord, per_question: list[dict], texts: dict[str, str],
                 pairs: list[tuple[TurnEvaluation, Any]],
                 known_ids: set[str], answers: dict[str, str]):
    payload = _summary_input(record, per_question, texts, pairs)
    messages = [
        {"role": "system", "content": SUMMARY_PROMPT},
        {"role": "user", "content": "请分析这场面试：\n" + json.dumps(payload, ensure_ascii=False)},
    ]
    data = llm.chat_json(messages, temperature=0.2, max_tokens=1800, timeout=25)
    return _parse_summary(data, known_ids, answers)


def build_report(record: SessionRecord | dict, weights: dict[str, float]) -> Report:
    if isinstance(record, dict):
        record = SessionRecord(**record)
    meta = _load_question_meta()
    texts = _question_texts(record, meta)
    pairs = _evaluation_pairs(record)
    answers = _answers_by_question(pairs)
    per_question = _per_question(record, texts, meta, pairs)
    dimensions = _dimension_scores(record.evaluations)
    total = _total_score(dimensions, weights)

    highlights = _fallback_highlights(per_question, pairs)
    problems = _fallback_problems(record, pairs)
    suggestions = _fallback_suggestions(per_question, pairs)
    degraded = False
    known_ids = {q.question_id for q in record.questions} | {"self_intro"}
    try:
        highlights, problems, suggestions = _llm_summary(
            record, per_question, texts, pairs, known_ids, answers)
    except Exception as exc:
        log.warning("报告汇总失败，使用逐题结果生成简版报告：%s", exc)
        degraded = True

    weak_topics: list[str] = []
    allowed_topics = _valid_topics(meta, record.position)
    for q in record.questions:
        if q.stage in ("tech", "scene") and q.score < 3 and q.topic in allowed_topics:
            if q.topic not in weak_topics:
                weak_topics.append(q.topic)

    created_at = datetime.now().astimezone().isoformat(timespec="seconds")
    suffix = record.session_id[2:] if record.session_id.startswith("s_") else uuid.uuid4().hex[:12]
    return Report(
        report_id="r_" + suffix,
        session_id=record.session_id,
        position=record.position,
        created_at=created_at,
        total_score=total,
        dimension_scores=dimensions,
        weights=weights,
        tier_trace=record.tier_trace,
        highlights=highlights,
        problems=problems,
        suggestions=suggestions,
        per_question=[PerQuestion(**item) for item in per_question],
        weak_topics=weak_topics,
        degraded=degraded,
    )
