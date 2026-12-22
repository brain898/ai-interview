"""评估报告生成。

build_report(record, weights) 对应 docs/接口约定.md 第一节第 8 条。
新增：
- 逐题复盘明细（实际问题、原回答、遗漏要点、参考回答、各轮追问与上文）；
- 有简历时生成「简历与表现」证据对照（未考察不扣分、不虚构建议、自评不直接加减分）。
汇总调用大模型失败时，只用逐题结果拼一份简版报告，并把 degraded 设为 true。
"""
from __future__ import annotations

import json
import logging
import re
import uuid
from datetime import datetime
from pathlib import Path
from typing import Any

from .. import llm, rag
from ..config import QUESTION_BANK_DIR
from ..interview import rules
from ..schemas import (
    PerQuestion,
    PriorQA,
    Problem,
    QuestionRoundDetail,
    Report,
    ResumeAlignmentItem,
    SessionRecord,
    Suggestion,
    TurnEvaluation,
)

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
    return {
        item.get("topic", "") for item in meta.values()
        if item.get("type") in ("tech", "scene")
        and item.get("position") in (position, "common")
        and item.get("topic")
    }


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
        if q.stage == "project" and bank and bank.get("type") != "project":
            # 旧快照没有保存实际问句时，项目题卡从对话记录里回收问句。
            text = ""
        if text and "{project}" in text:
            name = names[project_index % len(names)] if names else "你做过的一个项目"
            project_index += 1
            text = text.replace("{project}", name)
        if not text:
            for turn in record.turns:
                if turn.role == "interviewer" and turn.question_id == q.question_id:
                    text = turn.text
                    break
        texts[q.question_id] = text
    return texts


def _student_turns_with_asked(record: SessionRecord) -> list[tuple[Any, str]]:
    """返回所有参与评估的非反问学生轮次及其对应的实际面试官问句。"""
    result: list[tuple[Any, str]] = []
    last_interviewer = ""
    for turn in record.turns:
        if turn.role == "interviewer":
            last_interviewer = turn.text
        elif turn.role == "student" and turn.question_id != "reverse_qa" and getattr(turn, "scored", True):
            asked = getattr(turn, "asked_question", "") or last_interviewer
            result.append((turn, asked))
    return result


def _evaluation_pairs(record: SessionRecord) -> list[tuple[TurnEvaluation, Any]]:
    """逐题评估和对应的学生回答。两者顺序一致，按顺序配对。"""
    students = [turn for turn, _ in _student_turns_with_asked(record)]
    return list(zip(record.evaluations, students))


def _evaluation_triples(record: SessionRecord) -> list[tuple[TurnEvaluation, Any, str]]:
    """逐题评估、学生回答、当时实际问句的三元组。"""
    students = _student_turns_with_asked(record)
    triples: list[tuple[TurnEvaluation, Any, str]] = []
    for ev, (turn, asked_from_turns) in zip(record.evaluations, students):
        actual = ev.asked_question or asked_from_turns
        triples.append((ev, turn, actual))
    return triples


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
    """每个维度先按题组（主问 65% + 追问均值 35%）合并，再汇总全场，避免重复追问改变整题权重。"""
    if not evaluations:
        return {dim: 1.0 for dim in DIMENSIONS}

    groups: dict[str, list[TurnEvaluation]] = {}
    for ev in evaluations:
        groups.setdefault(ev.question_id, []).append(ev)

    result: dict[str, float] = {}
    for dim in DIMENSIONS:
        group_scores: list[float] = []
        for group_evs in groups.values():
            vals = [e.scores[dim] for e in group_evs if dim in e.scores]
            if not vals:
                continue
            group_scores.append(rules.group_score(vals))
        result[dim] = round(sum(group_scores) / len(group_scores), 1) if group_scores else 1.0
    return result


def _total_score(dimensions: dict[str, float], weights: dict[str, float]) -> int:
    score = sum(weights[d] * (dimensions.get(d, 1.0) - 1) / 4 * 100 for d in DIMENSIONS)
    return max(0, min(100, round(score)))


