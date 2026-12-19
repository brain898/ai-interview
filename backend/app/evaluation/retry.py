"""报告页单题重新作答服务。

原则：
- 从原会话快照读取实际问句和该轮之前的必要上文；
- 绝不把该轮原回答、后续轮次回答或参考回答当作新回答已说出的信息；
- 重答结果单独存入 question_retries 表，原始快照、原报告、总分、历史次数和薄弱考点统计保持不变。
"""
from __future__ import annotations

import logging
import math
import uuid
from datetime import datetime

from .. import rag
from ..interview import rules
from ..interview.question_bank import QuestionBank
from ..schemas import (
    Answer,
    EvalContext,
    PriorQA,
    Question,
    RetryAnswerRequest,
    RetryResult,
    SessionRecord,
    TurnEvaluation,
)
from ..storage import db as store
from .evaluator import LLMEvaluator
from .report import _clean_comment, _evaluation_triples, _load_question_meta, _question_texts

log = logging.getLogger(__name__)


def _eval_mode(ev: TurnEvaluation) -> str:
    """识别单轮评估口径：llm / fallback / unknown。"""
    comment = (ev.comment or "").strip()
    if comment.startswith("[兜底]") or comment.startswith("占位评估："):
        return "fallback"
    if ev.scores and comment:
        return "llm"
    return "unknown"


class RetryError(ValueError):
    def __init__(self, status_code: int, detail: str):
        super().__init__(detail)
        self.status_code = status_code
        self.detail = detail


def validate_retry_answer(ans: Answer) -> None:
    if not ans.text.strip():
        raise RetryError(400, "重新作答的内容不能为空")
    if ans.input_type == "voice":
        if (
            not ans.asr
            or not ans.asr.raw_text.strip()
            or not ans.asr.provider.strip()
            or ans.duration_sec is None
            or not math.isfinite(ans.duration_sec)
            or ans.duration_sec < 0.001
        ):
            raise RetryError(400, "录音信息不完整，请重新录音")
        ans.asr.edited = ans.text.strip() != ans.asr.raw_text.strip()
    elif ans.asr is not None or ans.duration_sec is not None:
        raise RetryError(400, "文字回答请移除录音信息")


