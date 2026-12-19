"""后端入口。启动：在 backend 目录下运行 uvicorn app.main:app --reload --port 8000"""
from __future__ import annotations

import logging
import math
import re

from fastapi import FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel

from . import llm, rag
from .api.questions import create_questions_router
from .asr.routes import router as asr_router
from .config import get, settings
from .evaluation.evaluator import LLMEvaluator
from .evaluation.routes import router as report_router
from .interview import rules
from .interview.engine import InterviewSession, QuestionRecord, SELF_INTRO
from .interview.projects import extract_project_hooks
from .interview.question_bank import QuestionBank
from .interview.speaker import POSITION_NAMES, LLMSpeaker
from .rag.routes import router as rag_router
from .schemas import Answer, InterviewerMessage, Question, TurnEvaluation
from .storage import db as store

logging.basicConfig(level=logging.INFO)

app = FastAPI(title="AI 模拟面试")
app.include_router(asr_router)
app.include_router(report_router)
if get("RAG_DEBUG_ENABLED") == "1":
    app.include_router(rag_router)
app.add_middleware(CORSMiddleware, allow_origins=["http://localhost:5173", "http://127.0.0.1:5173"],
                   allow_methods=["*"], allow_headers=["*"])

BANK = QuestionBank.load()
# 进行中的面试放内存，每轮回答后同步写 SQLite；后端重启后由 _get 从快照恢复。
SESSIONS: dict[str, InterviewSession] = {}
QTYPE_NAMES = {"tech": "技术题", "project": "项目深挖模板", "scene": "场景题", "behavior": "行为题"}
app.include_router(create_questions_router(BANK, POSITION_NAMES, QTYPE_NAMES))


@app.get("/api/health")
def health():
    return {"ok": True, "llm": settings.llm_model, "questions": len(BANK.questions)}


@app.get("/api/positions")
def positions():
    return [{"id": k, "name": v} for k, v in POSITION_NAMES.items()]


# ---------------------------------------------------------------- 最小闭环演示

class ChatRequest(BaseModel):
    messages: list[dict]


@app.post("/api/chat")
def chat(req: ChatRequest):
    try:
        return {"reply": llm.chat(req.messages)}
    except llm.LLMError as e:
        raise HTTPException(502, str(e))


# ---------------------------------------------------------------- 模拟面试

class StartRequest(BaseModel):
    position: str
    mode: str = "mock"
    pressure: bool = False
    user_id: str = "anonymous"
    resume_text: str | None = None


class MessageResponse(BaseModel):
    session_id: str
    message: InterviewerMessage


@app.post("/api/interviews", response_model=MessageResponse)
def start_interview(req: StartRequest):
    if req.position not in POSITION_NAMES:
        raise HTTPException(400, f"岗位 {req.position} 不存在，可选：{list(POSITION_NAMES)}")
    if req.mode != "mock":
        raise HTTPException(400, "专项练习模式还没做，目前只支持 mock")
    lacking = BANK.shortage(req.position, rules.QUOTAS)
    if lacking:
        parts = "，".join(f"{QTYPE_NAMES.get(t, t)}有 {have} 道、需要 {need} 道"
                         for t, (have, need) in lacking.items())
        raise HTTPException(409, f"{POSITION_NAMES[req.position]}的题库不够面一场：{parts}")
    user_id = (req.user_id or "anonymous").strip() or "anonymous"
    # 从历史记录读该用户在该岗位练过几次、上次的薄弱考点。
    history_count = store.count_sessions(user_id, req.position)
    weak_topics = store.weak_topics(user_id, req.position)
    s = InterviewSession(position=req.position, bank=BANK, evaluator=LLMEvaluator(BANK.questions),
                         speaker=LLMSpeaker(), retriever=rag.search, pressure=req.pressure,
                         history_count=history_count, weak_topics=weak_topics)
    opening = s.start()
    SESSIONS[s.session_id] = s
    try:
        store.save_session(s.session_id, s.snapshot(), user_id)
    except Exception:
        logging.exception("保存面试记录失败：session_id=%s", s.session_id)
    return MessageResponse(session_id=s.session_id, message=opening)