def _reference_label(chunk_id: str) -> str:
    parts = chunk_id.split("#")
    return f"{parts[1]} · {parts[2]}" if len(parts) >= 3 else chunk_id


def _references(record: SessionRecord) -> dict[str, list[str]]:
    result: dict[str, list[str]] = {}
    for turn, _ in _student_turns_with_asked(record):
        labels = result.setdefault(turn.question_id or "", [])
        for chunk_id in turn.references:
            label = _reference_label(chunk_id)
            if label not in labels:
                labels.append(label)
    return result


def _build_reference_answer(stage: str, topic: str, question_text: str,
                            key_points: list[str], position: str) -> str:
    """构建参考回答：技术/场景题结合岗位知识库，项目/行为题只给回答结构，不虚构数字和业绩。"""
    if stage == "project":
        return (
            "建议回答结构（结合你的真实项目经历，勿虚构指标）：\n"
            "1. 项目目标与场景：说明服务对象与核心业务问题；\n"
            "2. 个人职责边界：明确哪些模块、接口或页面由你本人设计与编码；\n"
            "3. 方案与取舍：讲清为什么选当前技术方案，对比过哪些替代做法；\n"
            "4. 困难与排查过程：还原具体现象、定位手段与最终修复；\n"
            "5. 结果与验证方式：说明如何测试/监控验证效果（若有量化变化，交代基线与测量工具）。"
        )
    if stage == "behavior":
        return (
            "建议回答结构（STAR 复盘法，结合真实经历）：\n"
            "1. 情境与约束：简要交代当时的任务目标、时间或资源约束；\n"
            "2. 你的判断与行动：说明你如何拆解问题、沟通确认或做优先级取舍；\n"
            "3. 结果与复盘：说明最终交付状态，以及沉淀下来的可复用改进做法。"
        )

    parts: list[str] = []
    if key_points:
        parts.append("核心要点：\n" + "\n".join(f"- {p}" for p in key_points))
    try:
        chunks = rag.search(f"{topic} {question_text}", position, top_k=4)
        same_topic = [c for c in chunks if c.topic == topic] or chunks
        example = next((c for c in same_topic if "优秀回答" in c.section), None)
        core = next((c for c in same_topic if "核心讲解" in c.section), None)
        chosen = example or core or (same_topic[0] if same_topic else None)
        if chosen and chosen.text.strip():
            snippet = chosen.text.strip()[:480]
            parts.append(f"知识库参考（{chosen.topic} · {chosen.section}）：\n{snippet}")
    except Exception:
        pass
    return "\n\n".join(parts) if parts else "建议先给直接结论，再围绕核心机制、边界条件和实际使用场景分点展开。"