def execute_retry(report_id: str, req: RetryAnswerRequest, *, bank: QuestionBank) -> RetryResult:
    validate_retry_answer(req.answer)

    report_data = store.load_report(report_id)
    if report_data is None:
        raise RetryError(404, "找不到这份报告")

    session_id = str(report_data.get("session_id", ""))
    owner = store.get_session_user(session_id)
    requester = (req.user_id or "anonymous").strip() or "anonymous"
    if owner and owner != "anonymous" and requester != owner:
        raise RetryError(403, "不能跨用户访问其他会话的重答记录")

    # 幂等去重：相同 client_request_id 直接返回原结果，避免重复提交污染记录
    if req.client_request_id:
        existing = store.find_retry_by_request_id(report_id, req.client_request_id)
        if existing is not None:
            return RetryResult(**existing)

    # 校验题号属于本报告，避免跨会话/无效题号访问
    per_questions = report_data.get("per_question", [])
    report_q = next((q for q in per_questions if q.get("question_id") == req.question_id), None)
    if report_q is None:
        raise RetryError(400, "无效题号或该题目不属于当前报告")

    snapshot = store.load_session(session_id)
    if snapshot is None:
        raise RetryError(409, "该历史报告缺少原始会话快照，暂不支持单题重答")

    try:
        record = SessionRecord(**snapshot)
    except Exception as exc:
        raise RetryError(409, "原始会话记录缺少必要上下文，暂不支持单题重答") from exc

    triples = _evaluation_triples(record)
    q_triples = [(ev, turn, actual) for ev, turn, actual in triples if ev.question_id == req.question_id]
    if not q_triples:
        raise RetryError(409, "该历史报告缺少本题问答上下文，暂不支持单题重答")

    # 定位到具体一轮（默认该题主问轮）
    if req.turn_index is not None:
        target_idx = next((i for i, (ev, _, _) in enumerate(q_triples) if ev.turn_index == req.turn_index), None)
        if target_idx is None:
            raise RetryError(400, "找不到对应的问答轮次，请刷新报告后重试")
    else:
        target_idx = 0

    target_ev, target_turn, target_actual = q_triples[target_idx]
    if not (target_actual or "").strip():
        raise RetryError(409, "该历史报告未记录当时的实际问句，为避免猜测原题，暂不支持单题重答")

    # 只收集目标轮次「之前」的上文和已覆盖要点；绝不泄露该轮原答、后续轮次或参考回答
    prior_qa: list[PriorQA] = []
    prior_covered: list[str] = []
    for prev_ev, prev_turn, prev_actual in q_triples[:target_idx]:
        prior_qa.append(PriorQA(question=prev_actual, answer=prev_turn.text or ""))
        for hp in prev_ev.hit_points:
            if hp not in prior_covered:
                prior_covered.append(hp)

    meta = _load_question_meta()
    texts = _question_texts(record, meta)
    main_question_text = texts.get(req.question_id) or target_actual

    bank_q = bank.by_id.get(req.question_id)
    saved = next((q for q in record.questions if q.question_id == req.question_id), None)
    stage = saved.stage if saved else ""
    if bank_q is not None:
        question = bank_q.model_copy(update={"question": main_question_text})
    else:
        q_type = stage if stage in ("tech", "project", "scene", "behavior") else "tech"
        question = Question(
            id=req.question_id,
            position=record.position,
            type=q_type,  # type: ignore[arg-type]
            topic=report_q.get("topic") or "",
            difficulty=2,
            question=main_question_text,
            key_points=[],
        )

    if saved and stage == "project" and (record.schema_version >= 2 or not question.key_points):
        question = question.model_copy(update={
            "key_points": rules.project_key_points(record.position, saved.selection_source)
        })

    eval_ctx = EvalContext(
        main_question=main_question_text,
        actual_question=target_actual,
        is_follow_up=target_idx > 0,
        prior_qa=prior_qa,
        covered_points=sorted(prior_covered),
        turn_index=target_ev.turn_index,
    )

    chunks = []
    if stage != "behavior":
        try:
            # 与首答的检索顺序一致，实际问句等于题干时只使用一次。
            parts = [question.topic]
            if target_actual != main_question_text:
                parts.append(target_actual)
            parts.extend([main_question_text, req.answer.text])
            query = " ".join(p for p in parts if p)
            chunks = sorted(
                list(rag.search(query, record.position, top_k=4)),
                key=lambda c: c.topic != question.topic,
            )
        except Exception as exc:
            log.warning("单题重答检索失败，按无参考片段评估：%s", type(exc).__name__)

    evaluator = LLMEvaluator(bank.questions)
    new_ev = evaluator.evaluate(question, req.answer, chunks, context=eval_ctx)
    orig_mode = _eval_mode(target_ev)
    new_mode = _eval_mode(new_ev)
    degraded = new_mode == "fallback"

    # 同一回答独立重评可能有波动，不把模型波动当成学生的进步或退步。
    changed = req.answer.text.strip() != (target_turn.text or "").strip()
    orig_score = round(target_ev.overall, 2) if target_ev.scores else None
    new_score = round(new_ev.overall, 2)
    comparable = (
        changed and orig_score is not None
        and orig_mode != "unknown"
        and new_mode != "unknown"
        and orig_mode == new_mode
    )
    score_delta = round(new_score - orig_score, 2) if comparable else None

    orig_hits = set(target_ev.hit_points)
    added_points = [p for p in new_ev.hit_points if p not in orig_hits] if changed else []
    remaining_missed = [p for p in new_ev.missed_points if p not in prior_covered and p not in new_ev.hit_points]

    result = RetryResult(
        retry_id="rt_" + uuid.uuid4().hex[:12],
        report_id=report_id,
        session_id=session_id,
        question_id=req.question_id,
        turn_index=target_ev.turn_index,
        actual_question=target_actual,
        original_answer=target_turn.text or "",
        new_answer=req.answer.text,
        original_score=orig_score,
        new_score=new_score,
        score_delta=score_delta,
        original_scores=dict(target_ev.scores),
        new_scores=dict(new_ev.scores),
        added_points=added_points,
        remaining_missed_points=remaining_missed,
        comment=_clean_comment(new_ev.comment),
        degraded=degraded,
        created_at=datetime.now().astimezone().isoformat(timespec="seconds"),
    )
    store.save_retry(result, user_id=owner or requester, client_request_id=req.client_request_id)
    return result