_STAGE_QTYPES = {"tech": "tech", "project": "project", "scene": "scene", "behavior": "behavior"}


def _question_for_snapshot(data: dict, records: list[QuestionRecord],
                           project_hooks: list[str]) -> Question | None:
    """从最后一条面试官消息恢复当前题目，项目题要还原已经替换进去的项目名。"""
    turns = data.get("turns", [])
    last = next((t for t in reversed(turns) if t.get("role") == "interviewer"), None)
    qid = last.get("question_id") if last else None
    if qid == "self_intro":
        return SELF_INTRO
    if qid == "reverse_qa":
        return Question(id="reverse_qa", position="common", type="behavior", topic="反问",
                        difficulty=1, question="你有什么想问我的吗？")
    if not qid:
        return None
    saved_question = next((r.question for r in records if r.question_id == qid), "")
    bank_q = BANK.by_id.get(qid)
    if bank_q is None:
        return Question(id=qid, position=data.get("position", ""),
                        type=_STAGE_QTYPES.get(data.get("stage", ""), "behavior"),
                        topic=records[-1].topic if records else "", difficulty=2,
                        question=saved_question or last.get("text") or "请继续回答")
    if saved_question:
        return bank_q.model_copy(update={"question": saved_question})
    if "{project}" in bank_q.question:
        used = max(0, sum(1 for r in records if r.stage == "project") - 1)
        project = project_hooks[used % len(project_hooks)] if project_hooks else "你做过的一个项目"
        bank_q = bank_q.model_copy(update={"question": bank_q.question.replace("{project}", project)})
    return bank_q


def _resume_session(data: dict) -> InterviewSession:
    """后端重启后，用 SQLite 快照重建面试引擎状态，让未完成的面试可以继续回答。"""
    session_id = data.get("session_id", "")
    position = data.get("position", "")
    user_id = store.get_session_user(session_id) or "anonymous"
    s = InterviewSession(
        position=position, bank=BANK, evaluator=LLMEvaluator(BANK.questions),
        speaker=LLMSpeaker(), retriever=rag.search, pressure=False,
        history_count=store.count_sessions(user_id, position),
        weak_topics=store.weak_topics(user_id, position),
    )
    s.session_id = session_id
    s.created_at = data.get("created_at", s.created_at)
    s.finished = bool(data.get("finished", False))
    s.tier = data.get("tier", s.tier)
    s.tier_trace = list(data.get("tier_trace", []))
    s.turns = list(data.get("turns", []))
    s.evaluations = [TurnEvaluation(**item) for item in data.get("evaluations", [])]
    s.decisions = list(data.get("decisions", []))
    s.stage_index = next((i for i, (name, _, _) in enumerate(rules.STAGES)
                          if name == data.get("stage")), 0)

    for item in data.get("questions", []):
        rec = QuestionRecord(question_id=item["question_id"], stage=item["stage"],
                             topic=item.get("topic", ""), question=item.get("question", ""),
                             follow_ups=int(item.get("follow_ups", 0)))
        s.records.append(rec)
    for ev in s.evaluations:
        rec = next((r for r in s.records if r.question_id == ev.question_id), None)
        if rec is not None:
            rec.turn_scores.append(ev.overall)
            rec.hit_points.update(ev.hit_points)
    last_intro = next((t["text"] for t in reversed(s.turns)
                       if t.get("role") == "student" and t.get("question_id") == "self_intro"), "")
    intro_keywords = next((ev.keywords for ev in reversed(s.evaluations) if ev.question_id == "self_intro"), [])
    s.project_hooks = extract_project_hooks(last_intro, intro_keywords)

    for item in s.decisions:
        action = item.get("action")
        if action == "follow_up_bank":
            q = BANK.by_id.get(item.get("question_id"))
            match = re.search(r"回答提到「(.+?)」", item.get("reason", ""))
            if q and match:
                # 和 decide 一样按题库顺序匹配，并跳过已经问过的原文。
                used = next((fu.question for fu in q.follow_ups
                             if match.group(1) in fu.trigger and fu.question not in s._used_follow_ups), None)
                if used:
                    s._used_follow_ups.add(used)
        elif action == "follow_up_missing":
            match = re.search(r"漏了要点「(.+?)」", item.get("reason", ""))
            rec = next((r for r in s.records if r.question_id == item.get("question_id")), None)
            if match and rec is not None:
                rec.asked_points.add(match.group(1))
    s._asked = {r.question_id for r in s.records} | {"self_intro", "reverse_qa"}
    stage = data.get("stage", "")
    s.stage_asked = 1 if stage == "self_intro" else sum(1 for r in s.records if r.stage == stage)
    if stage == "reverse_qa":
        s.stage_asked = 1
    s.current = _question_for_snapshot(data, s.records, s.project_hooks)
    current_id = s.current.id if s.current else None
    s._pulled_back = any(d.get("action") == "pull_back" and d.get("question_id") == current_id
                         for d in s.decisions)
    s.evaluator._turn = len(s.evaluations)
    return s