def _per_question(record: SessionRecord, texts: dict[str, str],
                  meta: dict[str, dict], triples: list[tuple[TurnEvaluation, Any, str]]) -> list[dict]:
    by_qid: dict[str, list[tuple[TurnEvaluation, Any, str]]] = {}
    for ev, turn, actual in triples:
        by_qid.setdefault(ev.question_id, []).append((ev, turn, actual))

    references = _references(record)
    result = []
    for q in record.questions:
        q_meta = meta.get(q.question_id, {})
        topic = q.topic or q_meta.get("topic", "")
        key_points = q_meta.get("key_points", [])
        q_triples = by_qid.get(q.question_id, [])

        comments: list[str] = []
        agg_hit: list[str] = []
        raw_missed: list[str] = []
        rounds: list[dict] = []
        prior: list[PriorQA] = []

        for r_idx, (ev, turn, actual) in enumerate(q_triples):
            cleaned = _clean_comment(ev.comment)
            if cleaned and cleaned not in comments:
                comments.append(cleaned)
            for hp in ev.hit_points:
                if hp not in agg_hit:
                    agg_hit.append(hp)
            for mp in ev.missed_points:
                if mp not in raw_missed:
                    raw_missed.append(mp)
            actual_q_text = actual or texts.get(q.question_id, "")
            rounds.append(QuestionRoundDetail(
                round_index=r_idx,
                turn_index=ev.turn_index,
                actual_question=actual_q_text,
                answer=turn.text or "",
                score=round(ev.overall, 2),
                hit_points=list(ev.hit_points),
                missed_points=list(ev.missed_points),
                comment=cleaned,
                is_follow_up=r_idx > 0,
                prior_context=list(prior),
            ).model_dump())
            prior.append(PriorQA(question=actual_q_text, answer=turn.text or ""))

        agg_missed = [p for p in raw_missed if p not in agg_hit]
        main_question_text = texts.get(q.question_id, "")
        if q.stage == "project" and q.selection_source == "project_hypothetical":
            points = rules.project_key_points(record.position, q.selection_source)
            ref_answer = "方案要点：\n" + "\n".join(f"- {point}" for point in points)
        else:
            ref_answer = _build_reference_answer(q.stage, topic, main_question_text, key_points, record.position)
        orig_answer = q_triples[0][1].text if q_triples else ""
        can_retry = bool(rounds and all(r["actual_question"] for r in rounds))

        result.append({
            "question_id": q.question_id,
            "question": main_question_text,
            "topic": topic,
            "score": round(q.score, 2),
            "comment": "\n".join(comments)[:1200],
            "references": references.get(q.question_id, [])[:3],
            "stage": q.stage,
            "original_answer": orig_answer,
            "hit_points": agg_hit,
            "missed_points": agg_missed,
            "reference_answer": ref_answer,
            "rounds": rounds,
            "can_retry": can_retry,
            "selection_source": q.selection_source,
            "selection_reason": q.selection_reason,
        })
    return result


# ---------------------------------------------------------------- 简历与表现对照（Item 7）

_HIGH_CLAIM_LEVELS = ("精通", "熟练掌握", "熟练使用", "熟练")

# 只从窄考点推到它直接考察的上位技能。具体库、框架和版本必须有题目证据。
_EXPLICIT_SKILL_TOPICS: dict[str, dict[str, tuple[str, ...]]] = {
    "java_backend": {
        "缓存": ("Redis",),
        "事务": ("事务与 MVCC",),
        "spring": ("Spring IoC", "Spring AOP"),
        "集合": ("集合框架",),
        "java": ("Java 基础",),
    },
    "web_frontend": {
        "vue": ("Vue 组件通信", "Vue 响应式"),
        "promise": ("Promise 与 async",),
        "javascript": ("JavaScript 事件循环", "原型链与闭包"),
        "js": ("JavaScript 事件循环", "原型链与闭包"),
        "http": ("HTTP 缓存",),
        "浏览器": ("浏览器渲染",),
    },
}


def _contains_skill_term(text: str, sname: str) -> bool:
    if not text or not sname:
        return False
    low = text.casefold()
    if sname.isascii():
        return bool(re.search(r"(?<![a-z0-9_])" + re.escape(sname) + r"(?![a-z0-9_])", low))
    return sname in low


def _matching_triples_for_skill(
    skill_name: str,
    position: str,
    q_item: dict,
    triples_for_q: list[tuple[TurnEvaluation, Any, str]],
) -> list[tuple[TurnEvaluation, Any, str]]:
    """返回本题中实际考察到该技能的问答轮次，杜绝子串误判。"""
    sname = re.sub(r"\s+", " ", (skill_name or "").casefold().strip())
    if not sname or not triples_for_q:
        return []

    topic = (q_item.get("topic") or "").strip()
    mapped_topics = _EXPLICIT_SKILL_TOPICS.get(position, {}).get(sname, ())
    # 1. 考点完全匹配或命中明确技能-考点映射
    if topic and (sname == topic.casefold() or topic in mapped_topics):
        return list(triples_for_q)

    # 2. 定位到实际问句（或主问题题干）中明确提及该技能的轮次
    qtext = q_item.get("question") or ""
    matched: list[tuple[TurnEvaluation, Any, str]] = []
    for idx, triple in enumerate(triples_for_q):
        _, _, actual = triple
        if _contains_skill_term(actual or (qtext if idx == 0 else ""), sname):
            matched.append(triple)
    return matched