def _get(session_id: str) -> InterviewSession:
    s = SESSIONS.get(session_id)
    if s is not None:
        return s
    data = store.load_session(session_id)
    if data is None:
        raise HTTPException(404, "找不到这场面试，请重新开始")
    s = _resume_session(data)
    return SESSIONS.setdefault(s.session_id, s)


@app.post("/api/interviews/{session_id}/answer", response_model=MessageResponse)
def answer(session_id: str, ans: Answer):
    s = _get(session_id)
    if not ans.text.strip():
        raise HTTPException(400, "回答是空的")
    if ans.input_type == "voice":
        if (not ans.asr or not ans.asr.raw_text.strip() or not ans.asr.provider.strip()
                or ans.duration_sec is None or not math.isfinite(ans.duration_sec) or ans.duration_sec < 0.001):
            raise HTTPException(400, "录音信息不完整，请重新录音")
        ans.asr.edited = ans.text.strip() != ans.asr.raw_text.strip()
    elif ans.asr is not None or ans.duration_sec is not None:
        raise HTTPException(400, "文字回答请移除录音信息")
    # 同一场面试串行推进。检查和写入必须在同一把锁内，防止重试答到下一题。
    with s.lock:
        if s.finished:
            raise HTTPException(409, "这场面试已经结束")
        if ans.expected_turns is not None and ans.expected_turns != len(s.turns):
            raise HTTPException(409, "面试已更新，请核对最新问题")
        message = s.answer(ans)
        try:
            store.save_session(session_id, s.snapshot())
        except Exception:
            logging.exception("保存面试记录失败：session_id=%s", session_id)
        return MessageResponse(session_id=session_id, message=message)


@app.post("/api/interviews/{session_id}/finish", response_model=MessageResponse)
def finish_interview(session_id: str):
    s = _get(session_id)
    with s.lock:
        if s.finished:
            last = next(t for t in reversed(s.turns) if t["role"] == "interviewer")
            return MessageResponse(session_id=session_id, message=InterviewerMessage(**last, finished=True))
        try:
            message = s.finish_early()
        except ValueError as exc:
            raise HTTPException(409, str(exc)) from exc
        try:
            store.save_session(session_id, s.snapshot())
        except Exception:
            logging.exception("保存面试记录失败：session_id=%s", session_id)
        return MessageResponse(session_id=session_id, message=message)


@app.get("/api/interviews/{session_id}")
def get_interview(session_id: str):
    s = SESSIONS.get(session_id)
    if s is not None:
        with s.lock:
            return s.snapshot()
    data = store.load_session(session_id)
    if data is not None:
        return data
    raise HTTPException(404, "找不到这场面试，请重新开始")