def _skill_result(q_item: dict, triples: list, hits: list) -> dict:
    """只在追问中考到某技能时，不沿用其他轮次的得分和遗漏点。"""
    if len(hits) == len(triples):
        return q_item
    scores = [ev.overall for ev, _, _ in hits]
    score = rules.group_score(scores, includes_main=hits[0][0].turn_index == triples[0][0].turn_index)
    covered = {p for ev, _, _ in hits for p in ev.hit_points}
    missed = [p for ev, _, _ in hits for p in ev.missed_points if p not in covered]
    return {**q_item, "score": score, "missed_points": missed}


def _format_evidence_snippet(topic: str, actual_q: str, answer: str) -> str:
    q_short = (actual_q or "").strip().replace("\n", " ")[:60]
    a_short = (answer or "").strip().replace("\n", " ")[:80]
    prefix = f"【{topic}】" if topic else ""
    return f"{prefix}问：{q_short} / 答：{a_short}"


def _build_resume_alignment(record: SessionRecord, per_question: list[dict],
                            meta: dict[str, dict],
                            triples: list[tuple[TurnEvaluation, Any, str]]) -> list[ResumeAlignmentItem]:
    """仅当存在已确认简历时生成「简历与表现」；未考察不扣分、不虚构建议，不把未证明写成造假。"""
    profile = record.resume_profile
    if profile is None or (not profile.skills and not profile.projects):
        return []

    by_qid: dict[str, list[tuple[TurnEvaluation, Any, str]]] = {}
    for ev, turn, actual in triples:
        by_qid.setdefault(ev.question_id, []).append((ev, turn, actual))

    discrepancies = record.project_state.discrepancies if record.project_state else []
    items: list[ResumeAlignmentItem] = []

    # 1. 项目陈述核对
    for proj in profile.projects[:4]:
        claim = f"项目「{proj.name}」" + (f"：{proj.role[:40]}" if proj.role else (f"：{proj.summary[:40]}" if proj.summary else ""))
        matched_q: list[dict] = []
        matched_triples: list[tuple[TurnEvaluation, Any, str, str]] = []

        for q_item in per_question:
            qid = q_item["question_id"]
            q_tr = by_qid.get(qid, [])
            selected_match = (
                q_item.get("stage") == "project"
                and record.project_state is not None
                and proj.name in (record.project_state.selected_project or "")
            )
            text_match = any(
                proj.name in (actual or "") or proj.name in (turn.text or "")
                for _, turn, actual in q_tr
            )
            if selected_match or text_match:
                matched_q.append(q_item)
                for ev, turn, actual in q_tr:
                    matched_triples.append((ev, turn, actual, q_item.get("topic") or "项目深挖"))

        disc_hit = [d for d in discrepancies if proj.name in d or any(t in d for t in proj.tech_stack)]
        if not matched_triples:
            items.append(ResumeAlignmentItem(
                claim=claim,
                category="project",
                status="not_tested",
                performance="本场未考察该项目经历。",
                evidence=[],
                question_ids=[],
                suggestion="",
            ))
            continue

        qids = list(dict.fromkeys(q["question_id"] for q in matched_q))
        evidences = [_format_evidence_snippet(topic, act, turn.text) for _, turn, act, topic in matched_triples[:2]]
        avg_score = round(sum(q["score"] for q in matched_q) / len(matched_q), 2)
        missed = [m for q in matched_q for m in q.get("missed_points", [])]

        if disc_hit:
            items.append(ResumeAlignmentItem(
                claim=claim,
                category="project",
                status="needs_clarification",
                performance=f"口述与简历细节存在待澄清差异（{disc_hit[0]}），建议面试前统一口径。",
                evidence=evidences,
                question_ids=qids,
                suggestion="梳理该项目中你实际使用和负责的部分，保持简历措辞与口述一致。",
            ))
        elif avg_score >= 3.8 and not missed:
            items.append(ResumeAlignmentItem(
                claim=claim,
                category="project",
                status="supported",
                performance=f"项目深挖得分 {avg_score}，能讲清个人贡献与实现细节，有实际回答支撑。",
                evidence=evidences,
                question_ids=qids,
                suggestion="",
            ))
        else:
            short_missed = [m[:32] for m in dict.fromkeys(missed[:2])]
            gap_label = "、".join(short_missed) if short_missed else "方案取舍与验证细节"
            items.append(ResumeAlignmentItem(
                claim=claim,
                category="project",
                status="partial",
                performance=f"项目已讨论（得分 {avg_score}），但在「{gap_label}」上细节仍不够充分。",
                evidence=evidences,
                question_ids=qids,
                suggestion=f"针对本项目重点补齐「{gap_label}」，按“职责—方案—难点—验证结果”准备具体说明。",
            ))

    # 2. 技能陈述核对（优先带自评程度或与岗位相关的核心技能）
    for sk in profile.skills[:8]:
        claim = f"{sk.level}{sk.name}" if sk.level else sk.name
        matched_q = []
        matched_triples = []
        for q_item in per_question:
            if q_item.get("stage") == "behavior":
                continue
            qid = q_item["question_id"]
            q_tr = by_qid.get(qid, [])
            hit_triples = _matching_triples_for_skill(sk.name, record.position, q_item, q_tr)
            if hit_triples:
                matched_q.append(_skill_result(q_item, q_tr, hit_triples))
                for ev, turn, actual in hit_triples:
                    matched_triples.append((ev, turn, actual, q_item.get("topic") or sk.name))

        disc_hit = [d for d in discrepancies if sk.name.casefold() in d.casefold()]
        if disc_hit:
            qids = list(dict.fromkeys(q["question_id"] for q in matched_q))
            evidences = [_format_evidence_snippet(topic, act, turn.text) for _, turn, act, topic in matched_triples[:2]]
            items.append(ResumeAlignmentItem(
                claim=claim,
                category="skill",
                status="needs_clarification",
                performance=f"口述与简历描述存在待澄清差异（{disc_hit[0]}）。",
                evidence=evidences,
                question_ids=qids,
                suggestion=f"确认你在项目中对 {sk.name} 的实际使用范围，简历中按真实熟练度表述。",
            ))
            continue

        if not matched_triples:
            items.append(ResumeAlignmentItem(
                claim=claim,
                category="skill",
                status="not_tested",
                performance="本场未考察该项技能。",
                evidence=[],
                question_ids=[],
                suggestion="",
            ))
            continue

        qids = list(dict.fromkeys(q["question_id"] for q in matched_q))
        evidences = [_format_evidence_snippet(topic, act, turn.text) for _, turn, act, topic in matched_triples[:2]]
        avg_score = round(sum(q["score"] for q in matched_q) / len(matched_q), 2)
        max_diff = max((meta.get(qid, {}).get("difficulty", 2) for qid in qids), default=2)
        missed = list(dict.fromkeys(m for q in matched_q for m in q.get("missed_points", [])))
        is_high_claim = any(w in (sk.level or "") for w in _HIGH_CLAIM_LEVELS)

        if is_high_claim and max_diff <= 1 and avg_score >= 3.2:
            items.append(ResumeAlignmentItem(
                claim=claim,
                category="skill",
                status="partial",
                performance=f"简历自评「{sk.level}」，本场仅验证了基础用法（得分 {avg_score}），高阶场景尚未覆盖。",
                evidence=evidences,
                question_ids=qids,
                suggestion="",  # 未考察到高阶缺口时不强行编造建议
            ))
        elif avg_score >= 3.8 and not missed:
            items.append(ResumeAlignmentItem(
                claim=claim,
                category="skill",
                status="supported",
                performance=f"本场针对 {sk.name} 的考察得分 {avg_score}，关键点回答清晰，有证据支持。",
                evidence=evidences,
                question_ids=qids,
                suggestion="",
            ))
        elif avg_score < 2.2:
            gap_str = "、".join(missed[:2]) if missed else "核心原理与实际场景应用"
            items.append(ResumeAlignmentItem(
                claim=claim,
                category="skill",
                status="partial",
                performance=f"本场考察得分 {avg_score}，在「{gap_str}」上尚不足以充分支撑简历描述。",
                evidence=evidences,
                question_ids=qids,
                suggestion=f"针对本场问到的 {sk.name} 问题，优先补齐「{gap_str}」并用项目案例验证理解。",
            ))
        else:
            gap_str = "、".join(missed[:2]) if missed else "部分实现细节"
            items.append(ResumeAlignmentItem(
                claim=claim,
                category="skill",
                status="partial",
                performance=f"本场考察得分 {avg_score}，掌握了基础思路，但「{gap_str}」回答存在缺口。",
                evidence=evidences,
                question_ids=qids,
                suggestion=f"复盘本场关于 {sk.name} 的回答，补全「{gap_str}」并练习用具体边界场景展开说明。",
            ))

    return items


# ---------------------------------------------------------------- 兜底摘要与 LLM 汇总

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
    text = _clean_comment(comment)
    for marker in ("。建议", "；建议", "，建议", "。但", "，但", "但漏", "。不过", "，不过"):
        index = text.find(marker)
        if index > 0:
            text = text[:index].strip()
            break
    if text.startswith(("建议", "需要", "应该", "下一步")):
        return ""
    if text.startswith(("可以先", "可以再", "可以补充", "可以尝试", "可以考虑", "可以进一步",
                        "可以结合", "可以改为", "可以多", "可以用")):
        return ""
    if text.startswith("先") and "了" not in text.split("。", 1)[0].replace("了解", ""):
        return ""
    return text


def _fallback_highlights(per_question: list[dict], pairs: list[tuple[TurnEvaluation, Any]]) -> list[str]:
    result: list[str] = []
    for item in sorted(per_question, key=lambda x: x["score"], reverse=True):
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
                   texts: dict[str, str], triples: list[tuple[TurnEvaluation, Any, str]]) -> dict:
    by_question: dict[str, list[dict]] = {}
    for ev, turn, actual in triples:
        by_question.setdefault(ev.question_id, []).append({
            "actual_question": (actual or "")[:400],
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
        "style": record.style,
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
        } for ev, turn, _ in triples],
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
                 triples: list[tuple[TurnEvaluation, Any, str]],
                 known_ids: set[str], answers: dict[str, str]):
    payload = _summary_input(record, per_question, texts, triples)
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
    triples = _evaluation_triples(record)
    pairs = [(ev, turn) for ev, turn, _ in triples]
    answers = _answers_by_question(pairs)
    per_question = _per_question(record, texts, meta, triples)
    dimensions = _dimension_scores(record.evaluations)
    total = _total_score(dimensions, weights)

    highlights = _fallback_highlights(per_question, pairs)
    problems = _fallback_problems(record, pairs)
    suggestions = _fallback_suggestions(per_question, pairs)
    degraded = False
    known_ids = {q.question_id for q in record.questions} | {"self_intro"}
    try:
        highlights, problems, suggestions = _llm_summary(
            record, per_question, texts, triples, known_ids, answers)
    except Exception as exc:
        log.warning("报告汇总失败，使用逐题结果生成简版报告：%s", exc)
        degraded = True

    weak_topics: list[str] = []
    allowed_topics = _valid_topics(meta, record.position)
    for q in record.questions:
        if q.stage in ("tech", "scene") and q.score < 3 and q.topic in allowed_topics:
            if q.topic not in weak_topics:
                weak_topics.append(q.topic)

    resume_alignment = _build_resume_alignment(record, per_question, meta, triples)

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
        style=record.style,
        resume_alignment=resume_alignment,
    )
